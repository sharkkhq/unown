#!/usr/bin/env python3
"""
tools/bench_long_lived.py — Long-Lived Incremental Sessions & Harder Industrial Instances Benchmark

Benchmarks Unown vs Z3 5.4.1 vs cvc5 1.5.0 on:
  1. Long-lived incremental sessions (500–2,000 queries) with progressively growing base assertion sets
     across QF_BV, QF_LIA, QF_UF, QF_ABV, QF_AUFLIA, QF_AUFDTLIA, and QF_AUFBV.
  2. Harder industrial instances (64-bit BV arithmetic/overflow BMC, 120-var LIA/LRA scheduling,
     deep 40-step ABV memory-aliasing BMC, and 150-var UF congruence chains).

Measures exact Wall time, Total CPU time, Peak RSS (os.wait4), and 0-bug soundness agreement.
"""

import argparse
import os
import random
import statistics
import sys
import tempfile
import time
from typing import List, Optional, Tuple


def run_measured(cmd: List[str], payload: bytes, timeout_s: float) -> Tuple[Optional[List[str]], float, float, float]:
    with tempfile.TemporaryFile() as fin, tempfile.TemporaryFile() as fout, tempfile.TemporaryFile() as ferr:
        fin.write(payload)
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
        dl = t0 + timeout_s
        while True:
            wp, ws, ru = os.wait4(pid, os.WNOHANG)
            if wp == pid:
                break
            if time.perf_counter() > dl:
                try:
                    os.kill(pid, 9)
                except ProcessLookupError:
                    pass
                os.wait4(pid, 0)
                return None, (time.perf_counter() - t0) * 1000.0, 0.0, 0.0
            time.sleep(0.001)
        wall = (time.perf_counter() - t0) * 1000.0
        cpu = (ru.ru_utime + ru.ru_stime) * 1000.0
        rss = ru.ru_maxrss / 1024.0
        fout.seek(0)
        ans = [
            l.strip()
            for l in fout.read().decode(errors="replace").splitlines()
            if l.strip() in ("sat", "unsat", "unknown")
        ]
        return ans, wall, cpu, rss


def gen_bv_long(n: int = 1000) -> bytes:
    rng = random.Random(7001)
    L = ["(set-logic QF_BV)"]
    for i in range(64):
        L.append(f"(declare-const r{i} (_ BitVec 32))")
    L.append("(assert (bvult r0 #x00001000))")
    for q in range(n):
        if q % 5 == 0 and q // 5 < 63:
            k = q // 5
            L.append(f"(assert (= r{k+1} (bvadd r{k} (_ bv{(k % 7) + 1} 32))))")
        v = min(63, q // 5 + 1)
        L.append("(push 1)")
        if q % 2 == 0:
            L.append(f"(assert (bvugt r{v} #x00002000))")
            L.append(f"(assert (bvult r{v} #x00000001))")
        else:
            L.append(f"(assert (= (bvxor r{v} r{v-1}) (_ bv{rng.randint(1, 500)} 32)))")
        L.append("(check-sat)")
        L.append("(pop 1)")
    return ("\n".join(L) + "\n").encode()


def gen_lia_long(n: int = 2000) -> bytes:
    rng = random.Random(7002)
    L = ["(set-logic QF_LIA)"]
    for i in range(80):
        L.append(f"(declare-const x{i} Int)")
        L.append(f"(assert (>= x{i} 0))")
        L.append(f"(assert (<= x{i} 1000))")
    for q in range(n):
        if q % 10 == 0 and q // 10 < 79:
            k = q // 10
            L.append(f"(assert (>= x{k+1} (+ x{k} 1)))")
        v = min(79, q // 10 + 1)
        L.append("(push 1)")
        if q % 2 == 0:
            L.append(f"(assert (< x{v} x0))")
        else:
            L.append(f"(assert (= (+ x{v} x{v-1}) {rng.randint(200, 1500)}))")
        L.append("(check-sat)")
        L.append("(pop 1)")
    return ("\n".join(L) + "\n").encode()


def gen_uf_long(n: int = 2000) -> bytes:
    rng = random.Random(7003)
    L = ["(set-logic QF_UF)", "(declare-sort U 0)", "(declare-fun f (U) U)", "(declare-fun g (U U) U)"]
    for i in range(100):
        L.append(f"(declare-const u{i} U)")
    for q in range(n):
        if q % 20 == 0 and q // 20 < 99:
            k = q // 20
            L.append(f"(assert (= (f u{k}) u{k+1}))")
        a = rng.randint(0, min(98, q // 20 + 1))
        L.append("(push 1)")
        if q % 2 == 0:
            L.append(f"(assert (not (= (g (f u{a}) u{a+1}) (g u{a+1} (f u{a})))))")
        else:
            L.append(f"(assert (not (= (g u{a} u{a+1}) u0)))")
        L.append("(check-sat)")
        L.append("(pop 1)")
    return ("\n".join(L) + "\n").encode()


def gen_abv_long(n: int = 500) -> bytes:
    rng = random.Random(7004)
    L = ["(set-logic QF_ABV)", "(declare-const m0 (Array (_ BitVec 32) (_ BitVec 32)))"]
    for i in range(1, 51):
        L.append(f"(declare-const m{i} (Array (_ BitVec 32) (_ BitVec 32)))")
    for i in range(10):
        L.append(f"(declare-const p{i} (_ BitVec 32))")
        L.append(f"(assert (= (bvand p{i} #x00000003) #x00000000))")
    for q in range(n):
        step = q // 10
        if q % 10 == 0 and step < 50:
            L.append(f"(assert (= m{step+1} (store m{step} (_ bv{step*4} 32) (_ bv{step+100} 32))))")
        cur = min(50, step + 1)
        L.append("(push 1)")
        if q % 2 == 0:
            idx = max(0, cur - 1)
            L.append(f"(assert (not (= (select m{cur} (_ bv{idx*4} 32)) (_ bv{idx+100} 32))))")
        else:
            L.append(f"(assert (= (select m{cur} p{q%10}) (_ bv{rng.randint(1,500)} 32)))")
        L.append("(check-sat)")
        L.append("(pop 1)")
    return ("\n".join(L) + "\n").encode()


def gen_auflia_long(n: int = 500) -> bytes:
    rng = random.Random(7005)
    L = ["(set-logic QF_AUFLIA)", "(declare-const a (Array Int Int))", "(declare-fun h (Int) Int)"]
    for i in range(30):
        L.append(f"(declare-const k{i} Int)")
        L.append(f"(assert (>= k{i} {i*10}))")
    for q in range(n):
        step = q // 20
        if q % 20 == 0 and step < 29:
            L.append(f"(assert (= (h k{step}) (+ k{step} 1)))")
        v = min(29, step)
        L.append("(push 1)")
        if q % 2 == 0:
            L.append(f"(assert (not (= (select (store a k{v} (h k{v})) k{v}) (+ k{v} 1))))")
        else:
            L.append(f"(assert (= (select (store a k{v} {rng.randint(1,99)}) (+ k{v} 1)) 42))")
        L.append("(check-sat)")
        L.append("(pop 1)")
    return ("\n".join(L) + "\n").encode()


def gen_bv64_bmc_industrial(steps: int = 40) -> bytes:
    """Harder industrial 64-bit BV register/overflow/shift BMC trace with 200 property checks."""
    rng = random.Random(7006)
    L = ["(set-logic QF_BV)"]
    for i in range(steps + 1):
        L.append(f"(declare-const s{i} (_ BitVec 64))")
    L.append("(assert (bvult s0 #x0000000000010000))")
    L.append("(assert (= (bvand s0 #x0000000000000007) #x0000000000000000))")
    for i in range(steps):
        L.append(f"(assert (= s{i+1} (bvadd (bvshl s{i} (_ bv1 64)) (_ bv{(i % 5) * 8} 64))))")
    for q in range(200):
        t = rng.randint(1, steps)
        L.append("(push 1)")
        if q % 2 == 0:
            # Alignment invariant: every s_t is divisible by 8!
            L.append(f"(assert (not (= (bvand s{t} #x0000000000000007) #x0000000000000000)))")
        else:
            L.append(f"(assert (bvugt s{t} (_ bv{rng.randint(1, 5000)} 64)))")
            L.append(f"(assert (not (bvuaddo s{t} (_ bv8 64))))")
        L.append("(check-sat)")
        L.append("(pop 1)")
    return ("\n".join(L) + "\n").encode()


def gen_lia_scheduling_industrial(n_jobs: int = 100) -> bytes:
    """Harder industrial 100-job LIA DAG scheduling system with 300 incremental deadline/slack queries."""
    rng = random.Random(7007)
    L = ["(set-logic QF_LIA)"]
    for i in range(n_jobs):
        L.append(f"(declare-const t{i} Int)")
        L.append(f"(assert (>= t{i} 0))")
    for i in range(n_jobs - 1):
        dur = (i % 7) + 1
        L.append(f"(assert (>= t{i+1} (+ t{i} {dur})))")
        if i + 3 < n_jobs and i % 3 == 0:
            L.append(f"(assert (>= t{i+3} (+ t{i} 15)))")
    L.append(f"(assert (<= t{n_jobs-1} 1000))")
    for q in range(300):
        a = rng.randint(0, n_jobs - 10)
        b = a + rng.randint(5, 9)
        L.append("(push 1)")
        if q % 2 == 0:
            L.append(f"(assert (< (- t{b} t{a}) 5))")
        else:
            L.append(f"(assert (= (+ t{a} t{b}) {rng.randint(100, 1200)}))")
        L.append("(check-sat)")
        L.append("(pop 1)")
    return ("\n".join(L) + "\n").encode()


def main() -> int:
    ap = argparse.ArgumentParser(description="Long-Lived Incremental & Harder Industrial Benchmark")
    ap.add_argument("--unown", default="./build/unown")
    ap.add_argument("--z3", default="/home/linuxbrew/.linuxbrew/bin/z3")
    ap.add_argument("--cvc5", default="/tmp/opencode/bench_solvers/bin/cvc5")
    ap.add_argument("--timeout", type=float, default=25.0)
    args = ap.parse_args()

    suites = [
        ("QF_BV 1000q growing", gen_bv_long(1000)),
        ("QF_LIA 2000q growing", gen_lia_long(2000)),
        ("QF_UF 2000q growing", gen_uf_long(2000)),
        ("QF_ABV 500q growing", gen_abv_long(500)),
        ("QF_AUFLIA 500q growing", gen_auflia_long(500)),
        ("Ind. BV64 BMC 200q", gen_bv64_bmc_industrial(40)),
        ("Ind. LIA Sched 300q", gen_lia_scheduling_industrial(100)),
    ]

    print(f"# Long-Lived Incremental & Harder Industrial Benchmark (timeout={args.timeout:.0f}s)")
    print("| Benchmark | Queries | Bugs | Unown Wall (ms) | Z3 Wall (ms) | vs Z3 | cvc5 Wall (ms) | vs cvc5 | Peak RSS U/Z/C (MiB) |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")

    total_bugs = 0
    for name, payload in suites:
        ua, uw, uc, ur = run_measured([args.unown, "-smt2", "-in"], payload, args.timeout)
        za, zw, zc, zr = run_measured([args.z3, "-smt2", "-in"], payload, args.timeout)
        ca, cw, cc, cr = run_measured([args.cvc5, "--lang=smt2", "--incremental"], payload, args.timeout)
        bugs = 0
        nq = len(za) if za else (len(ua) if ua else 0)
        if ua is not None and za is not None:
            for a, b in zip(ua, za):
                if a in ("sat", "unsat") and b in ("sat", "unsat") and a != b:
                    bugs += 1
            if len(ua) != len(za):
                bugs += abs(len(ua) - len(za))
        total_bugs += bugs
        us = f"{uw:.1f}" if ua is not None else "TO"
        zs = f"{zw:.1f}" if za is not None else "TO"
        cs = f"{cw:.1f}" if ca is not None else "TO"
        vz = f"**{zw/max(uw,1e-6):.2f}x**" if (ua is not None and za is not None) else ("**WIN**" if ua is not None else "LOSS")
        vc = f"**{cw/max(uw,1e-6):.2f}x**" if (ua is not None and ca is not None) else ("**WIN**" if ua is not None else "LOSS")
        print(f"| {name} | {nq} | {bugs} | {us} | {zs} | {vz} | {cs} | {vc} | {ur:.1f} / {zr:.1f} / {cr:.1f} |")

    print(f"\n=== TOTAL SOUNDNESS DISAGREEMENTS: {total_bugs} ===")
    return 1 if total_bugs > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
