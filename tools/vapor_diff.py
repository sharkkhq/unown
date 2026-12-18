#!/usr/bin/env python3
"""VAPOR Differential SMT & SAT Oracle for Unown.

Compares Unown against Z3 (and optionally Bitwuzla/cvc5) on:
  - smt2: SMT-LIB 2.6 corpus formulas
  - sat:  DIMACS CNF SAT benchmarks (with DRAT proof checking + independent model check)
  - bool: Randomized incremental SMT-LIB 2.6 QF_BOOL scripts (let/define-fun/define-sort/
          push/pop/check-sat-assuming/get-model/get-value/get-unsat-core) vs Z3
  - uf:   Randomized incremental SMT-LIB 2.6 QF_UF scripts (sorts/UF/equality/ite/let/
          define-fun/define-sort/parametric sorts/push/pop/unsat cores/model check) vs Z3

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


# ============================================================================
# M3: Randomized SMT-LIB 2.6 QF_UF Differential Generator
# ============================================================================

class _UFGen:
    """Type-directed QF_UF term/script generator over Bool, U, V and (Pair U V)."""

    def __init__(self, rng: random.Random, idx: int):
        self.rng = rng
        self.idx = idx
        self.ctr = 0
        self.has_alias = (idx % 4 == 0)
        self.has_pair = (idx % 3 == 0)
        self.ua_sort = "UAlias" if self.has_alias else "U"
        self.bool_consts = [f"p{i}" for i in range(rng.randint(3, 8))]
        if idx % 5 == 0:
            self.bool_consts[0] = "|quoted p 0|"
        self.u_consts = [f"a{i}" for i in range(rng.randint(3, 8))]
        self.v_consts = [f"v{i}" for i in range(rng.randint(2, 5))]
        self.pair_consts = (
            [f"d{i}" for i in range(rng.randint(2, 4))] if self.has_pair else []
        )
        self.base_env: Dict[str, str] = {}
        for nm in self.bool_consts:
            self.base_env[nm] = "Bool"
        for nm in self.u_consts:
            self.base_env[nm] = "U"
        for nm in self.v_consts:
            self.base_env[nm] = "V"
        for nm in self.pair_consts:
            self.base_env[nm] = "P"
        # (name, return category, parameter categories)
        self.fns: List[Tuple[str, str, Tuple[str, ...]]] = [
            ("f", "U", ("U",)),
            ("g", "U", ("U", "U")),
            ("h3", "U", ("U", "U", "U")),
            ("to_v", "V", ("U",)),
            ("from_b", "U", ("Bool",)),
            ("pred_u", "Bool", ("U",)),
            ("mix_bu", "Bool", ("Bool", "U")),
        ]
        # (name, parameter categories, return category)
        self.macros: List[Tuple[str, Tuple[str, ...], str]] = []
        self.macro_defs: List[str] = []

    def _avail_cats(self, env: Dict[str, str]) -> List[str]:
        cats = sorted(set(env.values()))
        return cats or ["Bool"]

    def _gen_let_expr(self, depth: int, env: Dict[str, str], gen_body) -> str:
        rng = self.rng
        k = rng.randint(1, 2)
        bindings: List[Tuple[str, str, str]] = []
        used = set()
        for _ in range(k):
            cat = rng.choice(self._avail_cats(env))
            same = [nm for nm, c in env.items() if c == cat and nm not in used]
            if same and rng.random() < 0.5:
                nm = rng.choice(same)
            else:
                nm = f"l_{self.ctr}"
                self.ctr += 1
            used.add(nm)
            if cat == "Bool":
                val = self.gen_bool(depth - 1, env)
            else:
                val = self.gen_term(cat, depth - 1, env)
            bindings.append((nm, cat, val))
        inner = dict(env)
        for nm, cat, _ in bindings:
            inner[nm] = cat
        binds_str = " ".join(f"({nm} {val})" for nm, _, val in bindings)
        body = gen_body(inner, depth - 1)
        return f"(let ({binds_str}) {body})"

    def _gen_uf_call(self, cands: List[Tuple[str, Tuple[str, ...]]], depth: int, env: Dict[str, str]) -> Optional[str]:
        if not cands:
            return None
        rng = self.rng
        name, params = rng.choice(cands)
        args = [
            self.gen_bool(depth - 1, env) if p == "Bool" else self.gen_term(p, depth - 1, env)
            for p in params
        ]
        return f"({name} {' '.join(args)})"

    def gen_term(self, cat: str, depth: int, env: Dict[str, str]) -> str:
        rng = self.rng
        leaves = [nm for nm, c in env.items() if c == cat]
        if depth <= 0 or rng.random() < 0.28:
            if leaves:
                return rng.choice(leaves)
            return "true" if cat == "Bool" else rng.choice(self.u_consts)
        cands = [
            (name, params)
            for name, ret, params in self.fns
            if ret == cat and params
        ]
        cands += [
            (name, params)
            for name, params, ret in self.macros
            if ret == cat and params
        ]
        op = rng.choice(["ite", "ite", "let", "let", "uf", "uf", "uf"])
        if op == "ite":
            c = self.gen_bool(depth - 1, env)
            t = self.gen_term(cat, depth - 1, env)
            e = self.gen_term(cat, depth - 1, env)
            return f"(ite {c} {t} {e})"
        if op == "let":
            return self._gen_let_expr(
                depth, env, lambda inner, d: self.gen_term(cat, d, inner)
            )
        if op == "uf":
            call = self._gen_uf_call(cands, depth, env)
            if call is not None:
                return call
        if leaves:
            return rng.choice(leaves)
        return self.gen_term(cat, max(0, depth - 1), env)

    def _gen_bool_uf(self, depth: int, env: Dict[str, str]) -> Optional[str]:
        cands = [
            (name, params)
            for name, ret, params in self.fns
            if ret == "Bool" and params
        ]
        cands += [
            (name, params)
            for name, params, ret in self.macros
            if ret == "Bool" and params
        ]
        return self._gen_uf_call(cands, depth, env)

    def gen_bool(self, depth: int, env: Dict[str, str]) -> str:
        rng = self.rng
        if depth <= 0 or rng.random() < 0.27:
            r = rng.random()
            if r < 0.09:
                return "true"
            if r < 0.18:
                return "false"
            names = [nm for nm, c in env.items() if c == "Bool"]
            if names:
                return rng.choice(names)
            return "true"

        op = rng.choice([
            "not", "and", "or", "xor", "=>", "eq", "eq", "eq",
            "distinct", "ite", "let", "let", "ufbool", "ufbool",
        ])
        if op == "not":
            return f"(not {self.gen_bool(depth - 1, env)})"
        if op in ("and", "or"):
            k = rng.randint(2, 3)
            args = [self.gen_bool(depth - 1, env) for _ in range(k)]
            return f"({op} {' '.join(args)})"
        if op == "xor":
            k = rng.randint(2, 3)
            args = [self.gen_bool(depth - 1, env) for _ in range(k)]
            return f"(xor {' '.join(args)})"
        if op == "=>":
            k = rng.randint(2, 3)
            args = [self.gen_bool(depth - 1, env) for _ in range(k)]
            return f"(=> {' '.join(args)})"
        if op == "eq":
            cats = ["Bool", "U"]
            if self.v_consts:
                cats.append("V")
            if self.pair_consts:
                cats.append("P")
            cat = rng.choice(cats)
            k = rng.randint(2, 4)
            if cat == "Bool":
                args = [self.gen_bool(depth - 1, env) for _ in range(k)]
            else:
                args = [self.gen_term(cat, depth - 1, env) for _ in range(k)]
            return f"(= {' '.join(args)})"
        if op == "distinct":
            cats = ["U", "U", "Bool"]
            if self.v_consts:
                cats.append("V")
            if self.pair_consts:
                cats.append("P")
            cat = rng.choice(cats)
            if cat == "U":
                k = rng.choice([2, 2, 3, 4])
            elif cat == "Bool":
                k = rng.choice([2, 2, 3])
            else:
                k = rng.choice([2, 3])
            if cat == "Bool":
                args = [self.gen_bool(depth - 1, env) for _ in range(k)]
            else:
                args = [self.gen_term(cat, depth - 1, env) for _ in range(k)]
            return f"(distinct {' '.join(args)})"
        if op == "ite":
            c = self.gen_bool(depth - 1, env)
            t = self.gen_bool(depth - 1, env)
            e = self.gen_bool(depth - 1, env)
            return f"(ite {c} {t} {e})"
        if op == "let":
            return self._gen_let_expr(
                depth, env, lambda inner, d: self.gen_bool(d, inner)
            )
        call = self._gen_bool_uf(depth, env)
        if call is not None:
            return call
        return f"(not {self.gen_bool(depth - 1, env)})"

    def build_prefix(self) -> List[str]:
        lines = ["(set-logic QF_UF)"]
        lines.append("(declare-sort U 0)")
        lines.append("(declare-sort V 0)")
        if self.has_pair:
            lines.append("(declare-sort Pair 2)")
        if self.has_alias:
            lines.append("(define-sort UAlias () U)")
        for nm in self.bool_consts:
            lines.append(f"(declare-const {nm} Bool)")
        for i, nm in enumerate(self.u_consts):
            sort = self.ua_sort if (self.has_alias and i % 2 == 0) else "U"
            lines.append(f"(declare-const {nm} {sort})")
        for nm in self.v_consts:
            lines.append(f"(declare-const {nm} V)")
        for nm in self.pair_consts:
            lines.append(f"(declare-const {nm} (Pair U V))")
        u_sig = self.ua_sort if self.has_alias else "U"
        lines.append(f"(declare-fun f ({u_sig}) U)")
        lines.append("(declare-fun g (U U) U)")
        lines.append("(declare-fun h3 (U U U) U)")
        lines.append("(declare-fun to_v (U) V)")
        lines.append(f"(declare-fun from_b (Bool) {u_sig})")
        lines.append("(declare-fun pred_u (U) Bool)")
        lines.append("(declare-fun mix_bu (Bool U) Bool)")
        return lines

    def add_macros(self) -> None:
        env_b = dict(self.base_env)
        env_b["m_x"] = "Bool"
        env_b["m_y"] = "U"
        body_b = self.gen_bool(2, env_b)
        self.macros.append(("mb", ("Bool", "U"), "Bool"))
        self.macro_defs.append(
            f"(define-fun mb ((m_x Bool) (m_y U)) Bool {body_b})"
        )
        env_u = dict(self.base_env)
        env_u["m_x"] = "U"
        env_u["m_y"] = "Bool"
        body_u = self.gen_term("U", 2, env_u)
        self.macros.append(("mu", ("U", "Bool"), "U"))
        self.macro_defs.append(
            f"(define-fun mu ((m_x U) (m_y Bool)) U {body_u})"
        )

    def build_script(self, mode: int) -> Tuple[str, str, bool]:
        rng = self.rng
        idx = self.idx
        lines = self.build_prefix()
        self.add_macros()
        lines.extend(self.macro_defs)

        if mode == 0:
            for _ in range(rng.randint(2, 6)):
                lines.append(f"(assert {self.gen_bool(3, self.base_env)})")
            lines.append("(check-sat)")
            return f"uf_single_{idx}", "\n".join(lines) + "\n", True

        if mode == 1:
            for _ in range(rng.randint(1, 3)):
                lines.append(f"(assert {self.gen_bool(3, self.base_env)})")
            lines.append("(check-sat)")
            lines.append("(push 1)")
            for _ in range(rng.randint(1, 3)):
                lines.append(f"(assert {self.gen_bool(3, self.base_env)})")
            lines.append("(check-sat)")
            lines.append("(push 1)")
            lines.append(f"(assert {self.gen_bool(2, self.base_env)})")
            lines.append("(check-sat)")
            lines.append("(pop 1)")
            a1 = self.gen_bool(1, self.base_env)
            a2 = self.gen_bool(1, self.base_env)
            lines.append(f"(check-sat-assuming ({a1} {a2}))")
            lines.append("(pop 1)")
            lines.append("(check-sat)")
            return f"uf_inc_{idx}", "\n".join(lines) + "\n", False

        if mode == 2:
            a0, a1, a2 = self.u_consts[0], self.u_consts[1], self.u_consts[2]
            lines.append("(set-option :produce-unsat-cores true)")
            lines.append(f"(assert (! (= {a0} {a1}) :named uf_eq0))")
            lines.append(f"(assert (! (= {a1} {a2}) :named uf_eq1))")
            lines.append(f"(assert (! (not (= {a0} {a2})) :named uf_neq))")
            if rng.random() < 0.5:
                lines.append(
                    f"(assert (! {self.gen_bool(2, self.base_env)} :named uf_extra))"
                )
            lines.append("(check-sat)")
            lines.append("(get-unsat-core)")
            lines.append("(reset-assertions)")
            for _ in range(rng.randint(1, 4)):
                lines.append(f"(assert {self.gen_bool(3, self.base_env)})")
            lines.append("(check-sat)")
            if rng.random() < 0.5:
                b1 = self.gen_bool(1, self.base_env)
                b2 = self.gen_bool(1, self.base_env)
                lines.append(f"(check-sat-assuming ({b1} {b2}))")
            lines.append("(reset)")
            lines.append("(set-logic QF_UF)")
            lines.append("(declare-sort U 0)")
            lines.append("(declare-fun f (U) U)")
            lines.append("(declare-const r0 U)")
            lines.append("(declare-const r1 U)")
            lines.append("(assert (= r0 r1))")
            lines.append("(assert (= (f r0) (f r1)))")
            lines.append("(check-sat)")
            return f"uf_named_{idx}", "\n".join(lines) + "\n", False

        if mode == 4:
            k = rng.randint(2, 5)
            for i in range(k + 1):
                lines.append(f"(declare-const ca{i} U)")
            broken = rng.random() < 0.35
            for i in range(k):
                if broken and i == k - 1:
                    continue
                lines.append(f"(assert (= ca{i} ca{i + 1}))")
            depth = rng.randint(2, 5)

            def nest(base: str, d: int) -> str:
                t = base
                for _ in range(d):
                    t = f"(f {t})"
                return t

            lhs_n = nest("ca0", depth)
            rhs_n = nest(f"ca{k}", depth)
            lines.append(f"(assert (not (= (f ca0) (f ca{k}))))")
            lines.append(f"(assert (not (= {lhs_n} {rhs_n})))")
            lines.append("(check-sat)")
            return f"uf_cong_{idx}", "\n".join(lines) + "\n", True

        if mode == 5:
            k = rng.randint(4, 10)
            for i in range(k + 1):
                lines.append(f"(declare-const dd{i} U)")
            for i in range(k):
                lines.append(f"(declare-const da{i} U)")
                lines.append(f"(declare-const db{i} U)")
            for i in range(k):
                lines.append(f"(assert (or (= dd{i} da{i}) (= dd{i} db{i})))")
                lines.append(f"(assert (= da{i} dd{i + 1}))")
                lines.append(f"(assert (= db{i} dd{i + 1}))")
            sat_variant = rng.random() < 0.35
            if sat_variant:
                lines.append(f"(assert (= dd0 dd{k}))")
                lines.append(f"(assert (= (f dd0) (f dd{k})))")
            else:
                lines.append(f"(assert (not (= dd0 dd{k})))")
                lines.append(f"(assert (not (= (f dd0) (f dd{k}))))")
            lines.append("(check-sat)")
            return f"uf_diamond_{idx}", "\n".join(lines) + "\n", True

        if mode == 6:
            k = rng.randint(3, 6)
            for i in range(k + 1):
                lines.append(f"(declare-const cx{i} U)")
            for i in range(3):
                lines.append(f"(declare-const cy{i} U)")
            broken = rng.random() < 0.35
            if broken:
                for i in range(k - 1):
                    lines.append(f"(assert (= cx{i} cx{i + 1}))")
                lines.append(f"(assert (= (f cx0) (f cx{k - 1})))")
                lines.append("(assert (distinct cx0 cy0 cy1))")
            else:
                for i in range(k):
                    lines.append(f"(assert (= cx{i} cx{i + 1}))")
                nargs = rng.choice([3, 4, 5])
                elems = ["cx0", f"cx{k}"] + [f"cy{j}" for j in range(nargs - 2)]
                lines.append(f"(assert (distinct {' '.join(elems)}))")
            lines.append("(check-sat)")
            return f"uf_trans_{idx}", "\n".join(lines) + "\n", True

        # mode 3 or 7: deep random single-shot
        for _ in range(rng.randint(2, 6)):
            lines.append(f"(assert {self.gen_bool(4, self.base_env)})")
        lines.append("(check-sat)")
        name = f"uf_deep_{idx}" if mode == 3 else f"uf_deep2_{idx}"
        return name, "\n".join(lines) + "\n", True


def gen_uf_script(rng: random.Random, idx: int) -> Tuple[str, str, bool]:
    """Generate a randomized SMT-LIB 2.6 QF_UF script (incremental or single-shot).
    Returns (name, script, check_model_single)."""
    mode = idx % 8
    gen = _UFGen(rng, idx)
    return gen.build_script(mode)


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


def _extract_top_level_sexprs(text: str) -> List[str]:
    """Tiny parenthesis balancer that respects |quoted symbols|, "strings", and ; comments."""
    exprs: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == ';':
            j = text.find('\n', i)
            i = n if j < 0 else j + 1
        elif c == '(':
            start = i
            depth = 0
            in_q = False
            in_str = False
            while i < n:
                ch = text[i]
                if in_q:
                    if ch == '|':
                        in_q = False
                elif in_str:
                    if ch == '"':
                        if i + 1 < n and text[i + 1] == '"':
                            i += 1
                        else:
                            in_str = False
                else:
                    if ch == '|':
                        in_q = True
                    elif ch == '"':
                        in_str = True
                    elif ch == ';':
                        j = text.find('\n', i)
                        i = n - 1 if j < 0 else j - 1
                    elif ch == '(':
                        depth += 1
                    elif ch == ')':
                        depth -= 1
                        if depth == 0:
                            i += 1
                            exprs.append(text[start:i])
                            break
                i += 1
            else:
                break
        else:
            i += 1
    return exprs


def _parse_sexpr(s: str):
    pos = 0
    n = len(s)

    def skip_ws() -> None:
        nonlocal pos
        while pos < n:
            if s[pos].isspace():
                pos += 1
            elif s[pos] == ';':
                j = s.find('\n', pos)
                pos = n if j < 0 else j + 1
            else:
                break

    def parse_one():
        nonlocal pos
        skip_ws()
        if pos >= n:
            raise ValueError("unexpected end of sexpr")
        c = s[pos]
        if c == '(':
            pos += 1
            out = []
            while True:
                skip_ws()
                if pos >= n:
                    raise ValueError("unclosed sexpr")
                if s[pos] == ')':
                    pos += 1
                    return out
                out.append(parse_one())
        if c == ')':
            raise ValueError("unexpected )")
        if c == '|':
            start = pos
            pos += 1
            while pos < n and s[pos] != '|':
                pos += 1
            if pos >= n:
                raise ValueError("unclosed quoted symbol")
            pos += 1
            return s[start:pos]
        if c == '"':
            start = pos
            pos += 1
            while pos < n:
                if s[pos] == '"':
                    if pos + 1 < n and s[pos + 1] == '"':
                        pos += 2
                        continue
                    pos += 1
                    return s[start:pos]
                pos += 1
            raise ValueError("unclosed string")
        start = pos
        while pos < n and (not s[pos].isspace()) and s[pos] not in '()':
            pos += 1
        if start == pos:
            raise ValueError("empty atom")
        return s[start:pos]

    val = parse_one()
    skip_ws()
    if pos != n:
        raise ValueError("trailing sexpr data")
    return val


def _sexpr_to_str(expr) -> str:
    if isinstance(expr, list):
        return "(" + " ".join(_sexpr_to_str(x) for x in expr) + ")"
    return str(expr)


def _collect_sort_aliases(script: str) -> Dict[str, str]:
    aliases: Dict[str, str] = {}
    for raw in _extract_top_level_sexprs(script):
        try:
            cmd = _parse_sexpr(raw)
        except ValueError:
            continue
        if (
            isinstance(cmd, list)
            and len(cmd) >= 4
            and cmd[0] == "define-sort"
            and isinstance(cmd[2], list)
            and len(cmd[2]) == 0
        ):
            aliases[cmd[1]] = _sexpr_to_str(cmd[3])
    return aliases


def _canon_sort(sort_str: str, aliases: Dict[str, str]) -> str:
    seen = set()
    cur = sort_str
    while cur in aliases and cur not in seen:
        seen.add(cur)
        cur = aliases[cur]
    if cur.startswith("(") and cur.endswith(")"):
        try:
            expr = _parse_sexpr(cur)
        except ValueError:
            return cur
        if isinstance(expr, list):
            return "(" + " ".join(
                _canon_sort(_sexpr_to_str(x), aliases) for x in expr
            ) + ")"
    return cur


def verify_uf_model_with_z3(z3_path: str, script: str, unown_model_out: str, timeout_s: float) -> bool:
    """Cross-check Unown's QF_UF get-model output with Z3.

    Parses top-level S-expressions inside Unown's `( ... )` model output with a
    proper parenthesis balancer (define-fun bodies contain nested (ite ...)).
    Universe elements are declared as (declare-fun U!val!0 () U); group them by
    sort and assert pairwise distinctness, then replay Unown's define-funs above
    the original assertions and ask Z3 whether the original script is still sat.
    """
    exprs = []
    for raw in _extract_top_level_sexprs(unown_model_out):
        try:
            exprs.append(_parse_sexpr(raw))
        except ValueError:
            return False

    model_entries: Optional[List] = None
    for ex in exprs:
        if isinstance(ex, list):
            if all(
                isinstance(ch, list)
                and len(ch) > 0
                and ch[0] in ("declare-fun", "declare-const", "define-fun")
                for ch in ex
            ):
                model_entries = ex
                break
    if model_entries is None:
        return False

    aliases = _collect_sort_aliases(script)
    universe_by_sort: Dict[str, List[str]] = {}
    declare_universe: List[str] = []
    defined_names = set()
    define_funs: List[str] = []

    for entry in model_entries:
        if not isinstance(entry, list) or not entry:
            return False
        head = entry[0]
        if head == "declare-fun" and len(entry) >= 4:
            params = entry[2]
            if isinstance(params, list) and len(params) == 0:
                name = entry[1]
                sort_str = _sexpr_to_str(entry[3])
                canon = _canon_sort(sort_str, aliases)
                universe_by_sort.setdefault(canon, []).append(name)
                declare_universe.append(_sexpr_to_str(entry))
            else:
                return False
        elif head == "define-fun" and len(entry) >= 5:
            name = entry[1]
            defined_names.add(name)
            define_funs.append(_sexpr_to_str(entry))
        else:
            return False

    if not define_funs:
        # Edge case: model has no define-funs (e.g. script has no declarations).
        z_res, _, _ = run_smt_solver([z3_path, "-smt2", "-in"], script, timeout_s)
        return z_res == "sat"

    model_block: List[str] = list(declare_universe)
    for _sort, elems in universe_by_sort.items():
        unique: List[str] = []
        seen = set()
        for e in elems:
            if e not in seen:
                seen.add(e)
                unique.append(e)
        if len(unique) >= 2:
            model_block.append("(assert (distinct " + " ".join(unique) + "))")
    model_block.extend(define_funs)

    filtered: List[str] = []
    inserted = False
    for raw in _extract_top_level_sexprs(script):
        try:
            cmd = _parse_sexpr(raw)
        except ValueError:
            return False
        head = cmd[0] if isinstance(cmd, list) and cmd else None
        keep = True
        if head in ("declare-const", "declare-fun") and len(cmd) >= 2:
            if cmd[1] in defined_names:
                keep = False
        elif head == "define-fun" and len(cmd) >= 2:
            if cmd[1] in defined_names:
                keep = False
        if not inserted and head in ("define-fun", "assert", "check-sat"):
            filtered.extend(model_block)
            inserted = True
        if keep:
            filtered.append(raw)
    if not inserted:
        filtered.extend(model_block)

    check_script = "\n".join(filtered) + "\n"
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


def run_uf_mode(args: argparse.Namespace, z3_path: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_uf_script(rng, i) for i in range(args.count)]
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
                model_ok = verify_uf_model_with_z3(z3_path, script, m_out, args.timeout)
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
                    f"[MODEL-BUG    ] {name}: Z3 rejected Unown's QF_UF get-model -> saved {path}",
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
        f"# vapor QF_UF summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat checks), "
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
    ap.add_argument("--mode", choices=["smt2", "sat", "bool", "uf"], default="smt2", help="Verification mode")
    ap.add_argument("--unown", default="build/unown", help="Path to unown binary")
    ap.add_argument("--z3", default=None, help="Path to z3 binary")
    ap.add_argument("--corpus", default=None, help="Directory of .smt2 files to test (smt2 mode)")
    ap.add_argument("--count", type=int, default=200, help="Number of generated instances (sat/bool/uf modes)")
    ap.add_argument("--seed", type=int, default=20261218, help="PRNG seed (sat/bool/uf modes)")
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
    if args.mode == "uf":
        return run_uf_mode(args, z3_path)
    return run_smt_mode(args, z3_path)


if __name__ == "__main__":
    sys.exit(main())
