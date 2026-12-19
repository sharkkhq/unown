#!/usr/bin/env python3
"""
tools/bench_steady.py — Full 700–850+ Case One-Shot & Steady-State Multi-Solver Benchmark Suite

Measures exact kernel metrics (os.wait4: Wall, User CPU, Sys CPU, Total CPU, Peak RSS) and
zero-disagreement soundness across 17 theories in BOTH execution regimes:
  1. One-Shot Mode: fresh solver process per query (cold-start + solve latency)
  2. Steady-State (reset) Mode: 1 persistent solver process streaming all queries separated by (reset)
  3. Steady-State Incremental (push/pop) Mode: 1 persistent solver process streaming 100 incremental queries

Compares Unown vs Z3 5.4.1 (and cvc5 1.5.0 where supported).
"""

import argparse
import os
import random
import statistics
import sys
import tempfile
import time
from typing import Callable, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench_vs_z3 as bz
import vapor_diff as vd


def gen_ax_script(rng: random.Random, idx: int) -> Tuple[str, str]:
    lines = ["(set-logic QF_AX)", "(declare-sort I 0)", "(declare-sort E 0)"]
    lines += [
        "(declare-const a (Array I E))",
        "(declare-const b (Array I E))",
        "(declare-const i I)",
        "(declare-const j I)",
        "(declare-const k I)",
        "(declare-const v E)",
        "(declare-const w E)",
    ]
    kind = idx % 4
    if kind == 0:
        lines.append("(assert (= b (store (store a i v) j w)))")
        lines.append("(assert (not (= i j)))")
        lines.append("(assert (not (= (select b i) v)))")
    elif kind == 1:
        lines.append("(assert (= b (store a i v)))")
        lines.append("(assert (= (select a i) v))")
        lines.append("(assert (not (= a b)))")
    elif kind == 2:
        lines.append("(assert (= b (store (store a i v) j w)))")
        lines.append("(assert (not (= (select b k) (select a k))))")
        lines.append("(assert (not (= k i)))")
        lines.append("(assert (not (= k j)))")
    else:
        lines.append("(assert (= b (store a i v)))")
        lines.append("(assert (not (= v w)))")
        lines.append("(assert (= (select b j) w))")
    lines.append("(check-sat)")
    return f"ax_{idx}", "\n".join(lines) + "\n"


def gen_auflia_script(rng: random.Random, idx: int) -> Tuple[str, str]:
    lines = [
        "(set-logic QF_AUFLIA)",
        "(declare-const a (Array Int Int))",
        "(declare-const b (Array Int Int))",
        "(declare-const i Int)",
        "(declare-const j Int)",
        "(declare-const k Int)",
        "(declare-fun f (Int) Int)",
    ]
    c1 = rng.randint(1, 9)
    c2 = rng.randint(1, 9)
    kind = idx % 4
    if kind == 0:
        lines.append(f"(assert (= b (store a (+ i {c1}) (+ (f i) {c2}))))")
        lines.append(f"(assert (= j (+ i {c1})))")
        lines.append(f"(assert (not (= (select b j) (+ (f (- j {c1})) {c2}))))")
    elif kind == 1:
        lines.append(f"(assert (= b (store a i {c1})))")
        lines.append("(assert (> j i))")
        lines.append(f"(assert (= (select b j) (+ (select a j) {c2})))")
    elif kind == 2:
        lines.append(f"(assert (= (f (+ i {c1})) (select (store a (+ i {c1}) {c2}) j)))")
        lines.append(f"(assert (= j (+ i {c1})))")
        lines.append(f"(assert (>= (f j) {c2}))")
    else:
        lines.append(f"(assert (= b (store (store a i {c1}) (+ i 1) {c2})))")
        lines.append("(assert (<= i k))")
        lines.append("(assert (<= k (+ i 1)))")
        lines.append(f"(assert (= (select b k) (+ {c1} {c2})))")
    lines.append("(check-sat)")
    return f"auflia_{idx}", "\n".join(lines) + "\n"


def gen_ufdtlia_script(rng: random.Random, idx: int) -> Tuple[str, str]:
    lines = [
        "(set-logic QF_AUFDTLIA)",
        "(declare-datatype Option (par (T) ((none) (some (val T)))))",
        "(declare-datatype Pair (par (X Y) ((mk-pair (fst X) (snd Y)))))",
        "(declare-const o1 (Option Int))",
        "(declare-const o2 (Option Int))",
        "(declare-const p (Pair Int (Option Int)))",
        "(declare-const x Int)",
        "(declare-const y Int)",
        "(declare-fun h ((Option Int)) Int)",
    ]
    c = rng.randint(1, 20)
    kind = idx % 5
    if kind == 0:
        lines.append(f"(assert (= o1 (some (+ x {c}))))")
        lines.append(f"(assert (= o2 (some (+ y {c}))))")
        lines.append("(assert (= o1 o2))")
        lines.append("(assert (not (= x y)))")
    elif kind == 1:
        lines.append(f"(assert (= p (mk-pair x (some (+ x {c})))))")
        lines.append(f"(assert (> (val (snd p)) (+ (fst p) {c - 1})))")
        lines.append("(assert ((_ is some) (snd p)))")
    elif kind == 2:
        lines.append(f"(assert (= o1 (some {c})))")
        lines.append("(assert (= o1 (as none (Option Int))))")
    elif kind == 3:
        lines.append(f"(assert (= (h (some (+ x 1))) (+ x {c})))")
        lines.append("(assert (= y (+ x 1)))")
        lines.append(f"(assert (not (= (h (some y)) (+ x {c}))))")
    else:
        lines.append("(declare-const arr (Array Int (Option Int)))")
        lines.append(f"(assert (= (select (store arr x (some {c})) x) o1))")
        lines.append(f"(assert (= (val o1) {c}))")
    lines.append("(check-sat)")
    return f"ufdtlia_{idx}", "\n".join(lines) + "\n"


def gen_ufbv_script(rng: random.Random, idx: int) -> Tuple[str, str]:
    w = rng.choice([8, 16, 32])
    c = rng.randint(1, 200)
    lines = [
        "(set-logic QF_UFBV)",
        f"(declare-const x (_ BitVec {w}))",
        f"(declare-const y (_ BitVec {w}))",
        f"(declare-fun f ((_ BitVec {w})) (_ BitVec {w}))",
        f"(declare-fun g ((_ BitVec {w}) (_ BitVec {w})) (_ BitVec {w}))",
    ]
    kind = idx % 4
    if kind == 0:
        lines.append(f"(assert (= (bvadd x (_ bv{c} {w})) y))")
        lines.append(f"(assert (not (= (f (bvadd x (_ bv{c} {w}))) (f y))))")
    elif kind == 1:
        lines.append(f"(assert (= (f x) (_ bv{c} {w})))")
        lines.append("(assert (not (= (f x) (f y))))")
        lines.append("(assert (bvult x y))")
    elif kind == 2:
        lines.append("(assert (= (bvxor x y) (_ bv0 " + str(w) + ")))")
        lines.append("(assert (not (= (g x y) (g y x))))")
    else:
        lines.append(f"(assert (= (g x (f x)) (_ bv{c} {w})))")
        lines.append(f"(assert (= (f y) (f x)))")
    lines.append("(check-sat)")
    return f"ufbv_{idx}", "\n".join(lines) + "\n"


def gen_aufbv_script(rng: random.Random, idx: int) -> Tuple[str, str]:
    w = rng.choice([8, 16])
    c1 = rng.randint(1, 200)
    c2 = rng.randint(1, 200)
    lines = [
        "(set-logic QF_AUFBV)",
        "(declare-sort Tag 0)",
        f"(declare-const mem (Array (_ BitVec {w}) (_ BitVec {w})))",
        f"(declare-const x (_ BitVec {w}))",
        f"(declare-const y (_ BitVec {w}))",
        "(declare-const t1 Tag)",
        "(declare-const t2 Tag)",
        f"(declare-fun addr (Tag) (_ BitVec {w}))",
    ]
    kind = idx % 3
    if kind == 0:
        lines.append("(assert (= t1 t2))")
        lines.append(f"(assert (not (= (select (store mem (addr t1) (_ bv{c1} {w})) (addr t2)) (_ bv{c1} {w}))))")
    elif kind == 1:
        lines.append("(assert (not (= t1 t2)))")
        lines.append(f"(assert (= (select (store mem (addr t1) (_ bv{c1} {w})) x) (_ bv{c2} {w})))")
    else:
        lines.append(f"(assert (= x (addr t1)))")
        lines.append(f"(assert (= y (addr t2)))")
        lines.append(f"(assert (= (select (store mem x (_ bv{c1} {w})) y) (_ bv{c1} {w})))")
    lines.append("(check-sat)")
    return f"aufbv_{idx}", "\n".join(lines) + "\n"


def gen_bv_ext_script(rng: random.Random, idx: int) -> Tuple[str, str]:
    if idx % 3 == 0:
        w = rng.choice([8, 16, 32, 64])
        op = rng.choice(["bvuaddo", "bvsaddo", "bvusubo", "bvssubo", "bvumulo", "bvsdivo"])
        lines = [
            "(set-logic QF_BV)",
            f"(declare-const x (_ BitVec {w}))",
            f"(declare-const y (_ BitVec {w}))",
            f"(assert ({op} x y))",
            f"(assert (bvult x (_ bv{(1 << min(w - 1, 16)) - 1} {w})))",
            "(check-sat)",
        ]
        return f"bvovf_{idx}", "\n".join(lines) + "\n"
    return vd.gen_bv_script(rng, idx)


def gen_slia_ext_script(rng: random.Random, idx: int) -> Tuple[str, str]:
    if idx % 4 == 0:
        lines = [
            "(set-logic QF_SLIA)",
            "(declare-const s String)",
            "(declare-const r String)",
            '(assert (= r (str.replace_all "ab-ab-c" "ab" "xy")))',
            '(assert (= r "xy-xy-c"))',
            '(assert (str.contains s "xy"))',
            "(assert (<= (str.len s) 6))",
            "(check-sat)",
        ]
        return f"slia_ra_{idx}", "\n".join(lines) + "\n"
    return vd.gen_str_script(rng, idx)


def parse_statuses(stdout_bytes: bytes) -> List[str]:
    out = []
    for ln in stdout_bytes.decode(errors="replace").splitlines():
        s = ln.strip()
        if s in ("sat", "unsat", "unknown"):
            out.append(s)
        elif s.startswith("(error"):
            out.append("error")
    return out


def run_stream_measured(cmd: List[str], payload: bytes, timeout_s: float) -> Tuple[List[str], bz.RunMetrics]:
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
        deadline = t0 + timeout_s
        rusage = None
        wstatus = 0
        while True:
            wpid, wstatus, rusage = os.wait4(pid, os.WNOHANG)
            if wpid == pid:
                break
            if time.perf_counter() > deadline:
                try:
                    os.kill(pid, 9)
                except ProcessLookupError:
                    pass
                _, wstatus, rusage = os.wait4(pid, 0)
                return ["timeout"], bz.RunMetrics("timeout", -9, (time.perf_counter() - t0) * 1000.0, 0.0, 0.0, 0)
            time.sleep(0.0005)
        wall_ms = (time.perf_counter() - t0) * 1000.0
        rc = os.waitstatus_to_exitcode(wstatus)
        fout.seek(0)
        out_b = fout.read()
        sts = parse_statuses(out_b)
        m = bz.RunMetrics(
            status="ok" if rc == 0 else "error",
            rc=rc,
            wall_ms=wall_ms,
            user_ms=rusage.ru_utime * 1000.0,
            sys_ms=rusage.ru_stime * 1000.0,
            rss_kib=int(rusage.ru_maxrss),
        )
        return sts, m


def build_steady_stream(items: List[Tuple[str, bytes]]) -> bytes:
    chunks = []
    for i, (_, sc) in enumerate(items):
        if i > 0:
            chunks.append(b"(reset)\n")
        chunks.append(sc)
    return b"".join(chunks)


def build_incremental_stream(theory: str, n_queries: int, seed: int) -> bytes:
    rng = random.Random(seed)
    if theory == "QF_BV":
        lines = ["(set-logic QF_BV)", "(declare-const x (_ BitVec 32))", "(declare-const y (_ BitVec 32))", "(assert (bvult x #x0000ffff))"]
        for i in range(n_queries):
            k = rng.randint(1, 500)
            lines.append("(push 1)")
            if i % 2 == 0:
                lines.append(f"(assert (= (bvadd x y) (_ bv{k} 32)))")
                lines.append(f"(assert (bvugt x (_ bv{k} 32)))")
                lines.append("(assert (not (bvuaddo x y)))")
            else:
                lines.append(f"(assert (= (bvxor x y) (_ bv{k} 32)))")
                lines.append(f"(assert (bvugt y (_ bv{k // 2} 32)))")
            lines.append("(check-sat)")
            lines.append("(pop 1)")
        return ("\n".join(lines) + "\n").encode()
    if theory == "QF_LIA":
        lines = ["(set-logic QF_LIA)", "(declare-const x Int)", "(declare-const y Int)", "(declare-const z Int)", "(assert (>= x 0))", "(assert (>= y 0))"]
        for i in range(n_queries):
            k = rng.randint(5, 100)
            lines.append("(push 1)")
            if i % 2 == 0:
                lines.append(f"(assert (= (+ (* 2 x) (* 2 y)) {2 * k + 1}))")
            else:
                lines.append(f"(assert (= (+ x (* 2 y)) {k}))")
                lines.append(f"(assert (= z (- x y)))")
                lines.append("(assert (>= z 1))")
            lines.append("(check-sat)")
            lines.append("(pop 1)")
        return ("\n".join(lines) + "\n").encode()
    if theory == "QF_UF":
        lines = ["(set-logic QF_UF)", "(declare-sort U 0)", "(declare-const a U)", "(declare-const b U)", "(declare-const c U)", "(declare-fun f (U) U)", "(declare-fun g (U U) U)"]
        for i in range(n_queries):
            lines.append("(push 1)")
            if i % 2 == 0:
                lines.append("(assert (= a b))")
                lines.append("(assert (= (f b) c))")
                lines.append("(assert (not (= (g (f a) c) (g c (f b)))))")
            else:
                lines.append("(assert (= (f a) b))")
                lines.append("(assert (not (= (g a b) (g b a))))")
            lines.append("(check-sat)")
            lines.append("(pop 1)")
        return ("\n".join(lines) + "\n").encode()
    if theory == "QF_AUFDTLIA":
        lines = [
            "(set-logic QF_AUFDTLIA)",
            "(declare-datatype Option (par (T) ((none) (some (val T)))))",
            "(declare-const a (Array Int (Option Int)))",
            "(declare-const i Int)",
            "(declare-const j Int)",
            "(declare-const o (Option Int))",
        ]
        for i in range(n_queries):
            k = rng.randint(1, 50)
            lines.append("(push 1)")
            if i % 2 == 0:
                lines.append(f"(assert (= o (select (store a i (some {k})) j)))")
                lines.append("(assert (= i j))")
                lines.append(f"(assert (not (= (val o) {k})))")
            else:
                lines.append(f"(assert (= o (select (store a i (some {k})) j)))")
                lines.append("(assert (> j i))")
                lines.append("(assert ((_ is some) o))")
            lines.append("(check-sat)")
            lines.append("(pop 1)")
        return ("\n".join(lines) + "\n").encode()
    if theory == "QF_AUFBV":
        lines = [
            "(set-logic QF_AUFBV)",
            "(declare-const a (Array (_ BitVec 8) (_ BitVec 8)))",
            "(declare-const x (_ BitVec 8))",
            "(declare-const y (_ BitVec 8))",
            "(declare-fun f ((_ BitVec 8)) (_ BitVec 8))",
        ]
        for i in range(n_queries):
            k = rng.randint(1, 200)
            lines.append("(push 1)")
            if i % 2 == 0:
                lines.append(f"(assert (= (bvadd x (_ bv{k % 16} 8)) y))")
                lines.append(f"(assert (not (= (select (store a (f x) (_ bv{k} 8)) (f y)) (_ bv{k} 8))))")
                lines.append(f"(assert (= x y))")
            else:
                lines.append(f"(assert (= (f x) (_ bv{k} 8)))")
                lines.append(f"(assert (= (select (store a x (f x)) y) (_ bv{k} 8)))")
            lines.append("(check-sat)")
            lines.append("(pop 1)")
        return ("\n".join(lines) + "\n").encode()
    raise ValueError(theory)


def gen_suite(name: str, gen_fn: Callable, count: int, seed: int, strip_get_obj: bool = False):
    rng = random.Random(seed)
    items = []
    for i in range(count):
        tup = gen_fn(rng, i)
        nm, sc = tup[0], tup[1]
        if strip_get_obj:
            sc = sc.replace("(get-objectives)\n", "")
        items.append((nm, sc.encode()))
    return name, items


def main() -> int:
    ap = argparse.ArgumentParser(description="Full 700–850+ Case One-Shot & Steady-State Benchmark")
    ap.add_argument("--unown", default="build/unown")
    ap.add_argument("--cvc5", default="/tmp/opencode/bench_solvers/bin/cvc5")
    ap.add_argument("--count", type=int, default=50, help="Queries per theory (50 * 17 = 850 cases)")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--mode", choices=["oneshot", "steady", "both"], default="both")
    ap.add_argument("--timeout", type=float, default=30.0)
    args = ap.parse_args()

    unown = os.path.abspath(args.unown)
    z3 = vd.find_z3(None)
    cvc5 = args.cvc5 if os.path.exists(args.cvc5) else None
    count = args.count

    suites = [
        gen_suite("QF_BOOL", vd.gen_bool_script, count, 1001),
        gen_suite("QF_UF", vd.gen_uf_script, count, 1002),
        gen_suite("QF_BV+Ovf", gen_bv_ext_script, count, 1003),
        gen_suite("QF_ABV", vd.gen_abv_script, count, 1004),
        gen_suite("QF_UFBV", gen_ufbv_script, count, 1018),
        gen_suite("QF_AUFBV", gen_aufbv_script, count, 1019),
        gen_suite("QF_AX", gen_ax_script, count, 1015),
        gen_suite("QF_LRA", lambda r, i: vd.gen_arith_script(r, i, "lra"), count, 1005),
        gen_suite("QF_LIA", lambda r, i: vd.gen_arith_script(r, i, "lia"), count, 1006),
        gen_suite("QF_NRA", lambda r, i: vd.gen_nla_script(r, i, "nra"), count, 1013),
        gen_suite("QF_NIA", lambda r, i: vd.gen_nla_script(r, i, "nia"), count, 1014),
        gen_suite("QF_FP", vd.gen_fp_script, count, 1007),
        gen_suite("QF_DT", vd.gen_dt_script, count, 1008),
        gen_suite("QF_AUFLIA", gen_auflia_script, count, 1016),
        gen_suite("QF_AUFDTLIA", gen_ufdtlia_script, count, 1017),
        gen_suite("QF_SLIA+RA", gen_slia_ext_script, count, 1009),
        gen_suite("OMT/MaxSMT", vd.gen_omt_script, count, 1010, strip_get_obj=True),
        gen_suite("Quantifiers", vd.gen_quant_script, count, 1011),
        gen_suite("CHC/HORN", vd.gen_chc_script, count, 1012),
    ]

    total_dis = 0
    total_cases = sum(len(items) for _, items in suites)

    if args.mode in ("oneshot", "both"):
        print(f"\n# 1. ONE-SHOT BENCHMARK ({total_cases} cases = {len(suites)} theories x {count}, median of {args.repeats})")
        print("| Theory | Cases | Bugs | Unown Wall (ms) | Z3 Wall (ms) | Wall Speedup | CPU Speedup | Peak RSS U/Z (MiB) |")
        print("|---|---:|---:|---:|---:|---:|---:|---:|")
        tuw = tzw = tuc = tzc = 0.0
        for nm, items in suites:
            u_walls, z_walls, u_cpus, z_cpus, u_rss, z_rss = [], [], [], [], [], []
            real_bugs = 0
            unk_cnt = 0
            for _, sc in items:
                uruns = [bz.run_measured([unown, "-smt2", "-in"], sc, 15.0) for _ in range(args.repeats)]
                zruns = [bz.run_measured([z3, "-smt2", "-in"], sc, 15.0) for _ in range(args.repeats)]
                u_med = sorted(uruns, key=lambda r: r.wall_ms)[len(uruns) // 2]
                z_med = sorted(zruns, key=lambda r: r.wall_ms)[len(zruns) // 2]
                u_parts = [p for p in u_med.status.split(",") if p]
                z_parts = [p for p in z_med.status.split(",") if p]
                if any(p == "unknown" for p in u_parts):
                    unk_cnt += 1
                elif len(u_parts) != len(z_parts) or any(a != b for a, b in zip(u_parts, z_parts) if a in ("sat", "unsat") and b in ("sat", "unsat")):
                    real_bugs += 1
                elif not u_parts or any(p not in ("sat", "unsat", "unknown") for p in u_parts):
                    real_bugs += 1
                u_walls.append(u_med.wall_ms); z_walls.append(z_med.wall_ms)
                u_cpus.append(u_med.user_ms + u_med.sys_ms); z_cpus.append(z_med.user_ms + z_med.sys_ms)
                u_rss.append(u_med.rss_kib); z_rss.append(z_med.rss_kib)
            uw, zw, uc, zc = sum(u_walls), sum(z_walls), sum(u_cpus), sum(z_cpus)
            ur, zr = max(u_rss) / 1024.0, max(z_rss) / 1024.0
            total_dis += real_bugs
            tuw += uw; tzw += zw; tuc += uc; tzc += zc
            print(f"| {nm} | {len(items)} | {real_bugs} ({unk_cnt}u) | {uw:.2f} | {zw:.2f} | **{zw/max(uw,1e-6):.2f}x** | **{zc/max(uc,1e-6):.2f}x** | {ur:.1f} / {zr:.1f} |")
        print(f"| **TOTAL ONE-SHOT** | **{total_cases}** | **{total_dis}** | **{tuw:.2f}** | **{tzw:.2f}** | **{tzw/max(tuw,1e-6):.2f}x** | **{tzc/max(tuc,1e-6):.2f}x** | — |")

    if args.mode in ("steady", "both"):
        print(f"\n# 2. STEADY-STATE `(reset)` STREAM BENCHMARK ({total_cases} cases, 1 persistent process/theory, median of {args.repeats})")
        hdr_c = " | cvc5 Wall (ms) | vs cvc5" if cvc5 else ""
        sep_c = "|---:|---:" if cvc5 else ""
        print(f"| Theory | Cases | Bugs | Unown Wall (ms) | Z3 Wall (ms) | vs Z3 Wall | vs Z3 CPU | Peak RSS U/Z (MiB){hdr_c} |")
        print(f"|---|---:|---:|---:|---:|---:|---:|---:{sep_c}|")
        tuw = tzw = tuc = tzc = 0.0
        for nm, items in suites:
            payload = build_steady_stream(items)
            u_runs = [run_stream_measured([unown, "-smt2", "-in"], payload, args.timeout) for _ in range(args.repeats)]
            z_runs = [run_stream_measured([z3, "-smt2", "-in"], payload, args.timeout) for _ in range(args.repeats)]
            u_sts = u_runs[0][0]
            z_sts = z_runs[0][0]
            dis = 0
            unk_u = sum(1 for a in u_sts if a == "unknown")
            for a, b in zip(u_sts, z_sts):
                if a in ("sat", "unsat") and b in ("sat", "unsat") and a != b:
                    dis += 1
            if len(u_sts) != len(z_sts):
                dis += abs(len(u_sts) - len(z_sts))
            total_dis += dis
            uw = statistics.median(r[1].wall_ms for r in u_runs)
            zw = statistics.median(r[1].wall_ms for r in z_runs)
            uc = statistics.median(r[1].user_ms + r[1].sys_ms for r in u_runs)
            zc = statistics.median(r[1].user_ms + r[1].sys_ms for r in z_runs)
            ur = max(r[1].rss_kib for r in u_runs) / 1024.0
            zr = max(r[1].rss_kib for r in z_runs) / 1024.0
            tuw += uw; tzw += zw; tuc += uc; tzc += zc
            c_col = ""
            if cvc5:
                if nm in ("OMT/MaxSMT", "CHC/HORN"):
                    c_col = " | n/a | n/a"
                else:
                    c_runs = [run_stream_measured([cvc5, "--lang=smt2", "--incremental"], payload, args.timeout) for _ in range(args.repeats)]
                    cw = statistics.median(r[1].wall_ms for r in c_runs)
                    c_col = f" | {cw:.2f} | **{cw/max(uw,1e-6):.2f}x**"
            print(f"| {nm} | {len(u_sts)} | {dis} ({unk_u}u) | {uw:.2f} | {zw:.2f} | **{zw/max(uw,1e-6):.2f}x** | **{zc/max(uc,1e-6):.2f}x** | {ur:.1f} / {zr:.1f}{c_col} |")
        print(f"| **TOTAL STEADY `(reset)`** | **{total_cases}+** | **{total_dis}** | **{tuw:.2f}** | **{tzw:.2f}** | **{tzw/max(tuw,1e-6):.2f}x** | **{tzc/max(tuc,1e-6):.2f}x** | —{' | — | —' if cvc5 else ''} |")

        # 3. Incremental push/pop steady-state stream (400 incremental queries across 4 core theories)
        inc_theories = ["QF_BV", "QF_LIA", "QF_UF", "QF_AUFDTLIA", "QF_AUFBV"]
        inc_n = 100
        print(f"\n# 3. STEADY-STATE INCREMENTAL `(push 1)/(pop 1)` BENCHMARK ({len(inc_theories) * inc_n} queries, 100/theory, median of {args.repeats})")
        print(f"| Theory | Queries | Bugs | Unown Wall (ms) | Z3 Wall (ms) | vs Z3 Wall | vs Z3 CPU | Peak RSS U/Z (MiB){hdr_c} |")
        print(f"|---|---:|---:|---:|---:|---:|---:|---:{sep_c}|")
        iuw = izw = iuc = izc = 0.0
        for idx_t, th in enumerate(inc_theories):
            payload = build_incremental_stream(th, inc_n, 5000 + idx_t)
            u_runs = [run_stream_measured([unown, "-smt2", "-in"], payload, args.timeout) for _ in range(args.repeats)]
            z_runs = [run_stream_measured([z3, "-smt2", "-in"], payload, args.timeout) for _ in range(args.repeats)]
            dis = 0
            for a, b in zip(u_runs[0][0], z_runs[0][0]):
                if a in ("sat", "unsat") and b in ("sat", "unsat") and a != b:
                    dis += 1
            if len(u_runs[0][0]) != inc_n:
                dis += abs(len(u_runs[0][0]) - inc_n)
            total_dis += dis
            uw = statistics.median(r[1].wall_ms for r in u_runs)
            zw = statistics.median(r[1].wall_ms for r in z_runs)
            uc = statistics.median(r[1].user_ms + r[1].sys_ms for r in u_runs)
            zc = statistics.median(r[1].user_ms + r[1].sys_ms for r in z_runs)
            ur = max(r[1].rss_kib for r in u_runs) / 1024.0
            zr = max(r[1].rss_kib for r in z_runs) / 1024.0
            iuw += uw; izw += zw; iuc += uc; izc += zc
            c_col = ""
            if cvc5:
                c_runs = [run_stream_measured([cvc5, "--lang=smt2", "--incremental"], payload, args.timeout) for _ in range(args.repeats)]
                cw = statistics.median(r[1].wall_ms for r in c_runs)
                c_col = f" | {cw:.2f} | **{cw/max(uw,1e-6):.2f}x**"
            print(f"| {th} (push/pop) | {inc_n} | {dis} | {uw:.2f} | {zw:.2f} | **{zw/max(uw,1e-6):.2f}x** | **{zc/max(uc,1e-6):.2f}x** | {ur:.1f} / {zr:.1f}{c_col} |")
        print(f"| **TOTAL INCREMENTAL** | **{len(inc_theories) * inc_n}** | **{total_dis}** | **{iuw:.2f}** | **{izw:.2f}** | **{izw/max(iuw,1e-6):.2f}x** | **{izc/max(iuc,1e-6):.2f}x** | —{' | — | —' if cvc5 else ''} |")

    print(f"\n=== TOTAL SOUNDNESS DISAGREEMENTS: {total_dis} ===")
    return 1 if total_dis > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
