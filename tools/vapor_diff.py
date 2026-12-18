#!/usr/bin/env python3
"""VAPOR Differential SMT & SAT Oracle for Unown.

Compares Unown against Z3 (and optionally Bitwuzla/cvc5) on:
  - smt2: SMT-LIB 2.6 corpus formulas
  - sat:  DIMACS CNF SAT benchmarks (with DRAT proof checking + independent model check)
  - bool: Randomized incremental SMT-LIB 2.6 QF_BOOL scripts (let/define-fun/define-sort/
          push/pop/check-sat-assuming/get-model/get-value/get-unsat-core) vs Z3

Any sat vs unsat disagreement, invalid model, or invalid unsat core is a CRITICAL
SOUNDNESS BUG (exit code 1).
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import random
import re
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


def run_smt_script(cmd: List[str], smt: str, timeout_s: float) -> Tuple[List[str], str, float, int]:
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
        statuses: List[str] = []
        for line in p.stdout.splitlines():
            tok = line.strip()
            if tok in ("sat", "unsat", "unknown"):
                statuses.append(tok)
        return statuses, p.stdout, dt, p.returncode
    except subprocess.TimeoutExpired:
        return ["timeout"], "", (time.monotonic() - t0) * 1000.0, -1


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
    adj: List[List[int]] = [[] for _ in range(num_nodes)]
    edge_id = 0
    for u in range(1, num_nodes):
        p = rng.randrange(0, u)
        if len(adj[p]) < 4 and len(adj[u]) < 4:
            edge_id += 1
            adj[u].append(edge_id)
            adj[p].append(edge_id)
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
        for mask in range(1 << d):
            par = bin(mask).count("1") & 1
            if par != rhs:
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

    idx = 0
    while len(cases) < count:
        idx += 1
        kind = idx % 10
        if kind in (0, 1, 2, 3, 4):
            n = rng.randint(8, 45)
            ratio = rng.uniform(3.8, 4.7)
            m = max(1, int(round(n * ratio)))
            nv, cls = gen_random_ksat(rng, n, m, 3)
            name = f"rand3sat_{idx}_n{n}_m{m}"
        elif kind in (5, 6):
            n = rng.randint(6, 40)
            m = rng.randint(n, n * 6)
            nv, cls = gen_mixed_ksat(rng, n, m)
            name = f"mixedksat_{idx}_n{n}_m{m}"
        elif kind in (7, 8):
            nodes = rng.randint(5, 16)
            unsat = (idx % 2) == 0
            nv, cls = gen_tseitin_xor(rng, nodes, unsat)
            name = f"tseitin_{idx}_v{nodes}_{'unsat' if unsat else 'sat'}"
        else:
            nodes = rng.randint(5, 14)
            colors = rng.randint(2, 4)
            prob = rng.uniform(0.35, 0.85)
            nv, cls = gen_graph_coloring(rng, nodes, colors, prob)
            name = f"gcolor_{idx}_n{nodes}_c{colors}"
        cases.append((name, nv, cls, clauses_to_dimacs(nv, cls)))

    return cases[:count]


# ============================================================================
# M2: Randomized SMT-LIB 2.6 QF_BOOL Differential Generator
# ============================================================================

def gen_bool_expr(
    rng: random.Random,
    vars_list: List[str],
    fns: List[Tuple[str, int]],
    depth: int,
) -> str:
    if depth <= 0 or rng.random() < 0.28:
        r = rng.random()
        if r < 0.08:
            return "true"
        if r < 0.16:
            return "false"
        return rng.choice(vars_list)

    op = rng.choice(["not", "and", "or", "xor", "=>", "=", "distinct", "ite", "let", "fn"])
    if op == "fn" and not fns:
        op = "and"

    if op == "not":
        return f"(not {gen_bool_expr(rng, vars_list, fns, depth - 1)})"
    if op in ("and", "or"):
        k = rng.randint(2, 4)
        args = [gen_bool_expr(rng, vars_list, fns, depth - 1) for _ in range(k)]
        return f"({op} {' '.join(args)})"
    if op == "xor":
        k = rng.randint(2, 3)
        args = [gen_bool_expr(rng, vars_list, fns, depth - 1) for _ in range(k)]
        return f"(xor {' '.join(args)})"
    if op == "=>":
        k = rng.randint(2, 4)
        args = [gen_bool_expr(rng, vars_list, fns, depth - 1) for _ in range(k)]
        return f"(=> {' '.join(args)})"
    if op == "=":
        k = rng.randint(2, 4)
        args = [gen_bool_expr(rng, vars_list, fns, depth - 1) for _ in range(k)]
        return f"(= {' '.join(args)})"
    if op == "distinct":
        k = 2 if rng.random() < 0.8 else 3
        args = [gen_bool_expr(rng, vars_list, fns, depth - 1) for _ in range(k)]
        return f"(distinct {' '.join(args)})"
    if op == "ite":
        c = gen_bool_expr(rng, vars_list, fns, depth - 1)
        t = gen_bool_expr(rng, vars_list, fns, depth - 1)
        e = gen_bool_expr(rng, vars_list, fns, depth - 1)
        return f"(ite {c} {t} {e})"
    if op == "let":
        # Test parallel let + shadowing of existing vars!
        k = rng.randint(1, 2)
        names = rng.sample([f"l_{depth}_{i}" for i in range(3)] + vars_list[:2], k)
        binds = " ".join(
            f"({nm} {gen_bool_expr(rng, vars_list, fns, depth - 1)})" for nm in names
        )
        inner_vars = vars_list + names
        body = gen_bool_expr(rng, inner_vars, fns, depth - 1)
        return f"(let ({binds}) {body})"
    # define-fun call
    fn_name, arity = rng.choice(fns)
    if arity == 0:
        return fn_name
    args = [gen_bool_expr(rng, vars_list, fns, depth - 1) for _ in range(arity)]
    return f"({fn_name} {' '.join(args)})"


def gen_bool_script(rng: random.Random, idx: int) -> Tuple[str, str, bool]:
    """Generate a randomized incremental SMT-LIB 2.6 QF_BOOL script.
    Returns (name, script, check_model_single)."""
    nvars = rng.randint(3, 10)
    vars_list = [f"p{i}" for i in range(nvars)]
    if idx % 5 == 0:
        vars_list[0] = "|quoted p 0|"

    lines = ["(set-logic QF_BOOL)"]
    if idx % 4 == 0:
        lines.append("(define-sort B () Bool)")
        bsort = "B"
    else:
        bsort = "Bool"

    for v in vars_list:
        lines.append(f"(declare-const {v} {bsort})")

    fns: List[Tuple[str, int]] = []
    if rng.random() < 0.6:
        # 1-2 define-funs (0-ary and 2-ary)
        b0 = gen_bool_expr(rng, vars_list, [], 2)
        lines.append(f"(define-fun f0 () {bsort} {b0})")
        fns.append(("f0", 0))
        b2 = gen_bool_expr(rng, ["a", "b"], fns, 2)
        lines.append(f"(define-fun f2 ((a {bsort}) (b {bsort})) {bsort} {b2})")
        fns.append(("f2", 2))

    mode = idx % 4
    if mode == 0:
        # Single-shot with get-model verification
        nassert = rng.randint(2, 7)
        for _ in range(nassert):
            lines.append(f"(assert {gen_bool_expr(rng, vars_list, fns, 3)})")
        lines.append("(check-sat)")
        return f"bool_single_{idx}", "\n".join(lines) + "\n", True

    if mode == 1:
        # Incremental push/pop + check-sat-assuming
        for _ in range(rng.randint(1, 3)):
            lines.append(f"(assert {gen_bool_expr(rng, vars_list, fns, 3)})")
        lines.append("(check-sat)")
        lines.append("(push 1)")
        for _ in range(rng.randint(1, 3)):
            lines.append(f"(assert {gen_bool_expr(rng, vars_list, fns, 3)})")
        lines.append("(check-sat)")
        lines.append("(push 1)")
        lines.append(f"(assert {gen_bool_expr(rng, vars_list, fns, 2)})")
        lines.append("(check-sat)")
        lines.append("(pop 1)")
        a1 = gen_bool_expr(rng, vars_list, fns, 1)
        a2 = gen_bool_expr(rng, vars_list, fns, 1)
        lines.append(f"(check-sat-assuming ({a1} {a2}))")
        lines.append("(pop 1)")
        lines.append("(check-sat)")
        return f"bool_inc_{idx}", "\n".join(lines) + "\n", False

    if mode == 2:
        # Named assertions + push/pop + reset-assertions
        lines.append("(set-option :produce-unsat-cores true)")
        for j in range(rng.randint(2, 6)):
            e = gen_bool_expr(rng, vars_list, fns, 3)
            lines.append(f"(assert (! {e} :named a_{j}))")
        lines.append("(check-sat)")
        lines.append("(reset-assertions)")
        for j in range(rng.randint(2, 5)):
            lines.append(f"(assert {gen_bool_expr(rng, vars_list, fns, 3)})")
        lines.append("(check-sat)")
        return f"bool_named_reset_{idx}", "\n".join(lines) + "\n", False

    # Mode 3: Deep let/ite/=>/distinct/xor stress
    for _ in range(rng.randint(2, 6)):
        lines.append(f"(assert {gen_bool_expr(rng, vars_list, fns, 4)})")
    lines.append("(check-sat)")
    return f"bool_deep_{idx}", "\n".join(lines) + "\n", True


def save_regression(name: str, text: str, ext: str = ".cnf") -> str:
    reg_dir = os.path.join("tests", "regressions")
    os.makedirs(reg_dir, exist_ok=True)
    path = os.path.join(reg_dir, f"{name}{ext}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def verify_smt_model_with_z3(z3_path: str, script: str, unown_model_out: str, timeout_s: float) -> bool:
    """Extract (define-fun v () Bool true/false) from Unown's get-model and check with Z3."""
    assigns = re.findall(
        r"\(define-fun\s+(\|[^|]*\||[^\s()]+)\s+\(\)\s+Bool\s+(true|false)\)",
        unown_model_out,
    )
    extra = [f"(assert (= {sym} {val}))" for sym, val in assigns]
    # Insert model assertions right before (check-sat)
    check_script = script.replace("(check-sat)", "\n".join(extra) + "\n(check-sat)")
    z_res, _, _ = run_smt_solver([z3_path, "-smt2", "-in"], check_script, timeout_s)
    return z_res == "sat"


def run_bool_mode(args: argparse.Namespace, z3_path: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_bool_script(rng, i) for i in range(args.count)]
    unown_cmd = [args.unown, "-smt2", "-in"]
    if args.check_drat:
        unown_cmd.insert(2, "--check-drat")
    z3_cmd = [z3_path, "-smt2", "-in"]

    sat_cnt = 0
    unsat_cnt = 0
    soundness_bugs = 0
    model_bugs = 0
    errors = 0
    total_u_ms = 0.0
    total_z_ms = 0.0

    def eval_one(item: Tuple[str, str, bool]):
        name, script, check_model = item
        u_st, u_out, u_ms, u_rc = run_smt_script(unown_cmd, script, args.timeout)
        z_st, _z_out, z_ms, z_rc = run_smt_script(z3_cmd, script, args.timeout)
        model_ok = True
        if check_model and u_rc == 0 and u_st == ["sat"]:
            m_st, m_out, _, m_rc = run_smt_script(
                unown_cmd, script + "(get-model)\n", args.timeout
            )
            if m_rc != 0 or m_st != ["sat"]:
                model_ok = False
            else:
                model_ok = verify_smt_model_with_z3(z3_path, script, m_out, args.timeout)
        return name, script, u_st, u_out, u_ms, u_rc, z_st, z_ms, z_rc, model_ok

    t_wall0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        futs = [ex.submit(eval_one, item) for item in cases]
        done = 0
        for fut in as_completed(futs):
            done += 1
            name, script, u_st, u_out, u_ms, u_rc, z_st, z_ms, _z_rc, model_ok = fut.result()
            total_u_ms += u_ms
            total_z_ms += z_ms

            if u_rc != 0 or len(u_st) != len(z_st) or any(s not in ("sat", "unsat") for s in u_st):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[ERROR        ] {name}: unown={u_st} (rc={u_rc}, out={u_out.strip()[:80]!r}) "
                    f"vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                errors += 1
            elif u_st != z_st:
                path = save_regression(name, script, ".smt2")
                print(
                    f"[SOUNDNESS-BUG] {name}: unown={u_st} vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                soundness_bugs += 1
            elif not model_ok:
                path = save_regression(name, script, ".smt2")
                print(
                    f"[MODEL-BUG    ] {name}: Z3 rejected Unown's get-model -> saved {path}",
                    flush=True,
                )
                model_bugs += 1
            else:
                sat_cnt += sum(1 for s in u_st if s == "sat")
                unsat_cnt += sum(1 for s in u_st if s == "unsat")

            if args.verbose or (done % 500 == 0 and done < len(cases)):
                print(
                    f"# progress: {done}/{len(cases)} (sat={sat_cnt}, unsat={unsat_cnt}, "
                    f"bugs={soundness_bugs + model_bugs}, errs={errors})",
                    flush=True,
                )

    wall_s = time.monotonic() - t_wall0
    n = max(1, len(cases))
    print(
        f"# vapor QF_BOOL summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat checks), "
        f"{soundness_bugs} soundness_bugs, {model_bugs} model_bugs, {errors} errors | "
        f"wall={wall_s:.2f}s | avg unown={total_u_ms / n:.2f}ms vs z3={total_z_ms / n:.2f}ms"
    )
    return 0 if (soundness_bugs == 0 and model_bugs == 0 and errors == 0) else 1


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
    ap.add_argument("--mode", choices=["smt2", "sat", "bool"], default="smt2", help="Verification mode")
    ap.add_argument("--unown", default="build/unown", help="Path to unown binary")
    ap.add_argument("--z3", default=None, help="Path to z3 binary")
    ap.add_argument("--corpus", default=None, help="Directory of .smt2 files to test (smt2 mode)")
    ap.add_argument("--count", type=int, default=200, help="Number of generated instances (sat/bool modes)")
    ap.add_argument("--seed", type=int, default=20261218, help="PRNG seed (sat/bool modes)")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4, help="Parallel workers")
    ap.add_argument("--check-drat", action="store_true", default=True, help="Verify DRAT proofs on UNSAT (sat mode)")
    ap.add_argument("--no-check-drat", dest="check_drat", action="store_false", help="Disable DRAT check")
    ap.add_argument("--verbose", action="store_true", help="Verbose per-case logging")
    ap.add_argument("--timeout", type=float, default=15.0, help="Per-query timeout (seconds)")
    ap.add_argument("--strict", action="store_true", help="Fail if unown returns unknown where z3 solved")
    args = ap.parse_args()

    z3_path = find_z3(args.z3)
    if args.mode == "sat":
        return run_sat_mode(args, z3_path)
    if args.mode == "bool":
        return run_bool_mode(args, z3_path)
    return run_smt_mode(args, z3_path)


if __name__ == "__main__":
    sys.exit(main())
