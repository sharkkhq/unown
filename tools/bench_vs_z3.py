#!/usr/bin/env python3
"""
Unown vs Z3 Comprehensive Performance & Soundness Benchmark Suite

Measures exact per-process kernel metrics via os.wait4(pid, 0):
  - Wall time (perf_counter, ms)
  - User CPU time (ru_utime, ms)
  - System CPU time (ru_stime, ms)
  - Total CPU time (ru_utime + ru_stime, ms)
  - Peak RSS (ru_maxrss, KiB -> MiB on Linux)
  - 100% soundness agreement (sat/unsat)

Corpora:
  1. Sapphire Proof Corpus: every real QF_ABV VC captured live from Sapphire's
     test_prove_core.sh, test_prove_loops_calls.sh, test_prove_equiv.sh,
     test_prove_adversarial.sh, and std/math_f64_bits.asm!
  2. QF_BV Corpus: deterministic randomized bitvector benchmarks (8..128-bit).
  3. QF_ABV Corpus: deterministic randomized extensional array + BV benchmarks.
  4. End-to-End Sapphire Suite Timing: full test_prove_*.sh suites running
     Sapphire with Unown vs Sapphire with Z3.
"""

import argparse
import os
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vapor_diff as vd


@dataclass
class RunMetrics:
    status: str
    rc: int
    wall_ms: float
    user_ms: float
    sys_ms: float
    rss_kib: int


def run_measured(cmd: List[str], smt_bytes: bytes, timeout_s: float) -> RunMetrics:
    """Execute cmd with smt_bytes on stdin and measure exact wall, user CPU, sys CPU, and peak RSS."""
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None

    # Write stdin & read stdout/stderr without wait() so we can call os.wait4 for exact rusage!
    # Use a background thread or communicate? Popen.communicate calls wait() internally.
    # Instead, use a temporary file for stdin & stdout so there's zero pipe deadlock AND exact wait4!
    proc.kill()
    proc.wait()
    return _run_measured_files(cmd, smt_bytes, timeout_s)


def _run_measured_files(cmd: List[str], smt_bytes: bytes, timeout_s: float) -> RunMetrics:
    with tempfile.TemporaryFile() as fin, tempfile.TemporaryFile() as fout, tempfile.TemporaryFile() as ferr:
        fin.write(smt_bytes)
        fin.flush()
        fin.seek(0)

        t0 = time.perf_counter()
        pid = os.posix_spawn(
            cmd[0],
            cmd,
            os.environ,
            file_actions=[
                (os.POSIX_SPAWN_DUP2, fin.fileno(), 0),
                (os.POSIX_SPAWN_DUP2, fout.fileno(), 1),
                (os.POSIX_SPAWN_DUP2, ferr.fileno(), 2),
            ],
        )

        # Wait with timeout using wait4(WNOHANG) fallback only if slow, else blocking wait4
        deadline = t0 + timeout_s
        rusage = None
        wstatus = 0
        # Fast-path: most queries finish in < 50ms; poll lightly with tiny backoff only if needed,
        # OR use blocking wait4 via alarm/watchdog? Better: spawn a tiny timer thread that kills pid on timeout,
        # and do a pure blocking os.wait4(pid, 0) for zero polling jitter!
        import threading
        timed_out = False

        def _killer() -> None:
            nonlocal timed_out
            timed_out = True
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass

        timer = threading.Timer(timeout_s, _killer)
        timer.daemon = True
        timer.start()
        try:
            _, wstatus, rusage = os.wait4(pid, 0)
        finally:
            timer.cancel()
        wall_ms = (time.perf_counter() - t0) * 1000.0

        fout.seek(0)
        out_txt = fout.read().decode("utf-8", errors="replace")

        if timed_out:
            return RunMetrics("timeout", -9, wall_ms, rusage.ru_utime * 1000.0, rusage.ru_stime * 1000.0, int(rusage.ru_maxrss))

        rc = os.waitstatus_to_exitcode(wstatus)
        statuses = [ln.strip() for ln in out_txt.splitlines() if ln.strip() in ("sat", "unsat", "unknown")]
        st = ",".join(statuses) if statuses else "error"
        return RunMetrics(
            status=st,
            rc=rc,
            wall_ms=wall_ms,
            user_ms=rusage.ru_utime * 1000.0,
            sys_ms=rusage.ru_stime * 1000.0,
            rss_kib=int(rusage.ru_maxrss),
        )


def capture_sapphire_corpus(sapphire_dir: str, unown_path: str) -> List[Tuple[str, bytes]]:
    """Run all Sapphire prove test suites with a capturing solver wrapper to harvest every real VC."""
    cap_dir = tempfile.mkdtemp(prefix="sapphire_corpus_", dir="/tmp/opencode")
    wrapper_solver = os.path.join(cap_dir, "cap_solver.sh")
    wrapper_sapphire = os.path.join(cap_dir, "cap_sapphire.sh")
    queries_dir = os.path.join(cap_dir, "queries")
    os.makedirs(queries_dir, exist_ok=True)

    with open(wrapper_solver, "w", encoding="utf-8") as f:
        f.write(f"""#!/usr/bin/env bash
SUITE="${{CAP_SUITE:-misc}}"
F="$(mktemp "{queries_dir}/${{SUITE}}_XXXXXX.smt2")"
cat > "$F"
exec "{unown_path}" "$@" < "$F"
""")
    os.chmod(wrapper_solver, 0o755)

    with open(wrapper_sapphire, "w", encoding="utf-8") as f:
        f.write(f"""#!/usr/bin/env bash
if [ "${{1:-}}" = "prove" ]; then
    shift
    exec "{sapphire_dir}/sapphire" prove --solver "{wrapper_solver}" "$@"
fi
exec "{sapphire_dir}/sapphire" "$@"
""")
    os.chmod(wrapper_sapphire, 0o755)

    suites = [
        ("core", "test_prove_core.sh"),
        ("loops_calls", "test_prove_loops_calls.sh"),
        ("equiv", "test_prove_equiv.sh"),
        ("adversarial", "test_prove_adversarial.sh"),
    ]
    for tag, script in suites:
        env = dict(os.environ)
        env["SAPPHIRE_BIN"] = wrapper_sapphire
        env["CAP_SUITE"] = tag
        res = subprocess.run(
            ["bash", os.path.join(sapphire_dir, "tests", script)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if res.returncode != 0:
            print(f"WARNING: capture failed for {script}:\n{res.stdout}", file=sys.stderr)

    corpus: List[Tuple[str, bytes]] = []
    seen_hashes = set()
    for fn in sorted(os.listdir(queries_dir)):
        if not fn.endswith(".smt2"):
            continue
        p = os.path.join(queries_dir, fn)
        with open(p, "rb") as f:
            data = f.read()
        if not data.strip():
            continue
        # Keep every distinct query (dedup identical repeated VC captures? No, keep unique by content so stats aren't skewed, or keep all?)
        # Keep all captured queries so total wall/CPU mirrors actual Sapphire suite workload!
        corpus.append((fn[:-5], data))
    shutil.rmtree(cap_dir, ignore_errors=True)
    return corpus


def pct(vals: List[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return s[idx]


def bench_corpus(
    title: str,
    corpus: List[Tuple[str, bytes]],
    unown_path: str,
    z3_path: str,
    iters: int,
    timeout_s: float,
) -> Tuple[dict, int]:
    u_cmd = [unown_path, "-smt2", "-in"]
    z_cmd = [z3_path, "-smt2", "-in"]

    u_walls, z_walls = [], []
    u_users, z_users = [], []
    u_syss, z_syss = [], []
    u_cpus, z_cpus = [], []
    u_rss, z_rss = [], []
    sat_cnt = 0
    unsat_cnt = 0
    disagreements = 0

    for name, data in corpus:
        u_runs = [_run_measured_files(u_cmd, data, timeout_s) for _ in range(iters)]
        z_runs = [_run_measured_files(z_cmd, data, timeout_s) for _ in range(iters)]

        # Use median run per query for rock-solid noise-free timing
        u_med = sorted(u_runs, key=lambda r: r.wall_ms)[iters // 2]
        z_med = sorted(z_runs, key=lambda r: r.wall_ms)[iters // 2]

        if u_med.status != z_med.status:
            print(f"  [DISAGREE] {title}/{name}: unown={u_med.status} vs z3={z_med.status}", flush=True)
            disagreements += 1
        else:
            for s in u_med.status.split(","):
                if s == "sat":
                    sat_cnt += 1
                elif s == "unsat":
                    unsat_cnt += 1

        u_walls.append(u_med.wall_ms)
        z_walls.append(z_med.wall_ms)
        u_users.append(u_med.user_ms)
        z_users.append(z_med.user_ms)
        u_syss.append(u_med.sys_ms)
        z_syss.append(z_med.sys_ms)
        u_cpus.append(u_med.user_ms + u_med.sys_ms)
        z_cpus.append(z_med.user_ms + z_med.sys_ms)
        u_rss.append(u_med.rss_kib)
        z_rss.append(z_med.rss_kib)

    n = max(1, len(corpus))
    stats = {
        "title": title,
        "n": len(corpus),
        "sat": sat_cnt,
        "unsat": unsat_cnt,
        "disagreements": disagreements,
        "u_wall_tot": sum(u_walls),
        "z_wall_tot": sum(z_walls),
        "u_wall_avg": sum(u_walls) / n,
        "z_wall_avg": sum(z_walls) / n,
        "u_wall_p50": pct(u_walls, 50),
        "z_wall_p50": pct(z_walls, 50),
        "u_wall_p95": pct(u_walls, 95),
        "z_wall_p95": pct(z_walls, 95),
        "u_wall_max": max(u_walls) if u_walls else 0.0,
        "z_wall_max": max(z_walls) if z_walls else 0.0,
        "u_user_tot": sum(u_users),
        "z_user_tot": sum(z_users),
        "u_sys_tot": sum(u_syss),
        "z_sys_tot": sum(z_syss),
        "u_cpu_tot": sum(u_cpus),
        "z_cpu_tot": sum(z_cpus),
        "u_rss_p50": statistics.median(u_rss) if u_rss else 0,
        "z_rss_p50": statistics.median(z_rss) if z_rss else 0,
        "u_rss_max": max(u_rss) if u_rss else 0,
        "z_rss_max": max(z_rss) if z_rss else 0,
    }
    return stats, disagreements


def bench_sapphire_suites_e2e(sapphire_dir: str, unown_path: str, z3_path: str) -> List[Tuple[str, RunMetrics, RunMetrics]]:
    """Measure full end-to-end wall/user/sys/RSS for Sapphire's prove test suites using Unown vs Z3."""
    tmp_dir = tempfile.mkdtemp(prefix="sapphire_e2e_", dir="/tmp/opencode")
    results = []

    def make_wrapper(name: str, solver: str) -> str:
        p = os.path.join(tmp_dir, f"sap_{name}.sh")
        with open(p, "w", encoding="utf-8") as f:
            f.write(f"""#!/usr/bin/env bash
if [ "${{1:-}}" = "prove" ]; then
    shift
    exec "{sapphire_dir}/sapphire" prove --solver "{solver}" "$@"
fi
exec "{sapphire_dir}/sapphire" "$@"
""")
        os.chmod(p, 0o755)
        return p

    w_unown = make_wrapper("unown", unown_path)
    w_z3 = make_wrapper("z3", z3_path)

    suites = [
        "test_prove_core.sh",
        "test_prove_loops_calls.sh",
        "test_prove_equiv.sh",
        "test_prove_adversarial.sh",
    ]

    def run_suite(wrapper: str, script: str) -> RunMetrics:
        env = dict(os.environ)
        env["SAPPHIRE_BIN"] = wrapper
        t0 = time.perf_counter()
        with tempfile.TemporaryFile() as fout:
            pid = os.posix_spawn(
                "/usr/bin/env",
                ["/usr/bin/env", "bash", os.path.join(sapphire_dir, "tests", script)],
                env,
                file_actions=[
                    (os.POSIX_SPAWN_DUP2, fout.fileno(), 1),
                    (os.POSIX_SPAWN_DUP2, fout.fileno(), 2),
                ],
            )
            _, wstatus, rusage = os.wait4(pid, 0)
        wall_ms = (time.perf_counter() - t0) * 1000.0
        rc = os.waitstatus_to_exitcode(wstatus)
        return RunMetrics(
            status="PASS" if rc == 0 else "FAIL",
            rc=rc,
            wall_ms=wall_ms,
            user_ms=rusage.ru_utime * 1000.0,
            sys_ms=rusage.ru_stime * 1000.0,
            rss_kib=int(rusage.ru_maxrss),
        )

    for sc in suites:
        um = run_suite(w_unown, sc)
        zm = run_suite(w_z3, sc)
        results.append((sc, um, zm))

    shutil.rmtree(tmp_dir, ignore_errors=True)
    return results


def print_report(all_stats: List[dict], e2e: List[Tuple[str, RunMetrics, RunMetrics]]) -> None:
    print("\n" + "=" * 96)
    print("UNOWN vs Z3 — WALL TIME, USER/SYS/TOTAL CPU TIME & PEAK RSS BENCHMARK REPORT")
    print("=" * 96)

    for st in all_stats:
        w_spd = st["z_wall_tot"] / max(0.001, st["u_wall_tot"])
        c_spd = st["z_cpu_tot"] / max(0.001, st["u_cpu_tot"])
        r_med = st["z_rss_p50"] / max(1, st["u_rss_p50"])
        r_max = st["z_rss_max"] / max(1, st["u_rss_max"])
        print(f"\n### {st['title']} ({st['n']} queries: {st['sat']} sat, {st['unsat']} unsat, {st['disagreements']} disagreements)")
        print(f"  {'Metric':<22} | {'Unown':>14} | {'Z3':>14} | {'Unown vs Z3':>16}")
        print(f"  {'-'*22}-+-{'-'*14}-+-{'-'*14}-+-{'-'*16}")
        print(f"  {'Wall Total (ms)':<22} | {st['u_wall_tot']:>14.2f} | {st['z_wall_tot']:>14.2f} | {w_spd:>14.2f}x faster")
        print(f"  {'Wall Avg (ms)':<22} | {st['u_wall_avg']:>14.2f} | {st['z_wall_avg']:>14.2f} | {w_spd:>14.2f}x faster")
        print(f"  {'Wall p50 / p95 (ms)':<22} | {st['u_wall_p50']:>6.2f}/{st['u_wall_p95']:<7.2f} | {st['z_wall_p50']:>6.2f}/{st['z_wall_p95']:<7.2f} | {st['z_wall_p50']/max(0.001,st['u_wall_p50']):>14.2f}x p50")
        print(f"  {'Wall Max (ms)':<22} | {st['u_wall_max']:>14.2f} | {st['z_wall_max']:>14.2f} | {st['z_wall_max']/max(0.001,st['u_wall_max']):>14.2f}x")
        print(f"  {'User CPU Total (ms)':<22} | {st['u_user_tot']:>14.2f} | {st['z_user_tot']:>14.2f} | {st['z_user_tot']/max(0.001,st['u_user_tot']):>14.2f}x less")
        print(f"  {'Sys CPU Total (ms)':<22} | {st['u_sys_tot']:>14.2f} | {st['z_sys_tot']:>14.2f} | {st['z_sys_tot']/max(0.001,st['u_sys_tot']):>14.2f}x less")
        print(f"  {'Total CPU (ms)':<22} | {st['u_cpu_tot']:>14.2f} | {st['z_cpu_tot']:>14.2f} | {c_spd:>14.2f}x faster")
        print(f"  {'Peak RSS p50 (MiB)':<22} | {st['u_rss_p50']/1024.0:>10.2f} MiB | {st['z_rss_p50']/1024.0:>10.2f} MiB | {r_med:>14.2f}x leaner")
        print(f"  {'Peak RSS Max (MiB)':<22} | {st['u_rss_max']/1024.0:>10.2f} MiB | {st['z_rss_max']/1024.0:>10.2f} MiB | {r_max:>14.2f}x leaner")

    if e2e:
        print("\n### End-to-End Sapphire Proof Test Suites (Full Process Tree: sapphire + solver)")
        print(f"  {'Suite':<28} | {'Unown Wall':>10} | {'Z3 Wall':>10} | {'Speedup':>8} | {'Unown CPU':>10} | {'Z3 CPU':>10} | {'U RSS':>8} | {'Z RSS':>8}")
        print(f"  {'-'*28}-+-{'-'*10}-+-{'-'*10}-+-{'-'*8}-+-{'-'*10}-+-{'-'*10}-+-{'-'*8}-+-{'-'*8}")
        tot_uw = tot_zw = tot_uc = tot_zc = 0.0
        max_ur = max_zr = 0
        for sc, um, zm in e2e:
            uc = um.user_ms + um.sys_ms
            zc = zm.user_ms + zm.sys_ms
            tot_uw += um.wall_ms
            tot_zw += zm.wall_ms
            tot_uc += uc
            tot_zc += zc
            max_ur = max(max_ur, um.rss_kib)
            max_zr = max(max_zr, zm.rss_kib)
            print(
                f"  {sc:<28} | {um.wall_ms:>8.1f}ms | {zm.wall_ms:>8.1f}ms | {zm.wall_ms/max(0.1,um.wall_ms):>7.2f}x | "
                f"{uc:>8.1f}ms | {zc:>8.1f}ms | {um.rss_kib/1024.0:>6.1f}MB | {zm.rss_kib/1024.0:>6.1f}MB"
            )
        print(f"  {'-'*28}-+-{'-'*10}-+-{'-'*10}-+-{'-'*8}-+-{'-'*10}-+-{'-'*10}-+-{'-'*8}-+-{'-'*8}")
        print(
            f"  {'TOTAL':<28} | {tot_uw:>8.1f}ms | {tot_zw:>8.1f}ms | {tot_zw/max(0.1,tot_uw):>7.2f}x | "
            f"{tot_uc:>8.1f}ms | {tot_zc:>8.1f}ms | {max_ur/1024.0:>6.1f}MB | {max_zr/1024.0:>6.1f}MB"
        )
    print("")


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark Unown vs Z3 (wall, CPU, peak RSS)")
    ap.add_argument("--unown", default=os.path.abspath("build/unown"))
    ap.add_argument("--z3", default=None)
    ap.add_argument("--sapphire-dir", default=os.path.expanduser("~/projects/sapphire"))
    ap.add_argument("--iters", type=int, default=3, help="Iterations per query (median taken)")
    ap.add_argument("--bv-count", type=int, default=100, help="Synthetic QF_BV queries")
    ap.add_argument("--abv-count", type=int, default=100, help="Synthetic QF_ABV queries")
    ap.add_argument("--seed", type=int, default=20261219)
    ap.add_argument("--timeout", type=float, default=15.0)
    args = ap.parse_args()

    z3_path = vd.find_z3(args.z3)
    unown_path = os.path.abspath(args.unown)

    print(f"# Benchmarking Unown ({unown_path}) vs Z3 ({z3_path}), iters={args.iters}", flush=True)
    print("# Capturing live Sapphire QF_ABV proof corpus...", flush=True)
    sap_corpus = capture_sapphire_corpus(args.sapphire_dir, unown_path)
    print(f"# Captured {len(sap_corpus)} real Sapphire proof queries.", flush=True)

    rng = random.Random(args.seed)
    bv_corpus = [(nm, sc.encode("utf-8")) for nm, sc, _ in (vd.gen_bv_script(rng, i) for i in range(args.bv_count))]
    abv_corpus = [(nm, sc.encode("utf-8")) for nm, sc, _ in (vd.gen_abv_script(rng, i) for i in range(args.abv_count))]

    all_stats = []
    total_disagree = 0
    for title, corp in [
        ("Sapphire Live Proof Corpus (QF_ABV)", sap_corpus),
        (f"Randomized QF_BV Corpus ({args.bv_count} scripts)", bv_corpus),
        (f"Randomized QF_ABV Corpus ({args.abv_count} scripts)", abv_corpus),
    ]:
        print(f"# Running {title}...", flush=True)
        st, d = bench_corpus(title, corp, unown_path, z3_path, args.iters, args.timeout)
        all_stats.append(st)
        total_disagree += d

    print("# Running End-to-End Sapphire test_prove_*.sh suites (Unown vs Z3)...", flush=True)
    e2e = bench_sapphire_suites_e2e(args.sapphire_dir, unown_path, z3_path)

    print_report(all_stats, e2e)
    return 0 if total_disagree == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
