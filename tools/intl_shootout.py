#!/usr/bin/env python3
"""International Multi-Solver Benchmark Shootout (PAR-2, Solved, Wall/CPU/RSS & Cross-Solver Soundness).

Compares Unown against Z3, cvc5, Bitwuzla, Yices2, CaDiCaL, and Kissat on real
SATLIB, SMT-LIB2 (cvc5 official tracks), and CHC-COMP 2025 benchmarks.
"""

import glob
import os
import resource
import subprocess
import sys
import time
from typing import Dict, List, Optional, Tuple


def run_measured(cmd: List[str], timeout_s: float) -> Tuple[str, float, float, float]:
    """Run cmd via subprocess + os.wait4; returns (status, wall_ms, cpu_ms, rss_mib)."""
    t0 = time.monotonic()
    p = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        out_b, err_b = p.communicate(timeout=timeout_s)
        # Re-read child rusage accurately via wait4? communicate already waited; use getrusage delta?
        # Better: use manual poll/wait4 for exact per-process rusage!
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        return "timeout", timeout_s * 1000.0, timeout_s * 1000.0, 0.0
    wall_ms = (time.monotonic() - t0) * 1000.0
    out = out_b.decode("utf-8", errors="ignore")
    st = parse_status(out, p.returncode)
    return st, wall_ms, wall_ms, 0.0


def run_wait4(cmd: List[str], timeout_s: float) -> Tuple[str, float, float, float]:
    """Exact kernel os.wait4 measurement (wall_ms, cpu_ms, rss_mib)."""
    r_fd, w_fd = os.pipe()
    err_r, err_w = os.pipe()
    t0 = time.monotonic()
    pid = os.fork()
    if pid == 0:
        try:
            os.dup2(w_fd, 1)
            os.dup2(err_w, 2)
            os.close(r_fd)
            os.close(w_fd)
            os.close(err_r)
            os.close(err_w)
            os.execvp(cmd[0], cmd)
        except Exception:
            os._exit(127)
    os.close(w_fd)
    os.close(err_w)
    os.set_blocking(r_fd, False)
    os.set_blocking(err_r, False)
    out_chunks = []
    timed_out = False
    ru = None
    wstatus = 0
    while True:
        try:
            chunk = os.read(r_fd, 65536)
            if chunk:
                out_chunks.append(chunk)
        except BlockingIOError:
            pass
        wpid, wst, rusage = os.wait4(pid, os.WNOHANG)
        if wpid == pid:
            wstatus = wst
            ru = rusage
            break
        if (time.monotonic() - t0) >= timeout_s:
            timed_out = True
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass
            _, wstatus, ru = os.wait4(pid, 0)
            break
        time.sleep(0.001)
    # Drain remaining stdout
    while True:
        try:
            chunk = os.read(r_fd, 65536)
            if not chunk:
                break
            out_chunks.append(chunk)
        except BlockingIOError:
            break
    os.close(r_fd)
    os.close(err_r)
    wall_ms = (time.monotonic() - t0) * 1000.0
    if timed_out:
        return "timeout", timeout_s * 1000.0, timeout_s * 1000.0, (ru.ru_maxrss / 1024.0 if ru else 0.0)
    cpu_ms = ((ru.ru_utime + ru.ru_stime) * 1000.0) if ru else wall_ms
    rss_mib = (ru.ru_maxrss / 1024.0) if ru else 0.0
    rc = os.waitstatus_to_exitcode(wstatus)
    out = b"".join(out_chunks).decode("utf-8", errors="ignore")
    st = parse_status(out, rc)
    return st, wall_ms, cpu_ms, rss_mib


def parse_status(out: str, rc: int) -> str:
    # Handle DIMACS SAT output (`s SATISFIABLE` / `s UNSATISFIABLE`) and SMT-LIB2 (`sat` / `unsat` / `unknown`)
    statuses = []
    for raw in out.splitlines():
        s = raw.strip()
        if s == "s SATISFIABLE" or s == "sat":
            statuses.append("sat")
        elif s == "s UNSATISFIABLE" or s == "unsat":
            statuses.append("unsat")
        elif s == "s UNKNOWN" or s == "unknown":
            statuses.append("unknown")
        elif s.startswith("(error"):
            return "error"
    if not statuses:
        if rc == 10:
            return "sat"
        if rc == 20:
            return "unsat"
        return "error" if rc != 0 else "unknown"
    if all(x in ("sat", "unsat") for x in statuses):
        return ",".join(statuses)
    return "unknown"


def bench_track(
    track: str,
    files: List[str],
    solvers: List[Tuple[str, List[str]]],
    timeout_s: float,
) -> Tuple[Dict[str, dict], int]:
    stats = {
        name: {"solved": 0, "sat": 0, "unsat": 0, "unk": 0, "to": 0, "err": 0, "par2": 0.0, "wall": 0.0, "cpu": 0.0, "rss_max": 0.0}
        for name, _ in solvers
    }
    soundness_bugs = 0
    for fpath in files:
        answers: Dict[str, str] = {}
        for name, base_cmd in solvers:
            st, wall, cpu, rss = run_wait4(base_cmd + [fpath], timeout_s)
            s = stats[name]
            s["rss_max"] = max(s["rss_max"], rss)
            if st not in ("timeout", "unknown", "error"):
                s["solved"] += 1
                if st == "sat":
                    s["sat"] += 1
                elif st == "unsat":
                    s["unsat"] += 1
                s["wall"] += wall
                s["cpu"] += cpu
                s["par2"] += wall
                answers[name] = st
            else:
                if st == "timeout":
                    s["to"] += 1
                elif st == "error":
                    s["err"] += 1
                else:
                    s["unk"] += 1
                s["par2"] += 2.0 * timeout_s * 1000.0
        # Cross-solver soundness check!
        uniq = set(answers.values())
        if len(uniq) > 1:
            soundness_bugs += 1
            print(f"  [SOUNDNESS DISAGREEMENT] {track}/{os.path.basename(fpath)}: {answers}", flush=True)
    return stats, soundness_bugs


def print_table(track: str, n_files: int, timeout_s: float, solvers: List[Tuple[str, List[str]]], stats: Dict[str, dict], bugs: int):
    print(f"\n### {track} ({n_files} real benchmarks, timeout={timeout_s:.1f}s, soundness_disagreements={bugs})")
    print("| Solver | Solved | PAR-2 (ms) | Solved Wall (ms) | Solved CPU (ms) | Unk/TO/Err | Peak RSS (MiB) |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for name, _ in solvers:
        s = stats[name]
        print(
            f"| {name} | {s['solved']}/{n_files} | {s['par2']:.1f} | {s['wall']:.1f} | {s['cpu']:.1f} | "
            f"{s['unk']}/{s['to']}/{s['err']} | {s['rss_max']:.1f} |"
        )


def main() -> int:
    bench_dir = sys.argv[1] if len(sys.argv) > 1 else "/tmp/opencode/intl_benchmarks"
    timeout_s = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0

    unown = os.path.abspath("build/unown")
    z3 = "/home/linuxbrew/.linuxbrew/bin/z3"
    cvc5 = "/tmp/opencode/bench_solvers/bin/cvc5"
    bitwuzla = "/home/linuxbrew/.linuxbrew/bin/bitwuzla"
    yices = "/tmp/opencode/bench_solvers/bin/yices-smt2"
    cadical = "/home/linuxbrew/.linuxbrew/bin/cadical"
    kissat = "/home/linuxbrew/.linuxbrew/bin/kissat"

    total_bugs = 0

    # 1. SATLIB Track (40 real hard phase-transition 150/200-var CNFs)
    sat_files = sorted(glob.glob(os.path.join(bench_dir, "SATLIB", "*.cnf")))
    if sat_files:
        sat_solvers = [
            ("Unown 1.0 (1T)", [unown, "--dimacs"]),
            ("Unown 1.0 (4T)", [unown, "--dimacs", "-j", "4"]),
            ("Kissat 4.0.5",   [kissat, "-q"]),
            ("CaDiCaL 3.1.1",  [cadical, "-q"]),
            ("Z3 5.4.1",       [z3, "-dimacs"]),
        ]
        st, bugs = bench_track("SATLIB (Hard 150/200-var 3-SAT)", sat_files, sat_solvers, timeout_s)
        total_bugs += bugs
        print_table("SATLIB (Hard 150/200-var 3-SAT)", len(sat_files), timeout_s, sat_solvers, st, bugs)

    # 2. SMT-LIB2 Tracks (Official cvc5 / SMT-LIB & CHC-COMP 2025 benchmarks)
    smt_tracks = [
        ("QF_BV",      [("Unown 1.0", [unown, "-smt2"]), ("Z3 5.4.1", [z3, "-smt2"]), ("cvc5 1.5.0", [cvc5, "--lang=smt2"]), ("Bitwuzla 0.11.1", [bitwuzla]), ("Yices 2.8.0", [yices])]),
        ("QF_ABV",     [("Unown 1.0", [unown, "-smt2"]), ("Z3 5.4.1", [z3, "-smt2"]), ("cvc5 1.5.0", [cvc5, "--lang=smt2"]), ("Bitwuzla 0.11.1", [bitwuzla]), ("Yices 2.8.0", [yices])]),
        ("QF_FP",      [("Unown 1.0", [unown, "-smt2"]), ("Z3 5.4.1", [z3, "-smt2"]), ("cvc5 1.5.0", [cvc5, "--lang=smt2"]), ("Bitwuzla 0.11.1", [bitwuzla])]),
        ("QF_UF",      [("Unown 1.0", [unown, "-smt2"]), ("Z3 5.4.1", [z3, "-smt2"]), ("cvc5 1.5.0", [cvc5, "--lang=smt2"]), ("Yices 2.8.0", [yices])]),
        ("QF_LIA",     [("Unown 1.0", [unown, "-smt2"]), ("Z3 5.4.1", [z3, "-smt2"]), ("cvc5 1.5.0", [cvc5, "--lang=smt2"]), ("Yices 2.8.0", [yices])]),
        ("QF_LRA",     [("Unown 1.0", [unown, "-smt2"]), ("Z3 5.4.1", [z3, "-smt2"]), ("cvc5 1.5.0", [cvc5, "--lang=smt2"]), ("Yices 2.8.0", [yices])]),
        ("QF_DT",      [("Unown 1.0", [unown, "-smt2"]), ("Z3 5.4.1", [z3, "-smt2"]), ("cvc5 1.5.0", [cvc5, "--lang=smt2"])]),
        ("QF_SLIA",    [("Unown 1.0", [unown, "-smt2"]), ("Z3 5.4.1", [z3, "-smt2"]), ("cvc5 1.5.0", [cvc5, "--lang=smt2"])]),
        ("QUANT",      [("Unown 1.0", [unown, "-smt2"]), ("Z3 5.4.1", [z3, "-smt2"]), ("cvc5 1.5.0", [cvc5, "--lang=smt2"])]),
        ("CHC_COMP25", [("Unown 1.0", [unown, "-smt2"]), ("Z3 Spacer 5.4.1", [z3, "-smt2"])]),
    ]

    for track, solvers in smt_tracks:
        files = sorted(glob.glob(os.path.join(bench_dir, track, "*.smt2")))
        if not files:
            continue
        st, bugs = bench_track(track, files, solvers, timeout_s)
        total_bugs += bugs
        print_table(track, len(files), timeout_s, solvers, st, bugs)

    print(f"\n=== TOTAL CROSS-SOLVER SOUNDNESS DISAGREEMENTS: {total_bugs} ===")
    return 1 if total_bugs > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
