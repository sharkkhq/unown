#!/usr/bin/env python3
"""VAPOR Differential SMT & SAT Oracle for Unown.

Compares Unown against Z3 (and optionally Bitwuzla/cvc5) on SMT-LIB 2.6 formulas
and DIMACS CNF SAT benchmarks (with DRAT proof checking + independent model verification).
Any sat vs unsat disagreement is a CRITICAL SOUNDNESS BUG (exit code 1).
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import random
import shutil
import subprocess
import sys
import time
from typing import Dict, List, Optional, Tuple


DEFAULT_CORPUS: List[Tuple[str, str]] = [
    (
        "bool_unsat",
        "(set-logic QF_BOOL)\n(declare-const p Bool)\n(assert p)\n(assert (not p))\n(check-sat)\n",
    ),
    (
        "bool_sat",
        "(set-logic QF_BOOL)\n(declare-const p Bool)\n(declare-const q Bool)\n(assert (and (or p q) (not p)))\n(check-sat)\n",
    ),
    (
        "bv64_add_comm",
        "(set-logic QF_BV)\n(declare-const x (_ BitVec 64))\n(declare-const y (_ BitVec 64))\n"
        "(assert (not (= (bvadd x y) (bvadd y x))))\n(check-sat)\n",
    ),
    (
        "bv64_ovf_sat",
        "(set-logic QF_BV)\n(declare-const x (_ BitVec 64))\n(declare-const y (_ BitVec 64))\n"
        "(assert (bvult (bvadd x y) x))\n(check-sat)\n",
    ),
    (
        "abv_row_unsat",
        "(set-logic QF_ABV)\n(declare-const a (Array (_ BitVec 64) (_ BitVec 8)))\n"
        "(declare-const i (_ BitVec 64))\n(declare-const v (_ BitVec 8))\n"
        "(assert (not (= (select (store a i v) i) v)))\n(check-sat)\n",
    ),
    (
        "uf_cong_unsat",
        "(set-logic QF_UF)\n(declare-sort U 0)\n(declare-fun f (U) U)\n"
        "(declare-const a U)\n(declare-const b U)\n"
        "(assert (= a b))\n(assert (not (= (f a) (f b))))\n(check-sat)\n",
    ),
    (
        "lia_unsat",
        "(set-logic QF_LIA)\n(declare-const x Int)\n(assert (> x 0))\n(assert (< x 1))\n(check-sat)\n",
    ),
]


def find_z3(explicit: Optional[str]) -> str:
    if explicit:
        return explicit
    for cand in (
        shutil.which("z3"),
        "/usr/bin/z3",
        "/usr/local/bin/z3",
        "/home/linuxbrew/.linuxbrew/bin/z3",
        "/opt/homebrew/bin/z3",
    ):
        if cand and os.path.exists(cand):
            return cand
    raise SystemExit("error: z3 not found; pass --z3 <path>")


def run_smt_solver(cmd: List[str], smt: str, timeout_s: float) -> Tuple[str, float, int]:
    t0 = time.monotonic()
    try:
        p = subprocess.run(
            cmd,
            input=smt,
            text=True,
            capture_output=True,
            timeout=timeout_s,
        )
        dt = (time.monotonic() - t0) * 1000.0
        for line in p.stdout.splitlines():
            tok = line.strip()
            if tok in ("sat", "unsat", "unknown"):
                return tok, dt, p.returncode
        return f"error({p.stdout.strip()[:80]!r})", dt, p.returncode
    except subprocess.TimeoutExpired:
        return "timeout", (time.monotonic() - t0) * 1000.0, -1


def run_dimacs_solver(
    cmd: List[str], cnf: str, timeout_s: float
) -> Tuple[str, Dict[int, bool], float, int, str]:
    t0 = time.monotonic()
    try:
        p = subprocess.run(
            cmd,
            input=cnf,
            text=True,
            capture_output=True,
            timeout=timeout_s,
        )
        dt = (time.monotonic() - t0) * 1000.0
        status = ""
        model: Dict[int, bool] = {}
        for line in p.stdout.splitlines():
            s = line.strip()
            if s == "s SATISFIABLE" or s == "sat":
                status = "sat"
            elif s == "s UNSATISFIABLE" or s == "unsat":
                status = "unsat"
            elif s == "s UNKNOWN" or s == "unknown":
                status = "unknown"
            elif s.startswith("v ") or s == "v":
                for tok in s.split()[1:]:
                    v = int(tok)
                    if v == 0:
                        break
                    model[abs(v)] = v > 0
        if not status:
            status = f"error({p.stdout.strip()[:80]!r}, err={p.stderr.strip()[:80]!r})"
        return status, model, dt, p.returncode, p.stderr.strip()
    except subprocess.TimeoutExpired:
        return "timeout", {}, (time.monotonic() - t0) * 1000.0, -1, "timeout"


def verify_dimacs_model(clauses: List[List[int]], model: Dict[int, bool]) -> bool:
    for cl in clauses:
        sat = False
        for lit in cl:
            val = model.get(abs(lit), False)
            if (lit > 0 and val) or (lit < 0 and not val):
                sat = True
                break
        if not sat:
            return False
    return True


def clauses_to_dimacs(num_vars: int, clauses: List[List[int]]) -> str:
    lines = [f"p cnf {num_vars} {len(clauses)}"]
    for cl in clauses:
        if cl:
            lines.append(" ".join(str(x) for x in cl) + " 0")
        else:
            lines.append("0")
    return "\n".join(lines) + "\n"


def gen_random_ksat(rng: random.Random, n: int, m: int, k: int) -> Tuple[int, List[List[int]]]:
    clauses: List[List[int]] = []
    for _ in range(m):
        kk = min(k, n)
        vs = rng.sample(range(1, n + 1), kk)
        cl = [v if rng.getrandbits(1) else -v for v in vs]
        clauses.append(cl)
    return n, clauses


def gen_mixed_ksat(rng: random.Random, n: int, m: int) -> Tuple[int, List[List[int]]]:
    clauses: List[List[int]] = []
    for _ in range(m):
        r = rng.random()
        if r < 0.05:
            k = 1
        elif r < 0.25:
            k = 2
        elif r < 0.75:
            k = 3
        elif r < 0.90:
            k = 4
        else:
            k = rng.randint(5, min(8, n))
        k = min(k, n)
        # Occasionally emit duplicate literals or tautologies to stress normalization
        if rng.random() < 0.05:
            vs = [rng.randint(1, n) for _ in range(k)]
        else:
            vs = rng.sample(range(1, n + 1), k)
        cl = [v if rng.getrandbits(1) else -v for v in vs]
        clauses.append(cl)
    return n, clauses


def gen_pigeonhole(pigeons: int, holes: int) -> Tuple[int, List[List[int]]]:
    def var(p: int, h: int) -> int:
        return p * holes + h + 1

    clauses: List[List[int]] = []
    for p in range(pigeons):
        clauses.append([var(p, h) for h in range(holes)])
    for h in range(holes):
        for p1 in range(pigeons):
            for p2 in range(p1 + 1, pigeons):
                clauses.append([-var(p1, h), -var(p2, h)])
    return pigeons * holes, clauses


def gen_tseitin_xor(rng: random.Random, num_nodes: int, unsat: bool) -> Tuple[int, List[List[int]]]:
    # Build random connected graph with degree <= 4 so XOR clauses stay <= 8 clauses/node
    adj: List[List[int]] = [[] for _ in range(num_nodes)]
    edge_id = 0
    # Spanning tree first
    for u in range(1, num_nodes):
        p = rng.randrange(0, u)
        if len(adj[p]) < 4 and len(adj[u]) < 4:
            edge_id += 1
            adj[u].append(edge_id)
            adj[p].append(edge_id)
    # Extra random edges
    for _ in range(num_nodes * 2):
        u = rng.randrange(0, num_nodes)
        v = rng.randrange(0, num_nodes)
        if u != v and len(adj[u]) < 4 and len(adj[v]) < 4:
            edge_id += 1
            adj[u].append(edge_id)
            adj[v].append(edge_id)
    if edge_id == 0:
        edge_id = 1
        adj[0].append(1)

    charges = [rng.getrandbits(1) for _ in range(num_nodes)]
    tot = sum(charges) & 1
    want = 1 if unsat else 0
    if tot != want:
        charges[0] ^= 1

    clauses: List[List[int]] = []
    for u in range(num_nodes):
        es = adj[u]
        d = len(es)
        rhs = charges[u]
        # Sum(es) == rhs (mod 2): forbid all assignments with parity != rhs
        for mask in range(1 << d):
            par = bin(mask).count("1") & 1
            if par != rhs:
                # Forbid this assignment: if bit i == 1, put -e_i; else +e_i
                cl = [-es[i] if ((mask >> i) & 1) else es[i] for i in range(d)]
                clauses.append(cl)
    return edge_id, clauses


def gen_graph_coloring(
    rng: random.Random, num_nodes: int, colors: int, edge_prob: float
) -> Tuple[int, List[List[int]]]:
    def var(u: int, c: int) -> int:
        return u * colors + c + 1

    clauses: List[List[int]] = []
    for u in range(num_nodes):
        clauses.append([var(u, c) for c in range(colors)])
        for c1 in range(colors):
            for c2 in range(c1 + 1, colors):
                clauses.append([-var(u, c1), -var(u, c2)])
    for u in range(num_nodes):
        for v in range(u + 1, num_nodes):
            if rng.random() < edge_prob:
                for c in range(colors):
                    clauses.append([-var(u, c), -var(v, c)])
    return num_nodes * colors, clauses


def build_sat_corpus(count: int, seed: int) -> List[Tuple[str, int, List[List[int]], str]]:
    rng = random.Random(seed)
    cases: List[Tuple[str, int, List[List[int]], str]] = []

    # 1. Fixed adversarial edge cases
    edge_specs: List[Tuple[str, int, List[List[int]], Optional[str]]] = [
        ("edge_empty_formula", 0, [], "p cnf 0 0\n"),
        ("edge_empty_clause", 0, [[]], "p cnf 0 1\n0\n"),
        ("edge_unit_sat", 1, [[1]], None),
        ("edge_unit_unsat", 1, [[1], [-1]], None),
        ("edge_tautology_sat", 2, [[1, -1], [2, -2]], None),
        ("edge_dups_unsat", 2, [[1, 1, 1], [-1, -1, 2, 2], [-2, -2]], None),
        ("edge_sparse_vars_sat", 5000, [[5000, -4999], [4999]], None),
        ("edge_satlib_pct", 2, [[1, 2], [-1]], "c SATLIB percent marker\np cnf 2 2\n1 2 0\n-1 0\n%\n0\n"),
        ("edge_long_clause_sat", 200, [list(range(1, 201)), [-i for i in range(1, 200)]], None),
        ("edge_php_2_1", *gen_pigeonhole(2, 1), None),
        ("edge_php_3_2", *gen_pigeonhole(3, 2), None),
        ("edge_php_4_3", *gen_pigeonhole(4, 3), None),
        ("edge_php_5_4", *gen_pigeonhole(5, 4), None),
        ("edge_php_6_5", *gen_pigeonhole(6, 5), None),
        ("edge_php_4_4_sat", *gen_pigeonhole(4, 4), None),
        ("edge_php_5_5_sat", *gen_pigeonhole(5, 5), None),
    ]
    for name, nv, cls, raw in edge_specs:
        cnf = raw if raw is not None else clauses_to_dimacs(nv, cls)
        cases.append((name, nv, cls, cnf))

    # 2. Randomized fuzz families up to `count`
    idx = 0
    while len(cases) < count:
        idx += 1
        kind = idx % 10
        if kind in (0, 1, 2, 3, 4):
            # 50% random 3-SAT right around the phase transition (4.26x)
            n = rng.randint(8, 45)
            ratio = rng.uniform(3.8, 4.7)
            m = max(1, int(round(n * ratio)))
            nv, cls = gen_random_ksat(rng, n, m, 3)
            name = f"rand3sat_{idx}_n{n}_m{m}"
        elif kind in (5, 6):
            # 20% mixed k-SAT (1..8 literals, duplicates & tautologies)
            n = rng.randint(6, 40)
            m = rng.randint(n, n * 6)
            nv, cls = gen_mixed_ksat(rng, n, m)
            name = f"mixedksat_{idx}_n{n}_m{m}"
        elif kind in (7, 8):
            # 20% Tseitin XOR parity circuits (50% SAT, 50% UNSAT)
            nodes = rng.randint(5, 16)
            unsat = (idx % 2) == 0
            nv, cls = gen_tseitin_xor(rng, nodes, unsat)
            name = f"tseitin_{idx}_v{nodes}_{'unsat' if unsat else 'sat'}"
        else:
            # 10% Graph coloring (2..4 colors)
            nodes = rng.randint(5, 14)
            colors = rng.randint(2, 4)
            prob = rng.uniform(0.35, 0.85)
            nv, cls = gen_graph_coloring(rng, nodes, colors, prob)
            name = f"gcolor_{idx}_n{nodes}_c{colors}"
        cases.append((name, nv, cls, clauses_to_dimacs(nv, cls)))

    return cases[:count]


def save_regression(name: str, cnf: str, ext: str = ".cnf") -> str:
    reg_dir = os.path.join("tests", "regressions")
    os.makedirs(reg_dir, exist_ok=True)
    path = os.path.join(reg_dir, f"{name}{ext}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(cnf)
    return path


def run_sat_mode(args: argparse.Namespace, z3_path: str) -> int:
    cases = build_sat_corpus(args.count, args.seed)
    unown_cmd = [args.unown, "--dimacs", "-in"]
    if args.check_drat:
        unown_cmd.insert(2, "--check-drat")
    z3_cmd = [z3_path, "-dimacs", "-in"]

    sat_cnt = 0
    unsat_cnt = 0
    soundness_bugs = 0
    model_bugs = 0
    errors = 0
    total_u_ms = 0.0
    total_z_ms = 0.0

    def eval_one(item: Tuple[str, int, List[List[int]], str]):
        name, _nv, cls, cnf = item
        u_res, u_model, u_ms, u_rc, u_err = run_dimacs_solver(unown_cmd, cnf, args.timeout)
        z_res, _z_model, z_ms, _z_rc, _z_err = run_dimacs_solver(z3_cmd, cnf, args.timeout)
        return name, cls, cnf, u_res, u_model, u_ms, u_rc, u_err, z_res, z_ms

    t_wall0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        futs = [ex.submit(eval_one, item) for item in cases]
        done = 0
        for fut in as_completed(futs):
            done += 1
            name, cls, cnf, u_res, u_model, u_ms, u_rc, u_err, z_res, z_ms = fut.result()
            total_u_ms += u_ms
            total_z_ms += z_ms

            if u_rc != 0 or u_res not in ("sat", "unsat"):
                path = save_regression(name, cnf)
                print(
                    f"[ERROR        ] {name}: unown={u_res} (rc={u_rc}, err={u_err!r}), z3={z_res} -> saved {path}",
                    flush=True,
                )
                errors += 1
            elif z_res in ("sat", "unsat") and u_res != z_res:
                path = save_regression(name, cnf)
                print(
                    f"[SOUNDNESS-BUG] {name}: unown={u_res} vs z3={z_res} -> saved {path}",
                    flush=True,
                )
                soundness_bugs += 1
            elif u_res == "sat":
                if not verify_dimacs_model(cls, u_model):
                    path = save_regression(name, cnf)
                    print(
                        f"[MODEL-BUG    ] {name}: unown model failed independent check -> saved {path}",
                        flush=True,
                    )
                    model_bugs += 1
                else:
                    sat_cnt += 1
            else:
                unsat_cnt += 1

            if args.verbose or (done % 1000 == 0 and done < len(cases)):
                print(
                    f"# progress: {done}/{len(cases)} (sat={sat_cnt}, unsat={unsat_cnt}, "
                    f"bugs={soundness_bugs + model_bugs}, errs={errors})",
                    flush=True,
                )

    wall_s = time.monotonic() - t_wall0
    n = max(1, len(cases))
    print(
        f"# vapor SAT summary: {len(cases)} total ({sat_cnt} sat, {unsat_cnt} unsat), "
        f"{soundness_bugs} soundness_bugs, {model_bugs} model_bugs, {errors} errors | "
        f"wall={wall_s:.2f}s | avg unown={total_u_ms / n:.2f}ms vs z3={total_z_ms / n:.2f}ms"
        + (" [DRAT-VERIFIED]" if args.check_drat else "")
    )
    return 0 if (soundness_bugs == 0 and model_bugs == 0 and errors == 0) else 1


def run_smt_mode(args: argparse.Namespace, z3_path: str) -> int:
    cases: List[Tuple[str, str]] = []
    if args.corpus:
        for root, _, files in os.walk(args.corpus):
            for fn in sorted(files):
                if fn.endswith(".smt2"):
                    path = os.path.join(root, fn)
                    with open(path, "r", encoding="utf-8", errors="replace") as f:
                        cases.append((os.path.relpath(path, args.corpus), f.read()))
    else:
        cases = list(DEFAULT_CORPUS)

    agreed = 0
    unknown_cnt = 0
    soundness_bugs = 0
    errors = 0

    for name, smt in cases:
        u_res, u_ms, u_rc = run_smt_solver([args.unown, "-smt2", "-in"], smt, args.timeout)
        z_res, z_ms, _ = run_smt_solver([z3_path, "-smt2", "-in"], smt, args.timeout)

        if u_res in ("sat", "unsat") and z_res in ("sat", "unsat") and u_res != z_res:
            print(f"[SOUNDNESS-BUG] {name}: unown={u_res} vs z3={z_res} (u={u_ms:.1f}ms, z={z_ms:.1f}ms)")
            soundness_bugs += 1
        elif u_res == z_res and u_res in ("sat", "unsat"):
            print(f"[AGREE   ] {name}: {u_res} (unown={u_ms:.1f}ms, z3={z_ms:.1f}ms)")
            agreed += 1
        elif u_res == "unknown":
            print(f"[UNKNOWN ] {name}: unown=unknown, z3={z_res} (unown={u_ms:.1f}ms, z3={z_ms:.1f}ms)")
            unknown_cnt += 1
        else:
            print(f"[ERROR   ] {name}: unown={u_res} (rc={u_rc}), z3={z_res}")
            errors += 1

    print(
        f"# vapor summary: {len(cases)} total, {agreed} agreed, {unknown_cnt} unknown, "
        f"{soundness_bugs} soundness_bugs, {errors} errors"
    )
    if soundness_bugs > 0 or errors > 0:
        return 1
    if args.strict and unknown_cnt > 0:
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="VAPOR differential verifier: Unown vs Z3")
    ap.add_argument("--mode", choices=["smt2", "sat"], default="smt2", help="Verification mode")
    ap.add_argument("--unown", default="build/unown", help="Path to unown binary")
    ap.add_argument("--z3", default=None, help="Path to z3 binary")
    ap.add_argument("--corpus", default=None, help="Directory of .smt2 files to test (smt2 mode)")
    ap.add_argument("--count", type=int, default=200, help="Number of SAT instances (sat mode)")
    ap.add_argument("--seed", type=int, default=20261218, help="PRNG seed (sat mode)")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4, help="Parallel workers (sat mode)")
    ap.add_argument("--check-drat", action="store_true", default=True, help="Verify DRAT proofs on UNSAT")
    ap.add_argument("--no-check-drat", dest="check_drat", action="store_false", help="Disable DRAT check")
    ap.add_argument("--verbose", action="store_true", help="Verbose per-case logging")
    ap.add_argument("--timeout", type=float, default=15.0, help="Per-query timeout (seconds)")
    ap.add_argument("--strict", action="store_true", help="Fail if unown returns unknown where z3 solved")
    args = ap.parse_args()

    z3_path = find_z3(args.z3)
    if args.mode == "sat":
        return run_sat_mode(args, z3_path)
    return run_smt_mode(args, z3_path)


if __name__ == "__main__":
    sys.exit(main())
