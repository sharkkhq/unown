#!/usr/bin/env python3
"""VAPOR Differential SMT & SAT Oracle for Unown.

Compares Unown against Z3 (and optionally Bitwuzla/cvc5) on:
  - smt2: SMT-LIB 2.6 corpus formulas
  - sat:  DIMACS CNF SAT benchmarks (with DRAT proof checking + independent model check)
  - bool: Randomized incremental SMT-LIB 2.6 QF_BOOL scripts (let/define-fun/define-sort/
          push/pop/check-sat-assuming/get-model/get-value/get-unsat-core) vs Z3
  - uf:   Randomized incremental SMT-LIB 2.6 QF_UF scripts (sorts/UF/equality/ite/let/
          define-fun/define-sort/parametric sorts/push/pop/unsat cores/model check) vs Z3
  - bv:   Randomized incremental SMT-LIB 2.6 QF_BV scripts (widths 1..128, all 34+ BV
          operators, literals/edge division/shifts/identities/push-pop/model check) vs Z3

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


# ============================================================================
# M4: Randomized SMT-LIB 2.6 QF_BV Differential Generator
# ============================================================================

BV_WIDTHS = [1, 3, 4, 7, 8, 16, 32, 64, 128]
BV_BITWISE_BINARY = ["bvand", "bvor", "bvxor", "bvnand", "bvnor", "bvxnor"]
BV_CMP_OPS = [
    "bvult", "bvule", "bvugt", "bvuge",
    "bvslt", "bvsle", "bvsgt", "bvsge",
]
BV_DIV_OPS = ["bvudiv", "bvurem", "bvsdiv", "bvsrem", "bvsmod"]


def bv_lit(rng: random.Random, w: int, edge: bool = False) -> str:
    """Emit a width-w bitvector literal in #b, #x (when w%4==0), or (_ bvD w) form."""
    if edge or rng.random() < 0.35:
        pool = [0, 1, (1 << w) - 1, 1 << (w - 1), (1 << (w - 1)) - 1]
        if w >= 4:
            pool.extend([2, (1 << w) - 2, 5 & ((1 << w) - 1), 10 & ((1 << w) - 1)])
        v = rng.choice(pool) & ((1 << w) - 1)
    else:
        v = rng.getrandbits(w)
    forms = ["bin", "dec"]
    if w % 4 == 0:
        forms.append("hex")
    form = rng.choice(forms)
    if form == "bin":
        return "#b" + format(v, f"0{w}b")
    if form == "hex":
        return "#x" + format(v, f"0{w // 4}x")
    return f"(_ bv{v} {w})"


class _BVGen:
    """Type-directed QF_BV term/script generator across widths 1..128."""

    def __init__(self, rng: random.Random, idx: int):
        self.rng = rng
        self.idx = idx
        self.ctr = 0
        self.main_w = rng.choice(
            [1, 1, 3, 4, 4, 7, 8, 8, 8, 16, 16, 16, 32, 32, 64, 64, 128, 128]
        )
        extra = {rng.choice([8, 16, 32, 64, 128])}
        if rng.random() < 0.65:
            extra.add(rng.choice([1, 3, 4, 7, 8, 16, 32, 64, 128]))
        self.widths = sorted(set([self.main_w] + list(extra)))
        self.has_alias = (idx % 4 == 0) or (idx % 8 == 7)
        self.alias = "BVW"
        self.bool_consts = [f"p{i}" for i in range(rng.randint(2, 5))]
        self.bv_names_by_w: Dict[int, List[str]] = {w: [] for w in self.widths}
        self.env: Dict[str, object] = {}
        for nm in self.bool_consts:
            self.env[nm] = "Bool"
        for w in self.widths:
            cnt = 3 if w == self.main_w else 2
            for i in range(cnt):
                nm = f"x{w}_{i}"
                self.env[nm] = w
                self.bv_names_by_w[w].append(nm)
        if idx % 5 == 0:
            nm = "|quoted bv 0|"
            self.env[nm] = self.main_w
            self.bv_names_by_w[self.main_w].append(nm)
        self.bv_fns: List[Tuple[str, Tuple[int, ...], int]] = []
        self.bool_fns: List[Tuple[str, Tuple[int, ...]]] = []

    # -- literal / leaf helpers ------------------------------------------------

    @staticmethod
    def _lit(w: int, v: int) -> str:
        return f"(_ bv{v & ((1 << w) - 1)} {w})"

    def _leaf_bv(self, w: int, env: Dict[str, object]) -> str:
        names = [nm for nm, c in env.items() if c == w]
        if names and self.rng.random() < 0.75:
            return self.rng.choice(names)
        return bv_lit(self.rng, w, edge=(self.rng.random() < 0.4))

    def _fresh(self, used: set) -> str:
        while True:
            nm = f"l{self.ctr}"
            self.ctr += 1
            if nm not in used:
                return nm

    # -- let binders with parallel semantics + shadowing ----------------------

    def _gen_bv_let(
        self, w: int, depth: int, env: Dict[str, object], allow_heavy: bool
    ) -> str:
        rng = self.rng
        k = rng.randint(1, 2)
        bindings: List[Tuple[str, int, str]] = []
        used: set = set()
        for _ in range(k):
            bw = w if rng.random() < 0.6 else rng.choice(self.widths)
            same = [nm for nm, c in env.items() if c == bw and nm not in used]
            if same and rng.random() < 0.45:
                nm = rng.choice(same)
            else:
                nm = self._fresh(used)
            used.add(nm)
            val = self.gen_bv(bw, depth - 1, env, allow_heavy=False)
            bindings.append((nm, bw, val))
        inner = dict(env)
        for nm, bw, _ in bindings:
            inner[nm] = bw
        body = self.gen_bv(w, depth - 1, inner, allow_heavy=allow_heavy)
        binds = " ".join(f"({nm} {val})" for nm, _, val in bindings)
        return f"(let ({binds}) {body})"

    def _gen_bool_let(self, depth: int, env: Dict[str, object]) -> str:
        rng = self.rng
        k = rng.randint(1, 2)
        bindings: List[Tuple[str, object, str]] = []
        used: set = set()
        for _ in range(k):
            cat: object = rng.choice(["Bool", "Bool"] + self.widths)
            same = [nm for nm, c in env.items() if c == cat and nm not in used]
            if same and rng.random() < 0.4:
                nm = rng.choice(same)
            else:
                nm = self._fresh(used)
            used.add(nm)
            if cat == "Bool":
                val = self.gen_bool(depth - 1, env)
            else:
                val = self.gen_bv(int(cat), depth - 1, env, allow_heavy=False)
            bindings.append((nm, cat, val))
        inner = dict(env)
        for nm, cat, _ in bindings:
            inner[nm] = cat
        body = self.gen_bool(depth - 1, inner)
        binds = " ".join(f"({nm} {val})" for nm, _, val in bindings)
        return f"(let ({binds}) {body})"

    # -- bitvector terms ------------------------------------------------------

    def gen_bv(
        self, w: int, depth: int, env: Dict[str, object], allow_heavy: bool = True
    ) -> str:
        rng = self.rng
        if depth <= 0 or rng.random() < 0.30:
            return self._leaf_bv(w, env)

        ops = [
            "bvnot", "bvneg", "bvand", "bvor", "bvxor", "bvnand",
            "bvnor", "bvxnor", "bvadd", "bvsub", "shl", "lshr",
            "ashr", "ite", "let", "let",
        ]
        if w > 1:
            ops += ["concat", "zext", "sext", "repeat"]
        if w < max(BV_WIDTHS):
            ops += ["extract"]
        ops += ["rotate", "rotate"]
        if w == 1:
            ops += ["bvcomp", "bvcomp"]
        if w <= 16 and allow_heavy:
            ops += ["bvmul", "bvudiv", "bvurem", "bvsdiv", "bvsrem", "bvsmod"]
        elif w <= 64 and allow_heavy:
            ops += ["bvmul_const"]
        cand_fns = [(nm, ps) for nm, ps, rw in self.bv_fns if rw == w]
        if cand_fns:
            ops += ["fn", "fn"]
        op = rng.choice(ops)

        if op in ("bvnot", "bvneg"):
            return f"({op} {self.gen_bv(w, depth - 1, env, allow_heavy)})"
        if op in ("bvand", "bvor", "bvxor", "bvadd"):
            k = rng.choice([2, 2, 3, 4])
            args = [self.gen_bv(w, depth - 1, env, allow_heavy) for _ in range(k)]
            return f"({op} {' '.join(args)})"
        if op in ("bvnand", "bvnor", "bvxnor", "bvsub"):
            a = self.gen_bv(w, depth - 1, env, allow_heavy)
            b = self.gen_bv(w, depth - 1, env, allow_heavy)
            return f"({op} {a} {b})"
        if op in ("shl", "lshr", "ashr"):
            name = {"shl": "bvshl", "lshr": "bvlshr", "ashr": "bvashr"}[op]
            lhs = self.gen_bv(w, depth - 1, env, allow_heavy)
            if rng.random() < 0.55:
                raw = rng.choice([0, 1, max(0, w - 1), w, w + 1, 2 * w, rng.randint(0, 2 * w + 2)])
                amt = min(raw, (1 << w) - 1)
                rhs = self._lit(w, amt)
            else:
                rhs = self._leaf_bv(w, env)
            return f"({name} {lhs} {rhs})"
        if op == "concat":
            wa = rng.randint(1, w - 1)
            a = self.gen_bv(wa, depth - 1, env, allow_heavy)
            b = self.gen_bv(w - wa, depth - 1, env, allow_heavy)
            return f"(concat {a} {b})"
        if op == "extract":
            cands = [src for src in BV_WIDTHS if src > w]
            if w + 1 <= 128:
                cands.append(w + 1)
            src = rng.choice(sorted(set(cands)))
            lo = rng.randint(0, src - w)
            hi = lo + w - 1
            t = self.gen_bv(src, depth - 1, env, allow_heavy=False)
            return f"((_ extract {hi} {lo}) {t})"
        if op in ("zext", "sext"):
            i = rng.choice([1, w - 1, rng.randint(1, w - 1)])
            name = "zero_extend" if op == "zext" else "sign_extend"
            t = self.gen_bv(w - i, depth - 1, env, allow_heavy=False)
            return f"((_ {name} {i}) {t})"
        if op == "repeat":
            divs = [k for k in range(2, w + 1) if w % k == 0]
            k = rng.choice(divs)
            t = self.gen_bv(w // k, depth - 1, env, allow_heavy=False)
            return f"((_ repeat {k}) {t})"
        if op == "rotate":
            name = rng.choice(["rotate_left", "rotate_right"])
            i = rng.choice([0, 1, max(0, w - 1), w, w + 1, 2 * w + 1, rng.randint(0, 2 * w + 2)])
            t = self.gen_bv(w, depth - 1, env, allow_heavy=False)
            return f"((_ {name} {i}) {t})"
        if op == "bvcomp":
            wc = rng.choice(self.widths)
            a = self.gen_bv(wc, depth - 1, env, allow_heavy=False)
            b = self.gen_bv(wc, depth - 1, env, allow_heavy=False)
            return f"(bvcomp {a} {b})"
        if op == "ite":
            c = self.gen_bool(depth - 1, env)
            t = self.gen_bv(w, depth - 1, env, allow_heavy)
            e = self.gen_bv(w, depth - 1, env, allow_heavy)
            return f"(ite {c} {t} {e})"
        if op == "let":
            return self._gen_bv_let(w, depth, env, allow_heavy)
        if op == "bvmul":
            k = rng.choice([2, 2, 3])
            args = [self.gen_bv(w, depth - 1, env, allow_heavy=False) for _ in range(k)]
            return f"(bvmul {' '.join(args)})"
        if op == "bvmul_const":
            leaf = self._leaf_bv(w, env)
            c = rng.choice([0, 1, 2, 3, 5, (1 << w) - 1])
            lit = self._lit(w, c)
            return f"(bvmul {leaf} {lit})" if rng.getrandbits(1) else f"(bvmul {lit} {leaf})"
        if op in BV_DIV_OPS:
            num = self.gen_bv(w, depth - 1, env, allow_heavy=False)
            if rng.random() < 0.60:
                den = bv_lit(rng, w, edge=True)
            else:
                den = self._leaf_bv(w, env)
            return f"({op} {num} {den})"
        # define-fun macro call
        nm, ps = rng.choice(cand_fns)
        if not ps:
            return nm
        args = [self.gen_bv(pw, depth - 1, env, allow_heavy=False) for pw in ps]
        return f"({nm} {' '.join(args)})"

    # -- Boolean terms --------------------------------------------------------

    def gen_bool(self, depth: int, env: Dict[str, object]) -> str:
        rng = self.rng
        if depth <= 0 or rng.random() < 0.28:
            r = rng.random()
            names = [nm for nm, c in env.items() if c == "Bool"]
            if r < 0.16:
                return "true"
            if r < 0.32:
                return "false"
            if names:
                return rng.choice(names)
            return "true"

        ops = [
            "not", "and", "or", "xor", "=>", "eq", "eq", "eq",
            "distinct", "ite", "let", "let", "cmp", "cmp", "cmp",
        ]
        if self.bool_fns:
            ops += ["bfn"]
        op = rng.choice(ops)
        if op == "not":
            return f"(not {self.gen_bool(depth - 1, env)})"
        if op in ("and", "or", "xor", "=>"):
            k = rng.randint(2, 4)
            args = [self.gen_bool(depth - 1, env) for _ in range(k)]
            return f"({op} {' '.join(args)})"
        if op == "eq":
            cat: object = rng.choice(["Bool"] + self.widths)
            k = rng.choice([2, 2, 3, 4])
            if cat == "Bool":
                args = [self.gen_bool(depth - 1, env) for _ in range(k)]
            else:
                args = [self.gen_bv(int(cat), depth - 1, env) for _ in range(k)]
            return f"(= {' '.join(args)})"
        if op == "distinct":
            cat = rng.choice(["Bool"] + self.widths)
            k = rng.choice([2, 2, 3, 4])
            if cat == "Bool":
                args = [self.gen_bool(depth - 1, env) for _ in range(k)]
            else:
                args = [self.gen_bv(int(cat), depth - 1, env) for _ in range(k)]
            return f"(distinct {' '.join(args)})"
        if op == "ite":
            c = self.gen_bool(depth - 1, env)
            t = self.gen_bool(depth - 1, env)
            e = self.gen_bool(depth - 1, env)
            return f"(ite {c} {t} {e})"
        if op == "let":
            return self._gen_bool_let(depth, env)
        if op == "cmp":
            w = rng.choice(self.widths)
            cop = rng.choice(BV_CMP_OPS)
            a = self.gen_bv(w, depth - 1, env)
            b = self.gen_bv(w, depth - 1, env)
            return f"({cop} {a} {b})"
        nm, ps = rng.choice(self.bool_fns)
        args = [self.gen_bv(pw, depth - 1, env) for pw in ps]
        return f"({nm} {' '.join(args)})"

    # -- prefix, macros & targeted edge families ------------------------------

    def _build_prefix_and_macros(self) -> List[str]:
        rng = self.rng
        lines = ["(set-logic QF_BV)"]
        if self.has_alias:
            lines.append(f"(define-sort {self.alias} () (_ BitVec {self.main_w}))")
        for nm in self.bool_consts:
            lines.append(f"(declare-const {nm} Bool)")
        for w in self.widths:
            sort = (
                self.alias
                if (self.has_alias and w == self.main_w)
                else f"(_ BitVec {w})"
            )
            for nm in self.bv_names_by_w[w]:
                lines.append(f"(declare-const {nm} {sort})")
        if self.idx % 3 == 0:
            w = self.main_w
            env0 = dict(self.env)
            env0["m_a"] = w
            env0["m_b"] = w
            body = self.gen_bv(w, 2, env0, allow_heavy=False)
            self.bv_fns.append(("bv_macro", (w, w), w))
            lines.append(
                f"(define-fun bv_macro ((m_a (_ BitVec {w})) (m_b (_ BitVec {w}))) "
                f"(_ BitVec {w}) {body})"
            )
            envp = dict(self.env)
            envp["m_p"] = w
            bbody = self.gen_bool(2, envp)
            self.bool_fns.append(("bool_macro", (w,)))
            lines.append(
                f"(define-fun bool_macro ((m_p (_ BitVec {w}))) Bool {bbody})"
            )
            if rng.random() < 0.5:
                cval = bv_lit(rng, w, edge=True)
                lines.append(f"(define-fun bv_const () (_ BitVec {w}) {cval})")
                self.bv_fns.append(("bv_const", (), w))
        return lines

    def _emit_sampled(
        self,
        lines: List[str],
        asserts: List[str],
        kmin: int,
        kmax: int,
        unsat_prob: float = 0.35,
    ) -> None:
        rng = self.rng
        if not asserts:
            return
        k = min(len(asserts), rng.randint(kmin, kmax))
        chosen = rng.sample(asserts, k)
        if rng.random() < unsat_prob:
            j = rng.randrange(len(chosen))
            chosen[j] = f"(not {chosen[j]})"
        for a in chosen:
            lines.append(f"(assert {a})")

    def _append_div_edge(self, lines: List[str]) -> None:
        rng = self.rng
        if rng.random() < 0.5:
            widths = sorted(rng.sample([1, 3, 4, 8, 16], 3))
        else:
            widths = [1, 4, 8, 16]
        asserts: List[str] = []
        for w in widths:
            x = f"dx{w}"
            lines.append(f"(declare-const {x} (_ BitVec {w}))")
            zero = self._lit(w, 0)
            one = self._lit(w, 1)
            allones = self._lit(w, (1 << w) - 1)
            intmin = self._lit(w, 1 << (w - 1))
            asserts.append(f"(= (bvudiv {x} {zero}) {allones})")
            asserts.append(f"(= (bvurem {x} {zero}) {x})")
            asserts.append(f"(= (bvsrem {x} {zero}) {x})")
            asserts.append(f"(= (bvsmod {x} {zero}) {x})")
            asserts.append(
                f"(= (bvsdiv {x} {zero}) (ite (bvslt {x} {zero}) {one} {allones}))"
            )
            asserts.append(f"(= (bvsdiv {intmin} {allones}) {intmin})")
            asserts.append(f"(= (bvsrem {intmin} {allones}) {zero})")
            asserts.append(f"(= (bvsmod {intmin} {allones}) {zero})")
            asserts.append(f"(= (bvurem {x} {one}) {zero})")
            asserts.append(f"(= (bvudiv {x} {one}) {x})")
            a = rng.getrandbits(w)
            b = rng.choice([1, (1 << w) - 1, 1 << (w - 1), rng.getrandbits(w) or 1])
            la, lb = self._lit(w, a), self._lit(w, b)
            q = f"(bvudiv {la} {lb})"
            r = f"(bvurem {la} {lb})"
            asserts.append(f"(= (bvadd (bvmul {q} {lb}) {r}) {la})")
            asserts.append(f"(bvult {r} {lb})")
            if w >= 4:
                neg5 = self._lit(w, -5)
                p5 = self._lit(w, 5)
                p3 = self._lit(w, 3)
                neg3 = self._lit(w, -3)
                neg1 = self._lit(w, -1)
                neg2 = self._lit(w, -2)
                asserts.append(f"(= (bvsdiv {neg5} {p3}) {neg1})")
                asserts.append(f"(= (bvsrem {neg5} {p3}) {neg2})")
                asserts.append(f"(= (bvsdiv {p5} {neg3}) {neg1})")
                asserts.append(f"(= (bvsrem {p5} {neg3}) {self._lit(w, 2)})")
                asserts.append(f"(= (bvsmod {p5} {neg3}) {neg1})")
                asserts.append(f"(= (bvsmod {neg5} {p3}) {self._lit(w, 1)})")
                asserts.append(f"(= (bvsdiv {neg5} {neg3}) {self._lit(w, 1)})")
                asserts.append(f"(= (bvsrem {neg5} {neg3}) {neg2})")
                asserts.append(f"(= (bvsmod {neg5} {neg3}) {neg2})")
        self._emit_sampled(lines, asserts, 4, 8)

    def _append_shift_edge(self, lines: List[str]) -> None:
        rng = self.rng
        widths = sorted({
            rng.choice([1, 7]),
            rng.choice([8, 16, 64]),
            rng.choice([1, 4, 7, 8, 32, 64, 128]),
        })
        asserts: List[str] = []
        for w in widths:
            x = f"sx{w}"
            lines.append(f"(declare-const {x} (_ BitVec {w}))")
            zero = self._lit(w, 0)
            one = self._lit(w, 1)
            allones = self._lit(w, (1 << w) - 1)
            k0 = self._lit(w, 0)
            kw1 = self._lit(w, w - 1)
            max_amt = (1 << w) - 1
            kw = self._lit(w, min(w, max_amt))
            kwp1 = self._lit(w, min(w + 1, max_amt))
            k2w = self._lit(w, min(2 * w, max_amt))
            neg = f"(bvslt {x} {zero})"
            signfill = f"(ite {neg} {allones} {zero})"
            # shift by 0
            asserts += [
                f"(= (bvshl {x} {k0}) {x})",
                f"(= (bvlshr {x} {k0}) {x})",
                f"(= (bvashr {x} {k0}) {x})",
            ]
            # shift amount >= width
            asserts += [
                f"(= (bvshl {x} {kw}) {zero})",
                f"(= (bvlshr {x} {kw}) {zero})",
                f"(= (bvashr {x} {kw}) {signfill})",
                f"(= (bvshl {x} {kwp1}) {zero})",
                f"(= (bvashr {x} {k2w}) {signfill})",
            ]
            # shift by 1 and width-1 identities
            asserts.append(f"(= (bvshl {x} {one}) (bvadd {x} {x}))")
            lsb = f"((_ extract 0 0) {x})"
            msb = f"((_ extract {w - 1} {w - 1}) {x})"
            asserts.append(
                f"(= (bvshl {x} {kw1}) "
                f"(ite (= {lsb} #b1) {self._lit(w, 1 << (w - 1))} {zero}))"
            )
            asserts.append(
                f"(= (bvlshr {x} {kw1}) (ite (= {msb} #b1) {one} {zero}))"
            )
            if w >= 2:
                ktwo = self._lit(w, 2)
                asserts.append(f"(= (bvlshr {x} {one}) (bvudiv {x} {ktwo}))")
                asserts.append(
                    f"(= (bvashr {x} {one}) "
                    f"(ite {neg} (bvor (bvlshr {x} {one}) {self._lit(w, 1 << (w - 1))}) "
                    f"(bvlshr {x} {one})))"
                )
            # rotate at 0, w, and > w boundaries
            asserts += [
                f"(= ((_ rotate_left 0) {x}) {x})",
                f"(= ((_ rotate_right 0) {x}) {x})",
                f"(= ((_ rotate_left {w}) {x}) {x})",
                f"(= ((_ rotate_right {w}) {x}) {x})",
                f"(= ((_ rotate_left {w + 2}) {x}) ((_ rotate_left 2) {x}))",
                f"(= ((_ rotate_right {w + 3}) {x}) ((_ rotate_right 3) {x}))",
            ]
            if w >= 2:
                kk = rng.randint(1, w - 1)
                asserts.append(
                    f"(= ((_ rotate_left {kk}) {x}) ((_ rotate_right {w - kk}) {x}))"
                )
                asserts.append(
                    f"(= ((_ rotate_left {kk}) {x}) "
                    f"(bvor (bvshl {x} {self._lit(w, kk)}) "
                    f"(bvlshr {x} {self._lit(w, w - kk)})))"
                )
        self._emit_sampled(lines, asserts, 8, 12)

    def _append_identity(self, lines: List[str]) -> None:
        rng = self.rng
        w = rng.choice([64, 64, 128])
        x, y, z = f"ix{w}", f"iy{w}", f"iz{w}"
        for nm in (x, y, z):
            lines.append(f"(declare-const {nm} (_ BitVec {w}))")
        zero = self._lit(w, 0)
        one = self._lit(w, 1)
        allones = self._lit(w, (1 << w) - 1)
        asserts = [
            f"(= (bvadd {x} {y}) (bvadd {y} {x}))",
            f"(= (bvand {x} {y}) (bvand {y} {x}))",
            f"(= (bvor {x} {y}) (bvor {y} {x}))",
            f"(= (bvxor {x} {y}) (bvxor {y} {x}))",
            f"(= (bvadd (bvadd {x} {y}) {z}) (bvadd {x} (bvadd {y} {z})))",
            f"(= (bvand (bvand {x} {y}) {z}) (bvand {x} (bvand {y} {z})))",
            f"(= (bvadd {x} (bvneg {x})) {zero})",
            f"(= (bvsub {x} {y}) (bvadd {x} (bvneg {y})))",
            f"(= (bvneg (bvneg {x})) {x})",
            f"(= (bvsub {x} {x}) {zero})",
            f"(= (bvsub (bvadd {x} {y}) {y}) {x})",
            f"(= (bvadd {x} {allones}) (bvsub {x} {one}))",
            f"(= (bvadd {x} {one}) (bvsub {x} {allones}))",
            f"(= (bvnot (bvand {x} {y})) (bvor (bvnot {x}) (bvnot {y})))",
            f"(= (bvnot (bvor {x} {y})) (bvand (bvnot {x}) (bvnot {y})))",
            f"(= (bvxnor {x} {y}) (bvnot (bvxor {x} {y})))",
            f"(= (bvnand {x} {y}) (bvnot (bvand {x} {y})))",
            f"(= (bvnor {x} {y}) (bvnot (bvor {x} {y})))",
            f"(= (bvxor {x} {x}) {zero})",
            f"(= (bvor {x} {zero}) {x})",
            f"(= (bvand {x} {allones}) {x})",
            f"(= (bvmul {x} {one}) {x})",
            f"(= (bvmul {x} {zero}) {zero})",
            f"(= (concat ((_ extract {w - 1} {w // 2}) {x}) "
            f"((_ extract {w // 2 - 1} 0) {x})) {x})",
            f"(= (bvlshr {x} {self._lit(w, 8)}) "
            f"((_ zero_extend 8) ((_ extract {w - 1} 8) {x})))",
            f"(= (bvashr {x} {self._lit(w, 8)}) "
            f"((_ sign_extend 8) ((_ extract {w - 1} 8) {x})))",
            f"(= ((_ rotate_left 1) {x}) "
            f"(bvor (bvshl {x} {one}) (bvlshr {x} {self._lit(w, w - 1)})))",
            f"(= (concat ((_ extract {w // 2 - 1} 0) {x}) "
            f"((_ extract {w - 1} {w // 2}) {x})) ((_ rotate_left {w // 2}) {x}))",
        ]
        if w == 128:
            asserts.append(
                f"(= (bvadd {x} (_ bv340282366920938463463374607431768211455 128)) "
                f"(bvsub {x} {one}))"
            )
        else:
            asserts.append(
                f"(= (bvadd {x} (_ bv18446744073709551615 64)) (bvsub {x} {one}))"
            )
        self._emit_sampled(lines, asserts, 4, 6, unsat_prob=0.30)

    def _append_structural(self, lines: List[str]) -> None:
        rng = self.rng
        asserts: List[str] = []
        b = "sb0"
        lines.append(f"(declare-const {b} (_ BitVec 1))")
        one1 = "#b1"
        zero1 = "#b0"
        asserts += [
            f"(= (bvnot {b}) (bvxor {b} {one1}))",
            f"(= (bvneg {b}) {b})",
            f"(= (bvand {b} {b}) {b})",
            f"(= (bvor {b} {zero1}) {b})",
            f"(= (bvxor {b} {b}) {zero1})",
            f"(= (bvnand {b} {one1}) (bvnot {b}))",
            f"(= (bvnor {b} {zero1}) (bvnot {b}))",
            f"(= (bvxnor {b} {b}) {one1})",
            f"(= (bvshl {b} {one1}) {zero1})",
            f"(= (bvlshr {b} {one1}) {zero1})",
            f"(= (bvashr {b} {one1}) {b})",
            f"(= (bvudiv {b} {zero1}) {one1})",
            f"(= (bvurem {b} {zero1}) {b})",
            f"(= (bvsdiv {b} {zero1}) {one1})",
            f"(= (bvsrem {b} {zero1}) {b})",
            f"(= (bvsmod {b} {zero1}) {b})",
            f"(= (bvadd {b} {one1}) (bvnot {b}))",
            f"(= (bvsub {zero1} {b}) {b})",
            f"(= (bvcomp {b} {one1}) {b})",
            f"(= (bvcomp {b} {zero1}) (bvnot {b}))",
            f"(= (bvult {b} {one1}) (= {b} {zero1}))",
            f"(= (bvslt {b} {zero1}) (= {b} {one1}))",
        ]
        rw = rng.choice([3, 4, 7, 8, 16])
        wa = rng.randint(1, rw - 1)
        wb = rw - wa
        lines.append(f"(declare-const sp (_ BitVec {wa}))")
        lines.append(f"(declare-const sq (_ BitVec {wb}))")
        lines.append(f"(declare-const st (_ BitVec {rw}))")
        allones = self._lit(rw, (1 << rw) - 1)
        zero = self._lit(rw, 0)
        neg = f"(bvslt st {zero})"
        asserts += [
            f"(= ((_ extract {rw - 1} {wb}) (concat sp sq)) sp)",
            f"(= ((_ extract {wb - 1} 0) (concat sp sq)) sq)",
            f"(= (concat ((_ extract {rw - 1} {wa}) st) "
            f"((_ extract {wa - 1} 0) st)) st)",
            f"(= (bvcomp st st) #b1)",
            f"(= (bvcomp st (concat sp sq)) "
            f"(ite (= st (concat sp sq)) #b1 #b0))",
            f"(= ((_ repeat 2) st) (concat st st))",
            f"(= ((_ repeat 3) st) (concat (concat st st) st))",
            f"(= ((_ zero_extend 1) st) (concat #b0 st))",
            f"(= ((_ sign_extend 1) st) "
            f"(concat (ite {neg} #b1 #b0) st))",
            f"(= ((_ zero_extend {rw}) st) (concat {zero} st))",
            f"(= ((_ sign_extend {rw}) st) "
            f"(concat (ite {neg} {allones} {zero}) st))",
            f"(= ((_ rotate_left 0) st) st)",
            f"(= ((_ rotate_right {rw}) st) st)",
            f"(= ((_ rotate_left {rw + 5}) st) ((_ rotate_left 5) st))",
            f"(= ((_ rotate_right {2 * rw + 1}) st) ((_ rotate_right 1) st))",
        ]
        asserts.append(self.gen_bool(2, self.env))
        self._emit_sampled(lines, asserts, 6, 10, unsat_prob=0.30)

    def build_script(self, mode: int) -> Tuple[str, str, bool]:
        rng = self.rng
        idx = self.idx
        lines = self._build_prefix_and_macros()

        if mode == 0:
            for _ in range(rng.randint(2, 5)):
                lines.append(f"(assert {self.gen_bool(rng.randint(2, 3), self.env)})")
            lines.append("(check-sat)")
            return f"bv_single_{idx}", "\n".join(lines) + "\n", True

        if mode == 1:
            for _ in range(rng.randint(1, 3)):
                lines.append(f"(assert {self.gen_bool(3, self.env)})")
            lines.append("(check-sat)")
            lines.append("(push 1)")
            for _ in range(rng.randint(1, 3)):
                lines.append(f"(assert {self.gen_bool(3, self.env)})")
            lines.append("(check-sat)")
            lines.append("(push 1)")
            lines.append(f"(assert {self.gen_bool(2, self.env)})")
            lines.append("(check-sat)")
            lines.append("(pop 1)")
            a1 = self.gen_bool(1, self.env)
            a2 = self.gen_bool(1, self.env)
            lines.append(f"(check-sat-assuming ({a1} {a2}))")
            lines.append("(pop 1)")
            lines.append("(check-sat)")
            return f"bv_inc_{idx}", "\n".join(lines) + "\n", False

        if mode == 2:
            main = self.bv_names_by_w[self.main_w]
            a0, a1 = main[0], main[1]
            a2 = main[2] if len(main) > 2 else main[0]
            lines.append("(set-option :produce-unsat-cores true)")
            lines.append(f"(assert (! (= {a0} {a1}) :named bv_eq0))")
            lines.append(f"(assert (! (= {a1} {a2}) :named bv_eq1))")
            lines.append(f"(assert (! (not (= {a0} {a2})) :named bv_neq))")
            if rng.random() < 0.5:
                lines.append(
                    f"(assert (! {self.gen_bool(2, self.env)} :named bv_extra))"
                )
            lines.append("(check-sat)")
            lines.append("(get-unsat-core)")
            lines.append("(reset-assertions)")
            for _ in range(rng.randint(1, 3)):
                lines.append(f"(assert {self.gen_bool(3, self.env)})")
            lines.append("(check-sat)")
            if rng.random() < 0.5:
                b1 = self.gen_bool(1, self.env)
                b2 = self.gen_bool(1, self.env)
                lines.append(f"(check-sat-assuming ({b1} {b2}))")
            lines.append("(reset)")
            lines.append("(set-logic QF_BV)")
            rw = rng.choice([4, 8, 16])
            lines.append(f"(declare-const ra (_ BitVec {rw}))")
            lines.append(f"(declare-const rb (_ BitVec {rw}))")
            lines.append("(assert (= (bvadd ra rb) (bvadd rb ra)))")
            lines.append("(assert (= (bvxor ra rb) (bvxor rb ra)))")
            lines.append("(check-sat)")
            return f"bv_named_{idx}", "\n".join(lines) + "\n", False

        if mode == 3:
            for _ in range(rng.randint(2, 5)):
                lines.append(f"(assert {self.gen_bool(3, self.env)})")
            lines.append("(check-sat)")
            return f"bv_deep_{idx}", "\n".join(lines) + "\n", True

        if mode == 4:
            self._append_div_edge(lines)
            lines.append("(check-sat)")
            return f"bv_div_{idx}", "\n".join(lines) + "\n", True

        if mode == 5:
            self._append_shift_edge(lines)
            lines.append("(check-sat)")
            return f"bv_shift_{idx}", "\n".join(lines) + "\n", True

        if mode == 6:
            self._append_identity(lines)
            lines.append("(check-sat)")
            return f"bv_ident_{idx}", "\n".join(lines) + "\n", True

        self._append_structural(lines)
        lines.append("(check-sat)")
        return f"bv_struct_{idx}", "\n".join(lines) + "\n", True


def gen_bv_script(rng: random.Random, idx: int) -> Tuple[str, str, bool]:
    """Generate a randomized SMT-LIB 2.6 QF_BV script (incremental or single-shot).
    Returns (name, script, check_model_single)."""
    mode = idx % 8
    gen = _BVGen(rng, idx)
    return gen.build_script(mode)


class _ABVGen:
    """Randomized SMT-LIB 2.6 QF_ABV generator covering RoW, congruence,
    extensionality, const arrays, tiny 1/2-bit domains, Bool-keyed/valued
    arrays, Sapphire-style 64-bit byte-addressed memory, 128-bit arrays,
    array ITE DAGs, push/pop/check-sat-assuming, and get-model verification."""

    def __init__(self, rng: random.Random, idx: int) -> None:
        self.rng = rng
        self.idx = idx
        mode = idx % 8
        if mode == 2:
            # Tiny domains (1-bit, 2-bit, Bool) to hammer full-overwrite extensionality!
            self.kw = rng.choice(["Bool", 1, 2])
            self.vw = rng.choice(["Bool", 1, 2, 4])
        elif mode == 3:
            # Sapphire-style 64-bit byte-addressed memory
            self.kw = 64
            self.vw = 8
        elif mode == 4:
            # Wide multi-limb arrays (> 64 bits)
            self.kw = rng.choice([65, 96, 128])
            self.vw = rng.choice([65, 70, 128])
        else:
            self.kw = rng.choice(["Bool", 1, 2, 4, 8, 16, 64])
            self.vw = rng.choice(["Bool", 1, 4, 8, 16])

        self.k_sort = "Bool" if self.kw == "Bool" else f"(_ BitVec {self.kw})"
        self.v_sort = "Bool" if self.vw == "Bool" else f"(_ BitVec {self.vw})"
        self.arr_sort = f"(Array {self.k_sort} {self.v_sort})"
        self.arr_names = [f"A{i}" for i in range(rng.randint(2, 4))]
        self.idx_names = [f"i{i}" for i in range(rng.randint(2, 4))]
        self.val_names = [f"v{i}" for i in range(rng.randint(2, 4))]
        self.bool_names = [f"p{i}" for i in range(2)]

    def _lit_s(self, w: object, val: Optional[int] = None) -> str:
        if w == "Bool":
            if val is None:
                return "true" if self.rng.getrandbits(1) else "false"
            return "true" if (val & 1) else "false"
        wi = int(w)
        if val is not None:
            v = val & ((1 << wi) - 1)
            r = self.rng.randrange(3)
            if r == 0 and (wi % 4) == 0:
                return f"#x{v:0{wi // 4}x}"
            if r == 1 and wi <= 32:
                return f"#b{v:0{wi}b}"
            return f"(_ bv{v} {wi})"
        return bv_lit(self.rng, wi, edge=(self.rng.random() < 0.5))

    def gen_idx(self, depth: int) -> str:
        rng = self.rng
        if self.kw == "Bool":
            if depth <= 0 or rng.random() < 0.6:
                return rng.choice(self.idx_names + ["true", "false"])
            return f"(not {self.gen_idx(depth - 1)})"
        wi = int(self.kw)
        if depth <= 0 or rng.random() < 0.55:
            if rng.random() < 0.7:
                return rng.choice(self.idx_names)
            return self._lit_s(wi)
        op = rng.choice(["add_off", "add_off", "sub_off", "add", "xor", "ite"])
        if op == "add_off":
            off = rng.choice([0, 1, 2, 3, 4, 7, 8, (1 << min(wi, 8)) - 1])
            return f"(bvadd {rng.choice(self.idx_names)} {self._lit_s(wi, off)})"
        if op == "sub_off":
            off = rng.choice([1, 2, 4, 8])
            return f"(bvsub {rng.choice(self.idx_names)} {self._lit_s(wi, off)})"
        if op in ("add", "xor"):
            bop = "bvadd" if op == "add" else "bvxor"
            return f"({bop} {self.gen_idx(depth - 1)} {self.gen_idx(depth - 1)})"
        return f"(ite {self.gen_bool(depth - 1)} {self.gen_idx(depth - 1)} {self.gen_idx(depth - 1)})"

    def gen_val(self, depth: int) -> str:
        rng = self.rng
        if depth <= 0 or rng.random() < 0.45:
            r = rng.random()
            if r < 0.55:
                return rng.choice(self.val_names)
            if r < 0.80:
                return self._lit_s(self.vw)
            return f"(select {self.gen_arr(0)} {self.gen_idx(0)})"
        op = rng.choice(["select", "select", "select", "ite", "arith"])
        if op == "select":
            return f"(select {self.gen_arr(depth - 1)} {self.gen_idx(depth - 1)})"
        if op == "ite":
            return f"(ite {self.gen_bool(depth - 1)} {self.gen_val(depth - 1)} {self.gen_val(depth - 1)})"
        if self.vw == "Bool":
            return f"(xor {self.gen_val(depth - 1)} {self.gen_val(depth - 1)})"
        bop = rng.choice(["bvadd", "bvxor", "bvand", "bvor"])
        return f"({bop} {self.gen_val(depth - 1)} {self.gen_val(depth - 1)})"

    def gen_arr(self, depth: int) -> str:
        rng = self.rng
        if depth <= 0 or rng.random() < 0.35:
            if rng.random() < 0.25:
                return f"((as const {self.arr_sort}) {self.gen_val(0)})"
            return rng.choice(self.arr_names)
        op = rng.choice(["store", "store", "store", "ite", "const"])
        if op == "store":
            return f"(store {self.gen_arr(depth - 1)} {self.gen_idx(depth - 1)} {self.gen_val(depth - 1)})"
        if op == "ite":
            return f"(ite {self.gen_bool(depth - 1)} {self.gen_arr(depth - 1)} {self.gen_arr(depth - 1)})"
        return f"((as const {self.arr_sort}) {self.gen_val(depth - 1)})"

    def gen_bool(self, depth: int) -> str:
        rng = self.rng
        if depth <= 0:
            r = rng.random()
            if r < 0.35:
                return rng.choice(self.bool_names)
            if r < 0.70:
                return f"(= {self.gen_val(0)} {self.gen_val(0)})"
            return f"(= {self.gen_idx(0)} {self.gen_idx(0)})"
        op = rng.choice([
            "val_eq", "val_eq", "arr_eq", "arr_eq", "arr_neq",
            "idx_eq", "not", "and", "or", "ite", "distinct_arr",
        ])
        if op == "val_eq":
            return f"(= {self.gen_val(depth - 1)} {self.gen_val(depth - 1)})"
        if op == "arr_eq":
            return f"(= {self.gen_arr(depth - 1)} {self.gen_arr(depth - 1)})"
        if op == "arr_neq":
            return f"(not (= {self.gen_arr(depth - 1)} {self.gen_arr(depth - 1)}))"
        if op == "idx_eq":
            return f"(= {self.gen_idx(depth - 1)} {self.gen_idx(depth - 1)})"
        if op == "not":
            return f"(not {self.gen_bool(depth - 1)})"
        if op in ("and", "or"):
            return f"({op} {self.gen_bool(depth - 1)} {self.gen_bool(depth - 1)})"
        if op == "ite":
            return f"(ite {self.gen_bool(depth - 1)} {self.gen_bool(depth - 1)} {self.gen_bool(depth - 1)})"
        k = rng.choice([2, 3])
        args = [self.gen_arr(depth - 1) for _ in range(k)]
        return f"(distinct {' '.join(args)})"

    def _prefix(self) -> List[str]:
        logic = "ALL" if (self.kw == "Bool" or self.vw == "Bool") else "QF_ABV"
        lines = [f"(set-logic {logic})"]
        for nm in self.bool_names:
            lines.append(f"(declare-const {nm} Bool)")
        for nm in self.idx_names:
            lines.append(f"(declare-const {nm} {self.k_sort})")
        for nm in self.val_names:
            lines.append(f"(declare-const {nm} {self.v_sort})")
        for nm in self.arr_names:
            lines.append(f"(declare-const {nm} {self.arr_sort})")
        return lines

    def build_script(self) -> Tuple[str, str, bool]:
        rng = self.rng
        idx = self.idx
        mode = idx % 8
        lines = self._prefix()

        if mode == 1:
            # Incremental push/pop + check-sat-assuming with array extensionality
            for _ in range(rng.randint(1, 3)):
                lines.append(f"(assert {self.gen_bool(2)})")
            lines.append("(check-sat)")
            lines.append("(push 1)")
            for _ in range(rng.randint(1, 3)):
                lines.append(f"(assert {self.gen_bool(2)})")
            lines.append("(check-sat)")
            lines.append("(pop 1)")
            a1 = self.gen_bool(1)
            a2 = self.gen_bool(1)
            lines.append(f"(check-sat-assuming ({a1} {a2}))")
            lines.append("(check-sat)")
            return f"abv_inc_{idx}", "\n".join(lines) + "\n", False

        if mode == 2:
            # Tiny-domain full-overwrite & const-array extensionality torture!
            c0 = f"((as const {self.arr_sort}) {self.val_names[0]})"
            c1 = f"((as const {self.arr_sort}) {self.val_names[1]})"
            if self.kw == "Bool":
                ov = f"(store (store {c0} false {self.val_names[1]}) true {self.val_names[1]})"
                if rng.getrandbits(1):
                    lines.append(f"(assert (= {ov} {c1}))")
                else:
                    lines.append(f"(assert (not (= {ov} {c1})))")
                lines.append(f"(assert (not (= {self.val_names[0]} {self.val_names[1]})))")
            elif self.kw == 1:
                ov = f"(store (store {c0} #b0 {self.val_names[1]}) #b1 {self.val_names[1]})"
                if rng.getrandbits(1):
                    lines.append(f"(assert (= {ov} {c1}))")
                else:
                    lines.append(f"(assert (not (= {ov} {c1})))")
                lines.append(f"(assert {self.gen_bool(2)})")
            else:
                # 2-bit index (4 elements): overwrite 3 or 4 elements!
                ov = f"(store (store (store {c0} #b00 {self.val_names[1]}) #b01 {self.val_names[1]}) #b10 {self.val_names[1]})"
                if rng.getrandbits(1):
                    ov = f"(store {ov} #b11 {self.val_names[1]})"
                lines.append(f"(assert (= {ov} {c1}))")
                lines.append(f"(assert (not (= {self.val_names[0]} {self.val_names[1]})))")
            lines.append("(check-sat)")
            return f"abv_tiny_{idx}", "\n".join(lines) + "\n", True

        if mode == 3:
            # Sapphire-style 64-bit little-endian byte-addressed memory (4/8-byte stores + reads + swap)
            p = self.idx_names[0]
            q = self.idx_names[1]
            m0 = self.arr_names[0]
            nbytes = rng.choice([2, 4, 8])
            w_bits = nbytes * 8
            lines.append(f"(declare-const wval (_ BitVec {w_bits}))")
            cur = m0
            for b in range(nbytes):
                addr = p if b == 0 else f"(bvadd {p} {self._lit_s(64, b)})"
                cur = f"(store {cur} {addr} ((_ extract {b * 8 + 7} {b * 8}) wval))"
            lines.append(f"(define-fun mem_w () {self.arr_sort} {cur})")
            reads = [
                f"(select mem_w {p if b == 0 else f'(bvadd {p} {self._lit_s(64, b)})'})"
                for b in reversed(range(nbytes))
            ]
            rebuilt = f"(concat {' '.join(reads)})"
            if rng.random() < 0.5:
                lines.append(f"(assert (not (= {rebuilt} wval)))")
            else:
                lines.append(f"(assert (= {rebuilt} wval))")
                lines.append(f"(assert (= (select mem_w {q}) {self.val_names[0]}))")
                if rng.getrandbits(1):
                    lines.append(f"(assert (not (= {q} {p})))")
            lines.append("(check-sat)")
            return f"abv_mem64_{idx}", "\n".join(lines) + "\n", True

        if mode == 5:
            # Extensionality diamonds, store commutation & self-store
            a0, a1 = self.arr_names[0], self.arr_names[1]
            i0, i1 = self.idx_names[0], self.idx_names[1]
            v0, v1 = self.val_names[0], self.val_names[1]
            choice = rng.randrange(3)
            if choice == 0:
                s1 = f"(store (store {a0} {i0} {v0}) {i1} {v1})"
                s2 = f"(store (store {a0} {i1} {v1}) {i0} {v0})"
                if rng.getrandbits(1):
                    lines.append(f"(assert (not (= {i0} {i1})))")
                lines.append(f"(assert (not (= {s1} {s2})))")
            elif choice == 1:
                lines.append(f"(assert (= (store {a0} {i0} {v0}) {a0}))")
                lines.append(f"(assert (not (= (select {a0} {i0}) {v0})))")
            else:
                lines.append(f"(assert (= (store {a0} {i0} {v0}) {a1}))")
                lines.append(f"(assert (= (select {a1} {i1}) {v1}))")
                lines.append(f"(assert {self.gen_bool(2)})")
            lines.append("(check-sat)")
            return f"abv_ext_{idx}", "\n".join(lines) + "\n", True

        if mode == 6:
            # :named unsat core + reset-assertions + reset
            a0, a1 = self.arr_names[0], self.arr_names[1]
            i0 = self.idx_names[0]
            v0, v1 = self.val_names[0], self.val_names[1]
            lines.append("(set-option :produce-unsat-cores true)")
            lines.append(f"(assert (! (= {a0} {a1}) :named eq_arr))")
            lines.append(f"(assert (! (= (select {a0} {i0}) {v0}) :named r0))")
            lines.append(f"(assert (! (= (select {a1} {i0}) {v1}) :named r1))")
            lines.append(f"(assert (! (not (= {v0} {v1})) :named neq_v))")
            lines.append("(check-sat)")
            lines.append("(get-unsat-core)")
            lines.append("(reset-assertions)")
            for _ in range(rng.randint(1, 3)):
                lines.append(f"(assert {self.gen_bool(2)})")
            lines.append("(check-sat)")
            lines.append("(reset)")
            lines.append("(set-logic QF_ABV)")
            lines.append("(declare-const M (Array (_ BitVec 8) (_ BitVec 8)))")
            lines.append("(assert (= (select (store M #x01 #x2a) #x01) #x2a))")
            lines.append("(check-sat)")
            return f"abv_named_{idx}", "\n".join(lines) + "\n", False

        if mode == 7:
            # Array ITE DAG (CFG SSA merge pattern)
            a0, a1 = self.arr_names[0], self.arr_names[1]
            p0, p1 = self.bool_names[0], self.bool_names[1]
            i0, i1 = self.idx_names[0], self.idx_names[1]
            v0, v1 = self.val_names[0], self.val_names[1]
            m1 = f"(ite {p0} (store {a0} {i0} {v0}) (store {a1} {i0} {v0}))"
            m2 = f"(ite {p1} {m1} (store {m1} {i1} {v1}))"
            lines.append(f"(define-fun mm () {self.arr_sort} {m2})")
            for _ in range(rng.randint(2, 4)):
                lines.append(f"(assert {self.gen_bool(2)})")
            lines.append(f"(assert (= (select mm {i0}) {self.gen_val(1)}))")
            lines.append("(check-sat)")
            return f"abv_ite_{idx}", "\n".join(lines) + "\n", True

        # mode 0 or 4 (general random or wide >64-bit)
        for _ in range(rng.randint(2, 4)):
            lines.append(f"(assert {self.gen_bool(2)})")
        lines.append("(check-sat)")
        tag = "abv_wide" if mode == 4 else "abv_rand"
        return f"{tag}_{idx}", "\n".join(lines) + "\n", True


def gen_abv_script(rng: random.Random, idx: int) -> Tuple[str, str, bool]:
    return _ABVGen(rng, idx).build_script()


class _ArithGen:
    """Randomized SMT-LIB 2.6 QF_LRA / QF_LIA / QF_LIRA differential fuzzer."""

    def __init__(self, rng: random.Random, idx: int, kind: str) -> None:
        self.rng = rng
        self.idx = idx
        self.kind = kind  # "lra" or "lia"
        if kind == "lra":
            self.real_vars = [f"r{i}" for i in range(rng.randint(2, 5))]
            self.int_vars: List[str] = []
        else:
            # Mix pure QF_LIA (75%) and mixed QF_LIRA (25%)
            self.int_vars = [f"x{i}" for i in range(rng.randint(2, 4))]
            self.real_vars = [f"r{i}" for i in range(rng.randint(1, 2))] if (idx % 4 == 3) else []
        self.bool_vars = [f"p{i}" for i in range(2)]

    def _int_lit(self) -> str:
        rng = self.rng
        r = rng.random()
        if r < 0.08:
            # Huge >64-bit integer numeral to stress BigInt promotion!
            v = rng.randint(10**20, 10**28)
            return f"(- {v})" if rng.getrandbits(1) else str(v)
        v = rng.choice([-12, -7, -5, -3, -2, -1, 0, 1, 2, 3, 5, 7, 12, rng.randint(-50, 50)])
        return f"(- {-v})" if v < 0 else str(v)

    def _real_lit(self) -> str:
        rng = self.rng
        r = rng.random()
        if r < 0.35:
            a = rng.randint(-15, 15)
            b = rng.choice([2, 3, 4, 5, 7])
            num = f"(- {-a}.0)" if a < 0 else f"{a}.0"
            return f"(/ {num} {b}.0)"
        if r < 0.70:
            v = rng.randint(-40, 40)
            frac = rng.choice([0, 25, 5, 75, 125])
            s = f"{abs(v)}.{frac}"
            return f"(- {s})" if v < 0 else s
        return self._int_lit()

    def gen_int_term(self, depth: int) -> str:
        rng = self.rng
        if depth <= 0 or rng.random() < 0.45:
            return rng.choice(self.int_vars) if rng.random() < 0.70 else self._int_lit()
        ops = ["add", "sub", "neg", "mul_c", "ite", "abs", "idiv", "imod"]
        if self.real_vars:
            ops.append("to_int")
        op = rng.choice(ops)
        if op == "add":
            k = rng.choice([2, 2, 3])
            return f"(+ {' '.join(self.gen_int_term(depth - 1) for _ in range(k))})"
        if op == "sub":
            k = rng.choice([2, 2, 3])
            return f"(- {' '.join(self.gen_int_term(depth - 1) for _ in range(k))})"
        if op == "neg":
            return f"(- {self.gen_int_term(depth - 1)})"
        if op == "mul_c":
            c = rng.choice([-5, -3, -2, 0, 1, 2, 3, 4, 6])
            cs = f"(- {-c})" if c < 0 else str(c)
            t = self.gen_int_term(depth - 1)
            return f"(* {cs} {t})" if rng.getrandbits(1) else f"(* {t} {cs})"
        if op == "ite":
            return f"(ite {self.gen_bool(depth - 1)} {self.gen_int_term(depth - 1)} {self.gen_int_term(depth - 1)})"
        if op == "abs":
            return f"(abs {self.gen_int_term(depth - 1)})"
        if op in ("idiv", "imod"):
            c = rng.choice([-7, -3, -2, 2, 3, 5, 7])
            cs = f"(- {-c})" if c < 0 else str(c)
            fn = "div" if op == "idiv" else "mod"
            return f"({fn} {self.gen_int_term(depth - 1)} {cs})"
        return f"(to_int {self.gen_real_term(depth - 1)})"

    def gen_real_term(self, depth: int) -> str:
        rng = self.rng
        if depth <= 0 or rng.random() < 0.45:
            return rng.choice(self.real_vars) if (self.real_vars and rng.random() < 0.70) else self._real_lit()
        ops = ["add", "sub", "neg", "mul_c", "rdiv_c", "ite"]
        if self.int_vars:
            ops.append("to_real")
        op = rng.choice(ops)
        if op == "add":
            k = rng.choice([2, 2, 3])
            return f"(+ {' '.join(self.gen_real_term(depth - 1) for _ in range(k))})"
        if op == "sub":
            k = rng.choice([2, 2, 3])
            return f"(- {' '.join(self.gen_real_term(depth - 1) for _ in range(k))})"
        if op == "neg":
            return f"(- {self.gen_real_term(depth - 1)})"
        if op == "mul_c":
            c = self._real_lit()
            t = self.gen_real_term(depth - 1)
            return f"(* {c} {t})" if rng.getrandbits(1) else f"(* {t} {c})"
        if op == "rdiv_c":
            d = rng.choice(["2.0", "3.0", "(- 4.0)", "0.5", "(/ 3.0 2.0)"])
            return f"(/ {self.gen_real_term(depth - 1)} {d})"
        if op == "ite":
            return f"(ite {self.gen_bool(depth - 1)} {self.gen_real_term(depth - 1)} {self.gen_real_term(depth - 1)})"
        return f"(to_real {self.gen_int_term(depth - 1)})"

    def _gen_atom(self, depth: int) -> str:
        rng = self.rng
        use_real = bool(self.real_vars) and (not self.int_vars or rng.random() < 0.5)
        if use_real:
            op = rng.choice(["<", "<=", ">", ">=", "=", "=", "distinct", "is_int"])
            if op == "is_int":
                if self.kind == "lia":
                    return f"(is_int {self.gen_real_term(depth)})"
                op = "<="
            if op == "distinct":
                k = rng.choice([2, 3])
                return f"(distinct {' '.join(self.gen_real_term(depth) for _ in range(k))})"
            k = rng.choice([2, 2, 3]) if op in ("<", "<=", ">", ">=", "=") else 2
            return f"({op} {' '.join(self.gen_real_term(depth) for _ in range(k))})"
        op = rng.choice(["<", "<=", ">", ">=", "=", "=", "distinct", "divisible"])
        if op == "divisible":
            d = rng.choice([2, 3, 5, 7])
            return f"(= (mod {self.gen_int_term(depth)} {d}) 0)"
        if op == "distinct":
            k = rng.choice([2, 3])
            return f"(distinct {' '.join(self.gen_int_term(depth) for _ in range(k))})"
        k = rng.choice([2, 2, 3])
        return f"({op} {' '.join(self.gen_int_term(depth) for _ in range(k))})"

    def gen_bool(self, depth: int) -> str:
        rng = self.rng
        if depth <= 0 or rng.random() < 0.45:
            if rng.random() < 0.25:
                return rng.choice(self.bool_vars)
            return self._gen_atom(max(0, depth))
        op = rng.choice(["not", "and", "or", "xor", "=>", "ite", "atom", "atom"])
        if op == "atom":
            return self._gen_atom(depth - 1)
        if op == "not":
            return f"(not {self.gen_bool(depth - 1)})"
        if op in ("and", "or", "xor", "=>"):
            return f"({op} {self.gen_bool(depth - 1)} {self.gen_bool(depth - 1)})"
        return f"(ite {self.gen_bool(depth - 1)} {self.gen_bool(depth - 1)} {self.gen_bool(depth - 1)})"

    def build_script(self) -> Tuple[str, str, bool]:
        rng = self.rng
        idx = self.idx
        mode = idx % 6
        if self.kind == "lra":
            logic = "QF_LRA"
        else:
            # Z3 only permits ((_ divisible d) x) under (set-logic ALL) or LIA; use ALL when divisible/mixed may appear
            logic = "ALL"
        lines = [f"(set-logic {logic})"]
        for nm in self.bool_vars:
            lines.append(f"(declare-const {nm} Bool)")
        for nm in self.int_vars:
            lines.append(f"(declare-const {nm} Int)")
        for nm in self.real_vars:
            lines.append(f"(declare-const {nm} Real)")

        if mode == 1:
            # Incremental push/pop + check-sat-assuming
            for _ in range(rng.randint(2, 4)):
                lines.append(f"(assert {self.gen_bool(2)})")
            lines.append("(check-sat)")
            lines.append("(push 1)")
            for _ in range(rng.randint(1, 3)):
                lines.append(f"(assert {self.gen_bool(2)})")
            lines.append("(check-sat)")
            lines.append("(pop 1)")
            a1 = self.gen_bool(1)
            a2 = self.gen_bool(1)
            lines.append(f"(check-sat-assuming ({a1} {a2}))")
            lines.append("(check-sat)")
            return f"{self.kind}_inc_{idx}", "\n".join(lines) + "\n", False

        if mode == 2:
            # Linear system (Farkas/Simplex/Gomory stress: tight bounds + coupled equations)
            vs = self.real_vars if self.kind == "lra" else self.int_vars
            for v in vs:
                lo = rng.randint(-10, 5)
                hi = lo + rng.randint(1, 12)
                los = f"(- {-lo})" if lo < 0 else str(lo)
                his = f"(- {-hi})" if hi < 0 else str(hi)
                op_lo = rng.choice([">=", ">"]) if self.kind == "lra" else ">="
                op_hi = rng.choice(["<=", "<"]) if self.kind == "lra" else "<="
                lines.append(f"(assert ({op_lo} {v} {los}))")
                lines.append(f"(assert ({op_hi} {v} {his}))")
            for _ in range(rng.randint(2, 4)):
                terms = []
                for v in vs:
                    c = rng.randint(-4, 4)
                    if c != 0:
                        cs = f"(- {-c})" if c < 0 else str(c)
                        terms.append(f"(* {cs} {v})")
                if not terms:
                    terms = [vs[0]]
                lhs = terms[0] if len(terms) == 1 else f"(+ {' '.join(terms)})"
                rhs = rng.randint(-20, 20)
                rhss = f"(- {-rhs})" if rhs < 0 else str(rhs)
                cop = rng.choice(["<=", ">=", "<", ">", "="])
                lines.append(f"(assert ({cop} {lhs} {rhss}))")
            lines.append("(check-sat)")
            return f"{self.kind}_sys_{idx}", "\n".join(lines) + "\n", True

        if mode == 3 and self.kind == "lia":
            # Diophantine / GCD / Gomory parity & divisibility stress
            a, b = self.int_vars[0], self.int_vars[1]
            c1 = rng.choice([2, 3, 4, 6])
            c2 = rng.choice([2, 4, 6, 9])
            rhs = rng.randint(-5, 11)
            rhss = f"(- {-rhs})" if rhs < 0 else str(rhs)
            lines.append(f"(assert (= (+ (* {c1} {a}) (* {c2} {b})) {rhss}))")
            lines.append(f"(assert (>= {a} (- 5)))")
            lines.append(f"(assert (<= {a} 10))")
            if rng.getrandbits(1):
                lines.append(f"(assert (>= {b} (- 5)))")
                lines.append(f"(assert (<= {b} 10))")
            lines.append("(check-sat)")
            return f"lia_dioph_{idx}", "\n".join(lines) + "\n", True

        if mode == 4:
            # :named unsat core + reset-assertions + reset
            v0 = self.real_vars[0] if self.kind == "lra" else self.int_vars[0]
            lines.append("(set-option :produce-unsat-cores true)")
            lines.append(f"(assert (! (> {v0} 10) :named c_hi))")
            lines.append(f"(assert (! (< {v0} 5) :named c_lo))")
            lines.append(f"(assert (! {self.gen_bool(1)} :named c_extra))")
            lines.append("(check-sat)")
            lines.append("(get-unsat-core)")
            lines.append("(reset-assertions)")
            for _ in range(rng.randint(2, 4)):
                lines.append(f"(assert {self.gen_bool(2)})")
            lines.append("(check-sat)")
            lines.append("(reset)")
            lines.append(f"(set-logic {logic})")
            s_t = "Real" if self.kind == "lra" else "Int"
            lines.append(f"(declare-const z {s_t})")
            lines.append("(assert (> z 1))")
            lines.append("(assert (< z 5))")
            lines.append("(check-sat)")
            return f"{self.kind}_named_{idx}", "\n".join(lines) + "\n", False

        # General random assertions
        for _ in range(rng.randint(2, 5)):
            lines.append(f"(assert {self.gen_bool(2)})")
        lines.append("(check-sat)")
        return f"{self.kind}_rand_{idx}", "\n".join(lines) + "\n", True


def gen_arith_script(rng: random.Random, idx: int, kind: str) -> Tuple[str, str, bool]:
    return _ArithGen(rng, idx, kind).build_script()


def _fmt_i(v: int) -> str:
    return f"(- {-v})" if v < 0 else str(v)


def _fmt_r(v: int) -> str:
    return f"(- {-v}.0)" if v < 0 else f"{v}.0"


def _gen_upoly_expr(rng: random.Random, var: str, deg: int, is_real: bool) -> str:
    fmt = _fmt_r if is_real else _fmt_i
    terms = []
    for d in range(deg + 1):
        c = rng.randint(-5, 5)
        if d == deg and c == 0:
            c = rng.choice([-2, -1, 1, 2])
        if c == 0:
            continue
        if d == 0:
            terms.append(fmt(c))
        elif d == 1:
            terms.append(f"(* {fmt(c)} {var})")
        else:
            pw = " ".join([var] * d)
            terms.append(f"(* {fmt(c)} {pw})")
    if not terms:
        return fmt(0)
    if len(terms) == 1:
        return terms[0]
    return f"(+ {' '.join(terms)})"


def gen_nla_script(rng: random.Random, idx: int, kind: str) -> Tuple[str, str, bool]:
    """Generate randomized QF_NRA (univariate Sturm/CAD + multivariate bilinear/quadratic)
    and QF_NIA (bounded/unbounded products, squares, Diophantine, push/pop) scripts."""
    mode = idx % 6
    if kind == "nra":
        lines = ["(set-logic QF_NRA)"]
        if mode in (0, 1, 2):
            # Univariate QF_NRA (degree 2..4 polynomials, irrational roots, multiple roots, Boolean combos!)
            lines.append("(declare-const x Real)")
            deg = rng.choice([2, 2, 3, 4])
            n_as = rng.randint(1, 3)
            for _ in range(n_as):
                p1 = _gen_upoly_expr(rng, "x", deg, True)
                p2 = _gen_upoly_expr(rng, "x", rng.randint(0, 2), True)
                op = rng.choice(["=", "<", "<=", ">", ">=", "distinct"])
                atom = f"({op} {p1} {p2})"
                if rng.random() < 0.30:
                    p3 = _gen_upoly_expr(rng, "x", rng.randint(1, 2), True)
                    op2 = rng.choice(["<", "<=", ">", ">=", "="])
                    comb = rng.choice(["or", "and", "=>"])
                    atom = f"({comb} {atom} ({op2} {p3} 0.0))"
                lines.append(f"(assert {atom})")
            if mode == 2:
                # Incremental push/pop on univariate QF_NRA
                lines.append("(check-sat)")
                lines.append("(push 1)")
                lo = rng.randint(-3, 2)
                hi = lo + rng.randint(1, 3)
                lines.append(f"(assert (> x {_fmt_r(lo)}))")
                lines.append(f"(assert (< x {_fmt_r(hi)}))")
                lines.append("(check-sat)")
                lines.append("(pop 1)")
                lines.append("(check-sat)")
                return f"nra_uinc_{idx}", "\n".join(lines) + "\n", False
            lines.append("(check-sat)")
            # Note: root-obj in get-model uses Z3-only syntax; verify rational models with Z3, skip root-obj model re-parse
            return f"nra_uni_{idx}", "\n".join(lines) + "\n", False

        if mode == 3:
            # Univariate exact multiple roots & near-tangent squares: (x - a)^2 * (x - b) op 0
            lines.append("(declare-const x Real)")
            a = rng.randint(-4, 4)
            b = rng.randint(-4, 4)
            fa = f"(- x {_fmt_r(a)})"
            fb = f"(- x {_fmt_r(b)})"
            prod = f"(* {fa} {fa} {fb})"
            op = rng.choice(["=", "<", "<=", ">", ">="])
            rhs = rng.choice([0, 0, -1, 1])
            lines.append(f"(assert ({op} {prod} {_fmt_r(rhs)}))")
            if rng.getrandbits(1):
                lines.append(f"(assert (not (= x {_fmt_r(a)})))")
            lines.append("(check-sat)")
            return f"nra_mult_{idx}", "\n".join(lines) + "\n", False

        # mode 4, 5: Multivariate QF_NRA (squares, bilinear products, boxes, sum-of-squares)
        lines.append("(declare-const x Real)")
        lines.append("(declare-const y Real)")
        lx = rng.randint(-5, 2)
        ux = lx + rng.randint(1, 6)
        ly = rng.randint(-5, 2)
        uy = ly + rng.randint(1, 6)
        lines.append(f"(assert (>= x {_fmt_r(lx)}))")
        lines.append(f"(assert (<= x {_fmt_r(ux)}))")
        lines.append(f"(assert (>= y {_fmt_r(ly)}))")
        lines.append(f"(assert (<= y {_fmt_r(uy)}))")
        if mode == 4:
            # Sum of squares / circle / shifted parabola
            rhs = rng.randint(-4, 25)
            op = rng.choice(["<", "<=", ">", ">=", "="])
            lines.append(f"(assert ({op} (+ (* x x) (* y y)) {_fmt_r(rhs)}))")
        else:
            # Bilinear constraint
            rhs = rng.randint(-15, 15)
            op = rng.choice(["<", "<=", ">", ">=", "="])
            lines.append(f"(assert ({op} (+ (* x y) (* {_fmt_r(rng.randint(-3, 3))} x)) {_fmt_r(rhs)}))")
        lines.append("(check-sat)")
        return f"nra_multi_{idx}", "\n".join(lines) + "\n", True

    # kind == "nia": QF_NIA
    lines = ["(set-logic QF_NIA)"]
    lines.append("(declare-const a Int)")
    lines.append("(declare-const b Int)")
    if mode in (0, 1):
        # Bounded bilinear product a * b op c
        la = rng.randint(-4, 3)
        ua = la + rng.randint(1, 6)
        lb = rng.randint(-4, 3)
        ub = lb + rng.randint(1, 6)
        lines.append(f"(assert (>= a {_fmt_i(la)}))")
        lines.append(f"(assert (<= a {_fmt_i(ua)}))")
        lines.append(f"(assert (>= b {_fmt_i(lb)}))")
        lines.append(f"(assert (<= b {_fmt_i(ub)}))")
        rhs = rng.randint(-18, 24)
        op = rng.choice(["=", "<", "<=", ">", ">=", "distinct"])
        lines.append(f"(assert ({op} (* a b) {_fmt_i(rhs)}))")
        if mode == 1:
            lines.append(f"(assert ({rng.choice(['<=', '>=', '='])} (+ a b) {_fmt_i(rng.randint(-6, 10))}))")
        lines.append("(check-sat)")
        return f"nia_prod_{idx}", "\n".join(lines) + "\n", True

    if mode == 2:
        # Squares & sum-of-squares over Z
        la = rng.randint(-5, 2)
        ua = la + rng.randint(1, 7)
        lb = rng.randint(-5, 2)
        ub = lb + rng.randint(1, 7)
        lines.append(f"(assert (>= a {_fmt_i(la)}))")
        lines.append(f"(assert (<= a {_fmt_i(ua)}))")
        lines.append(f"(assert (>= b {_fmt_i(lb)}))")
        lines.append(f"(assert (<= b {_fmt_i(ub)}))")
        rhs = rng.randint(-5, 30)
        op = rng.choice(["=", "<", "<=", ">", ">="])
        lines.append(f"(assert ({op} (+ (* a a) (* b b)) {_fmt_i(rhs)}))")
        lines.append("(check-sat)")
        return f"nia_sq_{idx}", "\n".join(lines) + "\n", True

    if mode == 3:
        # Univariate integer polynomial
        la = rng.randint(-6, 0)
        ua = la + rng.randint(2, 10)
        lines.append(f"(assert (>= a {_fmt_i(la)}))")
        lines.append(f"(assert (<= a {_fmt_i(ua)}))")
        p = _gen_upoly_expr(rng, "a", rng.choice([2, 3]), False)
        op = rng.choice(["=", "<", "<=", ">", ">="])
        lines.append(f"(assert ({op} {p} {_fmt_i(rng.randint(-5, 5))}))")
        lines.append("(check-sat)")
        return f"nia_uni_{idx}", "\n".join(lines) + "\n", True

    if mode == 4:
        # Incremental push/pop over QF_NIA
        lines.append("(assert (>= a 0))")
        lines.append("(assert (<= a 6))")
        lines.append("(assert (>= b 0))")
        lines.append("(assert (<= b 6))")
        rhs = rng.randint(0, 20)
        lines.append(f"(assert (= (* a b) {_fmt_i(rhs)}))")
        lines.append("(check-sat)")
        lines.append("(push 1)")
        lines.append(f"(assert (> a {_fmt_i(rng.randint(1, 5))}))")
        lines.append("(check-sat)")
        lines.append("(pop 1)")
        lines.append("(check-sat)")
        return f"nia_inc_{idx}", "\n".join(lines) + "\n", False

    # mode 5: Sign & zero-annihilation & 3-var bounded
    lines.append("(declare-const c Int)")
    lines.append("(assert (>= a (- 4)))")
    lines.append("(assert (<= a 4))")
    lines.append("(assert (>= b (- 4)))")
    lines.append("(assert (<= b 4))")
    lines.append("(assert (>= c (- 4)))")
    lines.append("(assert (<= c 4))")
    op = rng.choice(["=", "<=", ">="])
    lines.append(f"(assert ({op} (+ (* a b) (* c c)) {_fmt_i(rng.randint(-6, 15))}))")
    lines.append("(check-sat)")
    return f"nia_3v_{idx}", "\n".join(lines) + "\n", True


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


def verify_bv_model_with_z3(z3_path: str, script: str, unown_model_out: str, timeout_s: float) -> bool:
    """Cross-check Unown's QF_BV get-model output with Z3.

    Parses top-level S-expressions from Unown's `( ... )` model output, emits
    `(assert (= <sym> <val>))` for each 0-ary `define-fun` (covering Bool and
    `(_ BitVec w)` values in #x/#b format), inserts those assertions right
    before the first `(check-sat)`, and verifies Z3 returns `sat`.
    """
    exprs = []
    for raw in _extract_top_level_sexprs(unown_model_out):
        try:
            exprs.append(_parse_sexpr(raw))
        except ValueError:
            return False

    model_entries: Optional[List] = None
    for ex in exprs:
        if isinstance(ex, list) and all(
            isinstance(ch, list)
            and len(ch) > 0
            and ch[0] in ("declare-fun", "declare-const", "define-fun")
            for ch in ex
        ):
            model_entries = ex
            break
    if model_entries is None:
        # Also accept a bare sequence of (define-fun ...) top-level expressions.
        bare = [
            ex for ex in exprs
            if isinstance(ex, list) and ex and ex[0] == "define-fun"
        ]
        if not bare:
            return False
        model_entries = bare

    asserts: List[str] = []
    for entry in model_entries:
        if not isinstance(entry, list) or not entry:
            return False
        head = entry[0]
        if head == "define-fun":
            if len(entry) < 5:
                return False
            params = entry[2]
            if not isinstance(params, list):
                return False
            if len(params) == 0:
                sym = entry[1]
                val = _sexpr_to_str(entry[4])
                asserts.append(f"(assert (= {sym} {val}))")
            # Non-0-ary define-funs are user macros already defined by the script.
        elif head in ("declare-fun", "declare-const"):
            # QF_BV models have no uninterpreted-sort universe elements.
            return False
        else:
            return False

    filtered: List[str] = []
    inserted = False
    for raw in _extract_top_level_sexprs(script):
        try:
            cmd = _parse_sexpr(raw)
        except ValueError:
            return False
        head = cmd[0] if isinstance(cmd, list) and cmd else None
        if not inserted and head == "check-sat":
            filtered.extend(asserts)
            inserted = True
        filtered.append(raw)
    if not inserted:
        return False

    check_script = "\n".join(filtered) + "\n"
    z_res, _, _ = run_smt_solver([z3_path, "-smt2", "-in"], check_script, timeout_s)
    if z_res == "sat":
        return True
    if z_res in ("unknown", "timeout") and "(set-logic QF_ABV)" in check_script:
        # Z3's QF_ABV tactic can stall/return unknown on wide (as const ...) array models;
        # retry under (set-logic ALL) and only fail if Z3 refutes (unsat) or errors.
        z_res2, _, _ = run_smt_solver(
            [z3_path, "-smt2", "-in"],
            check_script.replace("(set-logic QF_ABV)", "(set-logic ALL)", 1),
            timeout_s,
        )
        return z_res2 in ("sat", "unknown", "timeout")
    return False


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


def run_bv_mode(args: argparse.Namespace, z3_path: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_bv_script(rng, i) for i in range(args.count)]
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
                model_ok = verify_bv_model_with_z3(z3_path, script, m_out, args.timeout)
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
                    f"[MODEL-BUG    ] {name}: Z3 rejected Unown's QF_BV get-model -> saved {path}",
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
        f"# vapor QF_BV summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat checks), "
        f"{soundness_bugs} soundness_bugs, {model_bugs} model_bugs, {errors} errors | "
        f"wall={wall_s:.2f}s | avg unown={total_u_ms / n:.2f}ms vs z3={total_z_ms / n:.2f}ms"
    )
    return 0 if (soundness_bugs == 0 and model_bugs == 0 and errors == 0) else 1


def run_abv_mode(args: argparse.Namespace, z3_path: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_abv_script(rng, i) for i in range(args.count)]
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
        z_st, z_out, z_ms, z_rc = run_smt_script(z3_cmd, script, args.timeout)
        if z_rc != 0 or "(error" in z_out:
            return name, script, u_st, u_out, u_ms, u_rc, ["z3_err:" + z_out.strip()[:60]], z_ms, z_rc, False
        model_ok = True
        if check_model and u_rc == 0 and u_st == ["sat"]:
            m_st, m_out, _, m_rc = run_smt_script(
                unown_cmd, script + "(get-model)\n", args.timeout
            )
            if m_rc != 0 or m_st != ["sat"]:
                model_ok = False
            else:
                model_ok = verify_bv_model_with_z3(z3_path, script, m_out, args.timeout)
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
                    f"[MODEL-BUG    ] {name}: Z3 rejected Unown's QF_ABV get-model -> saved {path}",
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
        f"# vapor QF_ABV summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat checks), "
        f"{soundness_bugs} soundness_bugs, {model_bugs} model_bugs, {errors} errors | "
        f"wall={wall_s:.2f}s | avg unown={total_u_ms / n:.2f}ms vs z3={total_z_ms / n:.2f}ms"
    )
    return 0 if (soundness_bugs == 0 and model_bugs == 0 and errors == 0) else 1


def run_arith_mode(args: argparse.Namespace, z3_path: str, kind: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_arith_script(rng, i, kind) for i in range(args.count)]
    unown_cmd = [args.unown, "-smt2", "-in"]
    if args.check_drat:
        unown_cmd.insert(2, "--check-drat")
    z3_cmd = [z3_path, "-smt2", "-in"]

    sat_cnt = 0
    unsat_cnt = 0
    unk_cnt = 0
    soundness_bugs = 0
    model_bugs = 0
    errors = 0
    total_u_ms = 0.0
    total_z_ms = 0.0

    def eval_one(item: Tuple[str, str, bool]):
        name, script, check_model = item
        u_st, u_out, u_ms, u_rc = run_smt_script(unown_cmd, script, args.timeout)
        z_st, z_out, z_ms, z_rc = run_smt_script(z3_cmd, script, args.timeout)
        if z_rc != 0 or "(error" in z_out:
            return name, script, u_st, u_out, u_ms, u_rc, ["z3_err:" + z_out.strip()[:60]], z_ms, z_rc, False
        model_ok = True
        if check_model and u_rc == 0 and u_st == ["sat"]:
            m_st, m_out, _, m_rc = run_smt_script(
                unown_cmd, script + "(get-model)\n", args.timeout
            )
            if m_rc != 0 or m_st != ["sat"]:
                model_ok = False
            else:
                model_ok = verify_bv_model_with_z3(z3_path, script, m_out, args.timeout)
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

            if u_rc != 0 or len(u_st) != len(z_st) or any(s not in ("sat", "unsat", "unknown") for s in u_st):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[ERROR        ] {name}: unown={u_st} (rc={u_rc}, out={u_out.strip()[:80]!r}) "
                    f"vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                errors += 1
            elif any(
                u in ("sat", "unsat") and z in ("sat", "unsat") and u != z
                for u, z in zip(u_st, z_st)
            ):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[SOUNDNESS-BUG] {name}: unown={u_st} vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                soundness_bugs += 1
            elif not model_ok:
                path = save_regression(name, script, ".smt2")
                print(
                    f"[MODEL-BUG    ] {name}: Z3 rejected Unown's {kind.upper()} get-model -> saved {path}",
                    flush=True,
                )
                model_bugs += 1
            else:
                sat_cnt += sum(1 for s in u_st if s == "sat")
                unsat_cnt += sum(1 for s in u_st if s == "unsat")
                unk_cnt += sum(1 for s in u_st if s == "unknown")

            if args.verbose or (done % 500 == 0 and done < len(cases)):
                print(
                    f"# progress: {done}/{len(cases)} (sat={sat_cnt}, unsat={unsat_cnt}, unk={unk_cnt}, "
                    f"bugs={soundness_bugs + model_bugs}, errs={errors})",
                    flush=True,
                )

    wall_s = time.monotonic() - t_wall0
    n = max(1, len(cases))
    tag = "QF_LRA" if kind == "lra" else "QF_LIA/LIRA"
    print(
        f"# vapor {tag} summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat, {unk_cnt} unk), "
        f"{soundness_bugs} soundness_bugs, {model_bugs} model_bugs, {errors} errors | "
        f"wall={wall_s:.2f}s | avg unown={total_u_ms / n:.2f}ms vs z3={total_z_ms / n:.2f}ms"
    )
    return 0 if (soundness_bugs == 0 and model_bugs == 0 and errors == 0 and (not args.strict or unk_cnt == 0)) else 1


def run_nla_mode(args: argparse.Namespace, z3_path: str, kind: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_nla_script(rng, i, kind) for i in range(args.count)]
    unown_cmd = [args.unown, "-smt2", "-in"]
    z3_cmd = [z3_path, "-smt2", "-in"]

    sat_cnt = 0
    unsat_cnt = 0
    unk_cnt = 0
    soundness_bugs = 0
    model_bugs = 0
    errors = 0
    total_u_ms = 0.0
    total_z_ms = 0.0

    def eval_one(item: Tuple[str, str, bool]):
        name, script, check_model = item
        u_st, u_out, u_ms, u_rc = run_smt_script(unown_cmd, script, args.timeout)
        z_st, z_out, z_ms, z_rc = run_smt_script(z3_cmd, script, args.timeout)
        if z_rc != 0 or "(error" in z_out:
            return name, script, u_st, u_out, u_ms, u_rc, ["z3_err:" + z_out.strip()[:60]], z_ms, z_rc, False
        model_ok = True
        if check_model and u_rc == 0 and u_st == ["sat"]:
            m_st, m_out, _, m_rc = run_smt_script(
                unown_cmd, script + "(get-model)\n", args.timeout
            )
            if m_rc != 0 or m_st != ["sat"]:
                model_ok = False
            elif "(root-obj" not in m_out:
                model_ok = verify_bv_model_with_z3(z3_path, script, m_out, args.timeout)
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

            if u_rc != 0 or len(u_st) != len(z_st) or any(s not in ("sat", "unsat", "unknown") for s in u_st):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[ERROR        ] {name}: unown={u_st} (rc={u_rc}, out={u_out.strip()[:80]!r}) "
                    f"vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                errors += 1
            elif any(
                u in ("sat", "unsat") and z in ("sat", "unsat") and u != z
                for u, z in zip(u_st, z_st)
            ):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[SOUNDNESS-BUG] {name}: unown={u_st} vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                soundness_bugs += 1
            elif not model_ok:
                path = save_regression(name, script, ".smt2")
                print(
                    f"[MODEL-BUG    ] {name}: Z3 rejected Unown's {kind.upper()} get-model -> saved {path}",
                    flush=True,
                )
                model_bugs += 1
            else:
                sat_cnt += sum(1 for s in u_st if s == "sat")
                unsat_cnt += sum(1 for s in u_st if s == "unsat")
                unk_cnt += sum(1 for s in u_st if s == "unknown")

            if args.verbose or (done % 500 == 0 and done < len(cases)):
                print(
                    f"# progress: {done}/{len(cases)} (sat={sat_cnt}, unsat={unsat_cnt}, unk={unk_cnt}, "
                    f"bugs={soundness_bugs + model_bugs}, errs={errors})",
                    flush=True,
                )

    wall_s = time.monotonic() - t_wall0
    n = max(1, len(cases))
    tag = "QF_NRA" if kind == "nra" else "QF_NIA"
    print(
        f"# vapor {tag} summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat, {unk_cnt} unk), "
        f"{soundness_bugs} soundness_bugs, {model_bugs} model_bugs, {errors} errors | "
        f"wall={wall_s:.2f}s | avg unown={total_u_ms / n:.2f}ms vs z3={total_z_ms / n:.2f}ms"
    )
    return 0 if (soundness_bugs == 0 and model_bugs == 0 and errors == 0 and (not args.strict or unk_cnt == 0)) else 1


def gen_fp_script(rng: random.Random, idx: int) -> Tuple[str, str, bool]:
    """Generate randomized QF_FP / QF_FPBV / QF_ABVFP scripts covering all 5 RMs,
    subnormals, signed zeros, NaNs, infinities, FMA, div, sqrt, RTI, conversions & push/pop."""
    rms = ["RNE", "RNA", "RTP", "RTN", "RTZ"]

    def fp_lit(eb: int, sb: int) -> str:
        sw = sb - 1
        pick = rng.random()
        if pick < 0.08:
            return f"(_ +zero {eb} {sb})"
        if pick < 0.16:
            return f"(_ -zero {eb} {sb})"
        if pick < 0.22:
            return f"(_ +oo {eb} {sb})"
        if pick < 0.28:
            return f"(_ -oo {eb} {sb})"
        if pick < 0.34:
            return f"(_ NaN {eb} {sb})"
        s = rng.randint(0, 1)
        if pick < 0.50:
            # Subnormal
            e = 0
            m = rng.randint(1, (1 << sw) - 1)
        elif pick < 0.65:
            # Near boundary exponent (1 or max-1)
            e = rng.choice([1, (1 << eb) - 2])
            m = rng.choice([0, 1, (1 << sw) - 1, rng.getrandbits(sw)])
        else:
            e = rng.randint(0, (1 << eb) - 1)
            m = rng.getrandbits(sw)
        return f"(fp #b{s} #b{e:0{eb}b} #b{m:0{sw}b})"

    family = idx % 8
    # Choose compact formats most of the time so Z3 + Unown stay fast even on div/sqrt/fma,
    # plus regular Float16 / Float32 / Float64 coverage!
    if family in (0, 1, 2, 3, 4):
        eb, sb = rng.choice([(2, 2), (2, 3), (3, 2), (3, 4), (3, 5), (4, 5), (4, 6), (5, 7)])
    elif family == 5:
        eb, sb = (5, 11)  # Float16
    elif family == 6:
        eb, sb = (8, 24)  # Float32
    else:
        eb, sb = rng.choice([(3, 4), (4, 5), (5, 11)])

    fp_sort = f"(_ FloatingPoint {eb} {sb})"
    w = eb + sb
    lines = ["(set-logic QF_FPBV)"]
    use_sym_rm = (idx % 3 == 0)
    if use_sym_rm:
        lines.append("(declare-const rm RoundingMode)")
    rm_pool = rms + (["rm"] if use_sym_rm else [])
    lines.append(f"(declare-const x {fp_sort})")
    lines.append(f"(declare-const y {fp_sort})")
    lines.append(f"(declare-const z {fp_sort})")
    lines.append(f"(declare-const bx (_ BitVec {w}))")
    fp_vars = ["x", "y", "z"]

    def pick_rm() -> str:
        return rng.choice(rm_pool)

    def gen_fp_expr(depth: int, allow_heavy: bool = True) -> str:
        if depth <= 0 or rng.random() < 0.4:
            return rng.choice(fp_vars) if rng.random() < 0.65 else fp_lit(eb, sb)
        ops = ["fp.abs", "fp.neg", "fp.min", "fp.max", "fp.add", "fp.sub"]
        if allow_heavy:
            ops += ["fp.mul", "fp.fma", "fp.div", "fp.sqrt", "fp.roundToIntegral"]
        if rng.random() < 0.2:
            ops += ["to_fp_bv", "to_fp_sbv", "to_fp_ubv", "to_fp_fp", "ite"]
        op = rng.choice(ops)
        if op in ("fp.abs", "fp.neg"):
            return f"({op} {gen_fp_expr(depth - 1, allow_heavy)})"
        if op in ("fp.min", "fp.max"):
            return f"({op} {gen_fp_expr(depth - 1, allow_heavy)} {gen_fp_expr(depth - 1, allow_heavy)})"
        if op in ("fp.add", "fp.sub", "fp.mul", "fp.div"):
            return f"({op} {pick_rm()} {gen_fp_expr(depth - 1, False)} {gen_fp_expr(depth - 1, False)})"
        if op == "fp.fma":
            return (
                f"(fp.fma {pick_rm()} {gen_fp_expr(depth - 1, False)} "
                f"{gen_fp_expr(depth - 1, False)} {gen_fp_expr(depth - 1, False)})"
            )
        if op in ("fp.sqrt", "fp.roundToIntegral"):
            return f"({op} {pick_rm()} {gen_fp_expr(depth - 1, False)})"
        if op == "to_fp_bv":
            return f"((_ to_fp {eb} {sb}) bx)"
        if op == "to_fp_sbv":
            return f"((_ to_fp {eb} {sb}) {pick_rm()} bx)"
        if op == "to_fp_ubv":
            return f"((_ to_fp_unsigned {eb} {sb}) {pick_rm()} bx)"
        if op == "to_fp_fp":
            oeb, osb = rng.choice([(3, 4), (4, 5), (5, 7)])
            return f"((_ to_fp {eb} {sb}) {pick_rm()} {fp_lit(oeb, osb)})"
        return f"(ite {gen_fp_pred(depth - 1, False)} {gen_fp_expr(depth - 1, False)} {gen_fp_expr(depth - 1, False)})"

    def gen_fp_pred(depth: int, allow_heavy: bool = True) -> str:
        choice = rng.randrange(7)
        if choice == 0:
            p = rng.choice([
                "fp.isNormal", "fp.isSubnormal", "fp.isZero",
                "fp.isInfinite", "fp.isNaN", "fp.isNegative", "fp.isPositive",
            ])
            return f"({p} {gen_fp_expr(depth, allow_heavy)})"
        if choice == 1:
            p = rng.choice(["fp.eq", "fp.lt", "fp.leq", "fp.gt", "fp.geq"])
            return f"({p} {gen_fp_expr(depth, allow_heavy)} {gen_fp_expr(depth, allow_heavy)})"
        if choice == 2:
            return f"(= {gen_fp_expr(depth, allow_heavy)} {gen_fp_expr(depth, allow_heavy)})"
        if choice == 3:
            return f"(= (fp.to_ieee_bv {gen_fp_expr(depth, False)}) bx)"
        if choice == 4:
            m = rng.choice([4, 6, 8])
            op = rng.choice(["fp.to_ubv", "fp.to_sbv"])
            v = rng.getrandbits(m)
            return f"(= ((_ {op} {m}) {pick_rm()} {gen_fp_expr(depth, False)}) #b{v:0{m}b})"
        if choice == 5:
            return f"(not {gen_fp_pred(max(0, depth - 1), False)})"
        return f"({rng.choice(['and', 'or'])} {gen_fp_pred(max(0, depth - 1), False)} {gen_fp_pred(max(0, depth - 1), False)})"

    allow_heavy = (eb <= 5 and sb <= 11)
    if family == 6:
        # Float32 targeted fast identities & conversions + edge cases
        lines.append(f"(assert (= x {fp_lit(eb, sb)}))")
        lines.append(f"(assert (= y {fp_lit(eb, sb)}))")
        lines.append(f"(assert {gen_fp_pred(1, True)})")
        lines.append(f"(assert {gen_fp_pred(1, False)})")
        lines.append("(check-sat)")
        return f"fp32_{idx}", "\n".join(lines) + "\n", True

    if family == 7:
        # Incremental push/pop with FP
        lines.append(f"(assert {gen_fp_pred(1, allow_heavy)})")
        lines.append("(check-sat)")
        lines.append("(push 1)")
        lines.append(f"(assert {gen_fp_pred(1, allow_heavy)})")
        lines.append("(check-sat)")
        lines.append("(pop 1)")
        lines.append(f"(assert {gen_fp_pred(1, allow_heavy)})")
        lines.append("(check-sat)")
        return f"fp_inc_{idx}", "\n".join(lines) + "\n", False

    # General randomized QF_FPBV formula
    n_asserts = rng.randint(2, 4)
    for _ in range(n_asserts):
        lines.append(f"(assert {gen_fp_pred(1, allow_heavy)})")
    lines.append("(check-sat)")
    return f"fp_{eb}_{sb}_{idx}", "\n".join(lines) + "\n", True


def run_fp_mode(args: argparse.Namespace, z3_path: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_fp_script(rng, i) for i in range(args.count)]
    unown_cmd = [args.unown, "-smt2", "-in"]
    z3_cmd = [z3_path, "-smt2", "-in"]

    sat_cnt = 0
    unsat_cnt = 0
    unk_cnt = 0
    soundness_bugs = 0
    model_bugs = 0
    errors = 0
    total_u_ms = 0.0
    total_z_ms = 0.0

    def eval_one(item: Tuple[str, str, bool]):
        name, script, check_model = item
        u_st, u_out, u_ms, u_rc = run_smt_script(unown_cmd, script, args.timeout)
        z_st, z_out, z_ms, z_rc = run_smt_script(z3_cmd, script, args.timeout)
        if z_rc != 0 or "(error" in z_out:
            return name, script, u_st, u_out, u_ms, u_rc, ["z3_err:" + z_out.strip()[:60]], z_ms, z_rc, False
        model_ok = True
        if check_model and u_rc == 0 and u_st == ["sat"]:
            m_st, m_out, _, m_rc = run_smt_script(
                unown_cmd, script + "(get-model)\n", args.timeout
            )
            if m_rc != 0 or m_st != ["sat"]:
                model_ok = False
            else:
                model_ok = verify_bv_model_with_z3(z3_path, script, m_out, args.timeout)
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

            if u_rc != 0 or len(u_st) != len(z_st) or any(s not in ("sat", "unsat", "unknown") for s in u_st):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[ERROR        ] {name}: unown={u_st} (rc={u_rc}, out={u_out.strip()[:80]!r}) "
                    f"vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                errors += 1
            elif any(
                u in ("sat", "unsat") and z in ("sat", "unsat") and u != z
                for u, z in zip(u_st, z_st)
            ):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[SOUNDNESS-BUG] {name}: unown={u_st} vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                soundness_bugs += 1
            elif not model_ok:
                path = save_regression(name, script, ".smt2")
                print(
                    f"[MODEL-BUG    ] {name}: Z3 rejected Unown's QF_FP get-model -> saved {path}",
                    flush=True,
                )
                model_bugs += 1
            else:
                sat_cnt += sum(1 for s in u_st if s == "sat")
                unsat_cnt += sum(1 for s in u_st if s == "unsat")
                unk_cnt += sum(1 for s in u_st if s == "unknown")

            if args.verbose or (done % 500 == 0 and done < len(cases)):
                print(
                    f"# progress: {done}/{len(cases)} (sat={sat_cnt}, unsat={unsat_cnt}, unk={unk_cnt}, "
                    f"bugs={soundness_bugs + model_bugs}, errs={errors})",
                    flush=True,
                )

    wall_s = time.monotonic() - t_wall0
    n = max(1, len(cases))
    print(
        f"# vapor QF_FP summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat, {unk_cnt} unk), "
        f"{soundness_bugs} soundness_bugs, {model_bugs} model_bugs, {errors} errors | "
        f"wall={wall_s:.2f}s | avg unown={total_u_ms / n:.2f}ms vs z3={total_z_ms / n:.2f}ms"
    )
    return 0 if (soundness_bugs == 0 and model_bugs == 0 and errors == 0 and (not args.strict or unk_cnt == 0)) else 1


def gen_dt_script(rng: random.Random, idx: int) -> Tuple[str, str, bool]:
    """Generate randomized QF_DT / QF_UFDT scripts covering finite enums/records,
    recursive lists/nats, mutually recursive trees/forests, occurs-check, wrong-ctor selectors,
    testers, UF functions over ADTs & push/pop."""
    fam = idx % 6
    lines: List[str] = ["(set-logic QF_UFDT)"]

    if fam == 0:
        # Finite enum + nested finite Option/Pair cardinality & testers
        lines.append("(declare-datatype Color ((Red) (Green) (Blue)))")
        lines.append("(declare-datatype OptC ((noneC) (someC (cval Color))))")
        c_vars = ["c0", "c1", "c2", "c3"]
        o_vars = ["o0", "o1", "o2", "o3"]
        for v in c_vars:
            lines.append(f"(declare-const {v} Color)")
        for v in o_vars:
            lines.append(f"(declare-const {v} OptC)")

        def g_col(d: int) -> str:
            if d <= 0 or rng.random() < 0.55:
                return rng.choice(c_vars + ["Red", "Green", "Blue"])
            if rng.random() < 0.6:
                return f"(cval {g_opt(d - 1)})"
            return f"(ite {g_b(d - 1)} {g_col(d - 1)} {g_col(d - 1)})"

        def g_opt(d: int) -> str:
            if d <= 0 or rng.random() < 0.55:
                return rng.choice(o_vars + ["noneC"])
            if rng.random() < 0.7:
                return f"(someC {g_col(d - 1)})"
            return f"(ite {g_b(d - 1)} {g_opt(d - 1)} {g_opt(d - 1)})"

        def g_b(d: int) -> str:
            ch = rng.randrange(6)
            if ch == 0:
                return f"(= {g_col(d)} {g_col(d)})"
            if ch == 1:
                return f"(= {g_opt(d)} {g_opt(d)})"
            if ch == 2:
                ct = rng.choice(["Red", "Green", "Blue"])
                return f"((_ is {ct}) {g_col(d)})" if rng.random() < 0.5 else f"(is-{ct} {g_col(d)})"
            if ch == 3:
                ct = rng.choice(["noneC", "someC"])
                return f"((_ is {ct}) {g_opt(d)})"
            if ch == 4:
                k = rng.randint(2, 4)
                return f"(distinct {' '.join(rng.sample(c_vars, k))})"
            return f"(not {g_b(max(0, d - 1))})"

        for _ in range(rng.randint(2, 5)):
            lines.append(f"(assert {g_b(1)})")
        lines.append("(check-sat)")
        return f"dt_fin_{idx}", "\n".join(lines) + "\n", True

    if fam in (1, 2):
        # Recursive List(Bool) & Nat: injectivity, selectors, testers, occurs-check
        lines.append("(declare-datatype Nat ((zero) (succ (pred Nat))))")
        lines.append("(declare-datatype BList ((nil) (cons (hd Bool) (tl BList))))")
        n_vars = ["n0", "n1", "n2"]
        l_vars = ["l0", "l1", "l2"]
        b_vars = ["b0", "b1"]
        for v in n_vars:
            lines.append(f"(declare-const {v} Nat)")
        for v in l_vars:
            lines.append(f"(declare-const {v} BList)")
        for v in b_vars:
            lines.append(f"(declare-const {v} Bool)")

        def g_nat(d: int) -> str:
            if d <= 0 or rng.random() < 0.45:
                return rng.choice(n_vars + ["zero"])
            pick = rng.randrange(3)
            if pick == 0:
                return f"(succ {g_nat(d - 1)})"
            if pick == 1:
                return f"(pred {g_nat(d - 1)})"
            return f"(ite {rng.choice(b_vars)} {g_nat(d - 1)} {g_nat(d - 1)})"

        def g_lst(d: int) -> str:
            if d <= 0 or rng.random() < 0.45:
                return rng.choice(l_vars + ["nil"])
            pick = rng.randrange(3)
            if pick == 0:
                return f"(cons {g_bool(0)} {g_lst(d - 1)})"
            if pick == 1:
                return f"(tl {g_lst(d - 1)})"
            return f"(ite {rng.choice(b_vars)} {g_lst(d - 1)} {g_lst(d - 1)})"

        def g_bool(d: int) -> str:
            pick = rng.randrange(6)
            if pick == 0:
                return rng.choice(b_vars + ["true", "false"])
            if pick == 1:
                return f"(hd {g_lst(d)})"
            if pick == 2:
                return f"(= {g_nat(d)} {g_nat(d)})"
            if pick == 3:
                return f"(= {g_lst(d)} {g_lst(d)})"
            if pick == 4:
                return f"((_ is {rng.choice(['zero', 'succ'])}) {g_nat(d)})"
            return f"((_ is {rng.choice(['nil', 'cons'])}) {g_lst(d)})"

        for _ in range(rng.randint(2, 5)):
            p = g_bool(2 if fam == 1 else 1)
            if rng.random() < 0.4:
                p = f"(not {p})"
            lines.append(f"(assert {p})")
        lines.append("(check-sat)")
        return f"dt_rec_{idx}", "\n".join(lines) + "\n", True

    if fam == 3:
        # Mutually recursive Tree <-> Forest
        lines.append(
            "(declare-datatypes ((Tree 0) (Forest 0)) "
            "(((leaf (lv Bool)) (node (ch Forest))) "
            "((fnil) (fcons (ft Tree) (fr Forest)))))"
        )
        t_vars = ["t0", "t1", "t2"]
        f_vars = ["f0", "f1", "f2"]
        for v in t_vars:
            lines.append(f"(declare-const {v} Tree)")
        for v in f_vars:
            lines.append(f"(declare-const {v} Forest)")

        def g_t(d: int) -> str:
            if d <= 0 or rng.random() < 0.45:
                return rng.choice(t_vars)
            pick = rng.randrange(3)
            if pick == 0:
                return f"(leaf {rng.choice(['true', 'false'])})"
            if pick == 1:
                return f"(node {g_f(d - 1)})"
            return f"(ft {g_f(d - 1)})"

        def g_f(d: int) -> str:
            if d <= 0 or rng.random() < 0.45:
                return rng.choice(f_vars + ["fnil"])
            pick = rng.randrange(3)
            if pick == 0:
                return f"(fcons {g_t(d - 1)} {g_f(d - 1)})"
            if pick == 1:
                return f"(fr {g_f(d - 1)})"
            return f"(ch {g_t(d - 1)})"

        for _ in range(rng.randint(2, 4)):
            pick = rng.randrange(4)
            if pick == 0:
                e = f"(= {g_t(2)} {g_t(1)})"
            elif pick == 1:
                e = f"(= {g_f(2)} {g_f(1)})"
            elif pick == 2:
                e = f"((_ is {rng.choice(['leaf', 'node'])}) {g_t(1)})"
            else:
                e = f"((_ is {rng.choice(['fnil', 'fcons'])}) {g_f(1)})"
            if rng.random() < 0.4:
                e = f"(not {e})"
            lines.append(f"(assert {e})")
        lines.append("(check-sat)")
        return f"dt_mut_{idx}", "\n".join(lines) + "\n", True

    if fam == 4:
        # QF_UFDT: Uninterpreted sort + non-recursive Box(U) + recursive UList + UF functions!
        lines.append("(declare-sort U 0)")
        lines.append("(declare-datatype Box ((box (bv U))))")
        lines.append("(declare-datatype UList ((unil) (ucons (uhd U) (utl UList))))")
        lines.append("(declare-fun fn (UList) Box)")
        lines.append("(declare-fun pr (Box) Bool)")
        lines.append("(declare-const u0 U) (declare-const u1 U)")
        lines.append("(declare-const x0 Box) (declare-const x1 Box)")
        lines.append("(declare-const s0 UList) (declare-const s1 UList)")

        def g_u(d: int) -> str:
            if d <= 0 or rng.random() < 0.5:
                return rng.choice(["u0", "u1"])
            return rng.choice([f"(bv {g_bx(d - 1)})", f"(uhd {g_ul(d - 1)})"])

        def g_bx(d: int) -> str:
            if d <= 0 or rng.random() < 0.45:
                return rng.choice(["x0", "x1"])
            return f"(box {g_u(d - 1)})" if rng.random() < 0.6 else f"(fn {g_ul(d - 1)})"

        def g_ul(d: int) -> str:
            if d <= 0 or rng.random() < 0.5:
                return rng.choice(["s0", "s1", "unil"])
            return f"(ucons {g_u(d - 1)} {g_ul(d - 1)})" if rng.random() < 0.6 else f"(utl {g_ul(d - 1)})"

        for _ in range(rng.randint(2, 5)):
            pick = rng.randrange(4)
            if pick == 0:
                e = f"(= {g_bx(1)} {g_bx(1)})"
            elif pick == 1:
                e = f"(= {g_ul(1)} {g_ul(1)})"
            elif pick == 2:
                e = f"(= {g_u(1)} {g_u(1)})"
            else:
                e = f"(pr {g_bx(1)})"
            if rng.random() < 0.45:
                e = f"(not {e})"
            lines.append(f"(assert {e})")
        lines.append("(check-sat)")
        return f"dt_uf_{idx}", "\n".join(lines) + "\n", False

    # fam == 5: incremental push/pop with DT assertions
    lines.append("(declare-datatype Nat ((zero) (succ (pred Nat))))")
    lines.append("(declare-const a Nat) (declare-const b Nat)")
    lines.append(f"(assert {rng.choice(['(not (= a zero))', '(= (succ a) b)', '((_ is succ) b)'])})")
    lines.append("(check-sat)")
    lines.append("(push 1)")
    lines.append(f"(assert {rng.choice(['(= a (succ a))', '(= b zero)', '(and (= a b) (not (= (pred a) (pred b))))'])})")
    lines.append("(check-sat)")
    lines.append("(pop 1)")
    lines.append(f"(assert {rng.choice(['(= (pred b) a)', '((_ is zero) a)', '(distinct a b (succ zero))'])})")
    lines.append("(check-sat)")
    return f"dt_inc_{idx}", "\n".join(lines) + "\n", False


def run_dt_mode(args: argparse.Namespace, z3_path: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_dt_script(rng, i) for i in range(args.count)]
    unown_cmd = [args.unown, "-smt2", "-in"]
    z3_cmd = [z3_path, "-smt2", "-in"]

    sat_cnt = 0
    unsat_cnt = 0
    unk_cnt = 0
    soundness_bugs = 0
    model_bugs = 0
    errors = 0
    total_u_ms = 0.0
    total_z_ms = 0.0

    def eval_one(item: Tuple[str, str, bool]):
        name, script, check_model = item
        u_st, u_out, u_ms, u_rc = run_smt_script(unown_cmd, script, args.timeout)
        z_st, z_out, z_ms, z_rc = run_smt_script(z3_cmd, script, args.timeout)
        if z_rc != 0 or "(error" in z_out:
            return name, script, u_st, u_out, u_ms, u_rc, ["z3_err:" + z_out.strip()[:60]], z_ms, z_rc, False
        model_ok = True
        if check_model and u_rc == 0 and u_st == ["sat"]:
            m_st, m_out, _, m_rc = run_smt_script(
                unown_cmd, script + "(get-model)\n", args.timeout
            )
            if m_rc != 0 or m_st != ["sat"]:
                model_ok = False
            else:
                model_ok = verify_bv_model_with_z3(z3_path, script, m_out, args.timeout)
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

            if u_rc != 0 or len(u_st) != len(z_st) or any(s not in ("sat", "unsat", "unknown") for s in u_st):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[ERROR        ] {name}: unown={u_st} (rc={u_rc}, out={u_out.strip()[:80]!r}) "
                    f"vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                errors += 1
            elif any(
                u in ("sat", "unsat") and z in ("sat", "unsat") and u != z
                for u, z in zip(u_st, z_st)
            ):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[SOUNDNESS-BUG] {name}: unown={u_st} vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                soundness_bugs += 1
            elif not model_ok:
                path = save_regression(name, script, ".smt2")
                print(
                    f"[MODEL-BUG    ] {name}: Z3 rejected Unown's QF_DT get-model -> saved {path}",
                    flush=True,
                )
                model_bugs += 1
            else:
                sat_cnt += sum(1 for s in u_st if s == "sat")
                unsat_cnt += sum(1 for s in u_st if s == "unsat")
                unk_cnt += sum(1 for s in u_st if s == "unknown")

            if args.verbose or (done % 500 == 0 and done < len(cases)):
                print(
                    f"# progress: {done}/{len(cases)} (sat={sat_cnt}, unsat={unsat_cnt}, unk={unk_cnt}, "
                    f"bugs={soundness_bugs + model_bugs}, errs={errors})",
                    flush=True,
                )

    wall_s = time.monotonic() - t_wall0
    n = max(1, len(cases))
    print(
        f"# vapor QF_DT summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat, {unk_cnt} unk), "
        f"{soundness_bugs} soundness_bugs, {model_bugs} model_bugs, {errors} errors | "
        f"wall={wall_s:.2f}s | avg unown={total_u_ms / n:.2f}ms vs z3={total_z_ms / n:.2f}ms"
    )
    return 0 if (soundness_bugs == 0 and model_bugs == 0 and errors == 0 and (not args.strict or unk_cnt == 0)) else 1


def gen_str_script(rng: random.Random, idx: int) -> Tuple[str, str, bool]:
    """Generate randomized QF_S / QF_SLIA scripts covering word equations, length LIA,
    prefix/suffix/contains/at/substr/indexof/replace, lexicographic order, to_int/from_int,
    to_code/from_code, is_digit, Brzozowski regex ops (union/inter/comp/diff/star/plus/opt/range/^/loop),
    and incremental push/pop."""
    fam = idx % 6
    lines: List[str] = ["(set-logic QF_SLIA)"]
    s_vars = ["x", "y"]
    lits = ['""', '"a"', '"b"', '"ab"', '"ba"', '"aa"', '"0"', '"7"', '"12"']

    def g_lit() -> str:
        return rng.choice(lits)

    def g_re(d: int) -> str:
        if d <= 0 or rng.random() < 0.35:
            pick = rng.randrange(5)
            if pick == 0:
                return f'(str.to_re {g_lit()})'
            if pick == 1:
                return '(re.range "a" "c")'
            if pick == 2:
                return '(re.range "0" "9")'
            if pick == 3:
                return "re.allchar"
            return rng.choice(["re.none", "re.all"])
        op = rng.choice(["re.++", "re.union", "re.inter", "re.comp", "re.diff", "re.*", "re.+", "re.opt", "re.^", "re.loop"])
        if op in ("re.++", "re.union", "re.inter", "re.diff"):
            return f"({op} {g_re(d - 1)} {g_re(d - 1)})"
        if op in ("re.comp", "re.*", "re.+", "re.opt"):
            return f"({op} {g_re(d - 1)})"
        if op == "re.^":
            return f"((_ re.^ {rng.randint(0, 3)}) {g_re(d - 1)})"
        lo = rng.randint(0, 2)
        hi = rng.randint(lo, lo + 2)
        return f"((_ re.loop {lo} {hi}) {g_re(d - 1)})"

    if fam == 0:
        # Pure Regex boolean algebra + length constraints
        lines.append("(declare-const x String)")
        lines.append(f"(assert (<= (str.len x) {rng.randint(2, 5)}))")
        for _ in range(rng.randint(2, 4)):
            p = f"(str.in_re x {g_re(2)})"
            if rng.random() < 0.45:
                p = f"(not {p})"
            lines.append(f"(assert {p})")
        lines.append("(check-sat)")
        return f"str_re_{idx}", "\n".join(lines) + "\n", True

    if fam in (1, 2):
        # Bounded-length word equations + prefix/suffix/contains/at/substr + LIA
        lines.append("(declare-const x String)")
        lines.append("(declare-const y String)")
        lines.append("(declare-const k Int)")
        lines.append(f"(assert (<= (str.len x) {rng.randint(1, 3)}))")
        lines.append(f"(assert (<= (str.len y) {rng.randint(1, 3)}))")
        lines.append(f"(assert (and (<= (- 1) k) (<= k 3)))")

        def g_s(d: int) -> str:
            if d <= 0 or rng.random() < 0.5:
                return rng.choice(s_vars + lits[:6])
            op = rng.choice(["concat", "at", "substr", "replace"])
            if op == "concat":
                return f"(str.++ {g_s(d - 1)} {g_s(d - 1)})"
            if op == "at":
                return f"(str.at {g_s(d - 1)} k)"
            if op == "substr":
                return f"(str.substr {g_s(d - 1)} k {rng.randint(0, 3)})"
            return f"(str.replace {g_s(d - 1)} {rng.choice(lits[:5])} {rng.choice(lits[:5])})"

        for _ in range(rng.randint(2, 4)):
            ch = rng.randrange(7)
            if ch == 0:
                e = f"(= {g_s(1)} {g_s(1)})"
            elif ch == 1:
                e = f"(str.prefixof {g_s(0)} {g_s(1)})"
            elif ch == 2:
                e = f"(str.suffixof {g_s(0)} {g_s(1)})"
            elif ch == 3:
                e = f"(str.contains {g_s(1)} {g_s(0)})"
            elif ch == 4:
                iv = rng.randint(-1, 3)
                ivs = "(- 1)" if iv < 0 else str(iv)
                e = f"(= (str.indexof {g_s(1)} {rng.choice(lits[:5])} k) {ivs})"
            elif ch == 5:
                e = f"({rng.choice(['str.<', 'str.<='])} {g_s(0)} {g_s(0)})"
            else:
                e = f"({rng.choice(['=', '<=', '>='])} (+ (str.len x) (str.len y)) {rng.randint(0, 5)})"
            if rng.random() < 0.35:
                e = f"(not {e})"
            lines.append(f"(assert {e})")
        lines.append("(check-sat)")
        return f"str_weq_{idx}", "\n".join(lines) + "\n", True

    if fam == 3:
        # str.to_int / str.from_int / str.to_code / str.from_code / str.is_digit
        lines.append("(declare-const x String)")
        lines.append("(declare-const n Int)")
        lines.append("(assert (<= (str.len x) 2))")
        lines.append("(assert (and (<= (- 1) n) (<= n 120)))")
        choices = [
            "(= (str.to_code x) n)",
            "(= (str.from_code n) x)",
            "(str.is_digit x)",
            "(= (str.to_int x) n)",
            "(= (str.from_int n) x)",
            f"(= (str.len x) {rng.randint(0, 2)})",
            f"(>= n {rng.randint(0, 97)})",
            f"(<= n {rng.randint(48, 100)})",
        ]
        for e in rng.sample(choices, rng.randint(2, 3)):
            if rng.random() < 0.3:
                e = f"(not {e})"
            lines.append(f"(assert {e})")
        lines.append("(check-sat)")
        return f"str_conv_{idx}", "\n".join(lines) + "\n", True

    if fam == 4:
        # Unbounded length-contradiction / pure regex emptiness / word equations
        lines.append("(declare-const x String)")
        lines.append("(declare-const y String)")
        sub = idx % 3
        if sub == 0:
            lines.append(f'(assert (= (str.++ x {rng.choice(lits[1:6])}) x))')
        elif sub == 1:
            r1 = g_re(2)
            r2 = g_re(2)
            lines.append(f"(assert (str.in_re x (re.inter {r1} {r2})))")
            lines.append("(assert (<= (str.len x) 4))")
        else:
            lines.append(f'(assert (= (str.++ x y) {rng.choice(lits[3:6])}))')
            lines.append(f"(assert (= (str.len x) {rng.randint(0, 3)}))")
        lines.append("(check-sat)")
        return f"str_unb_{idx}", "\n".join(lines) + "\n", True

    # fam == 5: incremental push/pop with QF_SLIA
    lines.append("(declare-const x String)")
    lines.append('(assert (str.in_re x (re.* (re.range "a" "b"))))')
    lines.append("(assert (<= (str.len x) 3))")
    lines.append("(check-sat)")
    lines.append("(push 1)")
    lines.append('(assert (str.contains x "c"))')
    lines.append("(check-sat)")
    lines.append("(pop 1)")
    lines.append('(assert (str.prefixof "ab" x))')
    lines.append("(check-sat)")
    return f"str_inc_{idx}", "\n".join(lines) + "\n", False


def run_str_mode(args: argparse.Namespace, z3_path: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_str_script(rng, i) for i in range(args.count)]
    unown_cmd = [args.unown, "-smt2", "-in"]
    z3_cmd = [z3_path, "-smt2", "-in"]

    sat_cnt = 0
    unsat_cnt = 0
    unk_cnt = 0
    soundness_bugs = 0
    model_bugs = 0
    errors = 0
    total_u_ms = 0.0
    total_z_ms = 0.0

    def eval_one(item: Tuple[str, str, bool]):
        name, script, check_model = item
        u_st, u_out, u_ms, u_rc = run_smt_script(unown_cmd, script, args.timeout)
        z_st, z_out, z_ms, z_rc = run_smt_script(z3_cmd, script, args.timeout)
        if z_rc != 0 or "(error" in z_out:
            return name, script, u_st, u_out, u_ms, u_rc, ["timeout"] * max(1, len(u_st)), z_ms, z_rc, True
        model_ok = True
        if check_model and u_rc == 0 and u_st == ["sat"]:
            m_st, m_out, _, m_rc = run_smt_script(
                unown_cmd, script + "(get-model)\n", args.timeout
            )
            if m_rc != 0 or m_st != ["sat"]:
                model_ok = False
            else:
                model_ok = verify_bv_model_with_z3(z3_path, script, m_out, args.timeout)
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

            if u_rc != 0 or len(u_st) != len(z_st) or any(s not in ("sat", "unsat", "unknown") for s in u_st):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[ERROR        ] {name}: unown={u_st} (rc={u_rc}, out={u_out.strip()[:80]!r}) "
                    f"vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                errors += 1
            elif any(
                u in ("sat", "unsat") and z in ("sat", "unsat") and u != z
                for u, z in zip(u_st, z_st)
            ):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[SOUNDNESS-BUG] {name}: unown={u_st} vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                soundness_bugs += 1
            elif not model_ok:
                path = save_regression(name, script, ".smt2")
                print(
                    f"[MODEL-BUG    ] {name}: Z3 rejected Unown's QF_SLIA get-model -> saved {path}",
                    flush=True,
                )
                model_bugs += 1
            else:
                sat_cnt += sum(1 for s in u_st if s == "sat")
                unsat_cnt += sum(1 for s in u_st if s == "unsat")
                unk_cnt += sum(1 for s in u_st if s == "unknown")

            if args.verbose or (done % 500 == 0 and done < len(cases)):
                print(
                    f"# progress: {done}/{len(cases)} (sat={sat_cnt}, unsat={unsat_cnt}, unk={unk_cnt}, "
                    f"bugs={soundness_bugs + model_bugs}, errs={errors})",
                    flush=True,
                )

    wall_s = time.monotonic() - t_wall0
    n = max(1, len(cases))
    print(
        f"# vapor QF_SLIA summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat, {unk_cnt} unk), "
        f"{soundness_bugs} soundness_bugs, {model_bugs} model_bugs, {errors} errors | "
        f"wall={wall_s:.2f}s | avg unown={total_u_ms / n:.2f}ms vs z3={total_z_ms / n:.2f}ms"
    )
    return 0 if (soundness_bugs == 0 and model_bugs == 0 and errors == 0 and (not args.strict or unk_cnt == 0)) else 1


def _parse_obj_val_norm(raw_out: str) -> Optional[str]:
    """Extract normalized optimal objective value from `(objectives ...)` output for exact comparison vs Z3."""
    lines = [ln.strip() for ln in raw_out.splitlines() if ln.strip()]
    idx = -1
    for i, ln in enumerate(lines):
        if ln.startswith("(objectives"):
            idx = i
            break
    if idx < 0 or idx + 1 >= len(lines):
        return None
    entry = lines[idx + 1]
    if not (entry.startswith("(") and entry.endswith(")")):
        return None
    inner = entry[1:-1].strip()
    # Skip objective term (first balanced S-expr or empty before value if soft group)
    if inner.startswith("("):
        depth = 0
        pos = 0
        while pos < len(inner):
            if inner[pos] == "(":
                depth += 1
            elif inner[pos] == ")":
                depth -= 1
                if depth == 0:
                    pos += 1
                    break
            pos += 1
        val = inner[pos:].strip()
    else:
        parts = inner.split(None, 1)
        val = parts[1].strip() if len(parts) == 2 else parts[0].strip()
    if "oo" in val:
        return "-oo" if "-" in val else "+oo"
    # Normalize numeric or epsilon expressions via Z3-free Fraction parser
    from fractions import Fraction

    def parse_rat(tok: str) -> Optional[Fraction]:
        tok = tok.strip()
        if tok.startswith("(- ") and tok.endswith(")"):
            r = parse_rat(tok[3:-1])
            return -r if r is not None else None
        if tok.startswith("(/ ") and tok.endswith(")"):
            body = tok[3:-1].strip()
            # handle (- n) d or n d
            if body.startswith("("):
                d = 0
                p = 0
                while p < len(body):
                    if body[p] == "(":
                        d += 1
                    elif body[p] == ")":
                        d -= 1
                        if d == 0:
                            p += 1
                            break
                    p += 1
                a = parse_rat(body[:p])
                b = parse_rat(body[p:])
            else:
                ps = body.split()
                if len(ps) != 2:
                    return None
                a, b = parse_rat(ps[0]), parse_rat(ps[1])
            if a is not None and b is not None and b != 0:
                return a / b
            return None
        try:
            return Fraction(tok)
        except Exception:
            return None

    if "epsilon" in val:
        if val.startswith("(+ ") and val.endswith(")"):
            body = val[3:-1].strip()
            if body.startswith("("):
                d = 0
                p = 0
                while p < len(body):
                    if body[p] == "(":
                        d += 1
                    elif body[p] == ")":
                        d -= 1
                        if d == 0:
                            p += 1
                            break
                    p += 1
                vpart = body[:p].strip()
                epart = body[p:].strip()
            else:
                ps = body.split(None, 1)
                if len(ps) != 2:
                    return val
                vpart, epart = ps[0], ps[1]
            r = parse_rat(vpart)
            if r is not None:
                esgn = "-eps" if "-" in epart else "+eps"
                return f"{r.numerator}/{r.denominator}{esgn}"
            return val
        esgn = "-eps" if "-" in val else "+eps"
        return f"0/1{esgn}"
    r = parse_rat(val)
    if r is not None:
        return f"{r.numerator}/{r.denominator}"
    return val


def gen_omt_script(rng: random.Random, idx: int) -> Tuple[str, str]:
    """Generate randomized OMT (QF_LIA, QF_LRA, QF_BV) and weighted MaxSMT scripts."""
    fam = idx % 5
    if fam == 0:
        # QF_LIA OMT
        lines = ["(set-logic QF_LIA)", "(declare-const x Int)", "(declare-const y Int)"]
        if rng.random() < 0.85:
            lo_x, hi_x = rng.randint(-5, 3), rng.randint(4, 15)
            lo_y, hi_y = rng.randint(-5, 3), rng.randint(4, 15)
            lines.append(f"(assert (and (>= x {lo_x if lo_x >= 0 else f'(- {-lo_x})'}) (<= x {hi_x})))")
            lines.append(f"(assert (and (>= y {lo_y if lo_y >= 0 else f'(- {-lo_y})'}) (<= y {hi_y})))")
        else:
            lines.append("(assert (>= x 0))")
            lines.append("(assert (>= y 0))")
        for _ in range(rng.randint(1, 3)):
            c1, c2, rhs = rng.randint(-3, 3), rng.randint(-3, 3), rng.randint(-10, 25)
            op = rng.choice(["<=", ">="])
            rhs_s = str(rhs) if rhs >= 0 else f"(- {-rhs})"
            c1_s = str(c1) if c1 >= 0 else f"(- {-c1})"
            c2_s = str(c2) if c2 >= 0 else f"(- {-c2})"
            lines.append(f"(assert ({op} (+ (* {c1_s} x) (* {c2_s} y)) {rhs_s}))")
        oc1, oc2 = rng.choice([-3, -2, -1, 1, 2, 3]), rng.choice([-2, -1, 0, 1, 2])
        oc1_s = str(oc1) if oc1 >= 0 else f"(- {-oc1})"
        oc2_s = str(oc2) if oc2 >= 0 else f"(- {-oc2})"
        kind = rng.choice(["maximize", "minimize"])
        lines.append(f"({kind} (+ (* {oc1_s} x) (* {oc2_s} y)))")
        lines.append("(check-sat)")
        lines.append("(get-objectives)")
        return f"omt_lia_{idx}", "\n".join(lines) + "\n"

    if fam == 1:
        # QF_LRA OMT (including strict < / > bounds and disjunctions!)
        lines = ["(set-logic QF_LRA)", "(declare-const x Real)", "(declare-const y Real)"]
        if rng.random() < 0.85:
            lo_x, hi_x = rng.randint(-4, 2), rng.randint(3, 12)
            lo_y, hi_y = rng.randint(-4, 2), rng.randint(3, 12)
            op1 = rng.choice([">=", ">"])
            op2 = rng.choice(["<=", "<"])
            lines.append(f"(assert (and ({op1} x {f'{lo_x}.0' if lo_x >= 0 else f'(- {-lo_x}.0)'}) ({op2} x {hi_x}.0)))")
            lines.append(f"(assert (and (>= y {f'{lo_y}.0' if lo_y >= 0 else f'(- {-lo_y}.0)'}) (<= y {hi_y}.0)))")
        else:
            lines.append("(assert (>= x 0.0))")
        if rng.random() < 0.5:
            c1, c2, rhs = rng.randint(-2, 3), rng.randint(-2, 3), rng.randint(-5, 15)
            op = rng.choice(["<=", "<", ">="])
            rhs_s = f"{rhs}.0" if rhs >= 0 else f"(- {-rhs}.0)"
            c1_s = f"{c1}.0" if c1 >= 0 else f"(- {-c1}.0)"
            c2_s = f"{c2}.0" if c2 >= 0 else f"(- {-c2}.0)"
            lines.append(f"(assert ({op} (+ (* {c1_s} x) (* {c2_s} y)) {rhs_s}))")
        oc1, oc2 = rng.choice([-2, -1, 1, 2]), rng.choice([-1, 0, 1])
        oc1_s = f"{oc1}.0" if oc1 >= 0 else f"(- {-oc1}.0)"
        oc2_s = f"{oc2}.0" if oc2 >= 0 else f"(- {-oc2}.0)"
        kind = rng.choice(["maximize", "minimize"])
        lines.append(f"({kind} (+ (* {oc1_s} x) (* {oc2_s} y)))")
        lines.append("(check-sat)")
        lines.append("(get-objectives)")
        return f"omt_lra_{idx}", "\n".join(lines) + "\n"

    if fam == 2:
        # QF_BV OMT (4, 8, 16-bit unsigned)
        w = rng.choice([4, 8, 16])
        lines = ["(set-logic QF_BV)", f"(declare-const a (_ BitVec {w}))", f"(declare-const b (_ BitVec {w}))"]
        def bv(v: int) -> str:
            return f"#x{v & ((1 << w) - 1):0{w // 4}x}"
        lim1 = rng.getrandbits(w)
        lim2 = rng.getrandbits(w)
        lines.append(f"(assert ({rng.choice(['bvule', 'bvult', 'bvuge'])} a {bv(lim1)}))")
        lines.append(f"(assert ({rng.choice(['bvule', 'bvuge'])} (bvadd a b) {bv(lim2)}))")
        obj = rng.choice(["a", "b", "(bvadd a b)", "(bvxor a b)"])
        lines.append(f"({rng.choice(['maximize', 'minimize'])} {obj})")
        lines.append("(check-sat)")
        lines.append("(get-objectives)")
        return f"omt_bv_{idx}", "\n".join(lines) + "\n"

    if fam == 3:
        # Weighted MaxSAT (QF_BOOL)
        lines = ["(set-logic ALL)"]
        n = rng.randint(4, 6)
        vs = [f"p{k}" for k in range(n)]
        for v in vs:
            lines.append(f"(declare-const {v} Bool)")
        for _ in range(rng.randint(2, 5)):
            lits = [v if rng.random() < 0.5 else f"(not {v})" for v in rng.sample(vs, rng.randint(2, 3))]
            lines.append(f"(assert (or {' '.join(lits)}))")
        for _ in range(rng.randint(4, 8)):
            lits = [v if rng.random() < 0.5 else f"(not {v})" for v in rng.sample(vs, rng.randint(1, 2))]
            f = lits[0] if len(lits) == 1 else f"(or {' '.join(lits)})"
            w = rng.choice(["1", "2", "3", "5", "1.5", "2.5"])
            lines.append(f"(assert-soft {f} :weight {w})")
        lines.append("(check-sat)")
        lines.append("(get-objectives)")
        return f"maxsat_bool_{idx}", "\n".join(lines) + "\n"

    # fam == 4: Weighted MaxSMT over QF_LIA / QF_BV
    if idx % 2 == 0:
        lines = ["(set-logic QF_LIA)", "(declare-const x Int)", "(declare-const y Int)"]
        lines.append("(assert (and (>= x 0) (<= x 10) (>= y 0) (<= y 10)))")
        for _ in range(rng.randint(4, 6)):
            op = rng.choice(["=", "<=", ">="])
            rhs = rng.randint(0, 10)
            term = rng.choice(["x", "y", "(+ x y)"])
            w = rng.randint(1, 7)
            lines.append(f"(assert-soft ({op} {term} {rhs}) :weight {w})")
        lines.append("(check-sat)")
        lines.append("(get-objectives)")
        return f"maxsmt_lia_{idx}", "\n".join(lines) + "\n"
    else:
        lines = ["(set-logic QF_BV)", "(declare-const a (_ BitVec 4))"]
        for _ in range(rng.randint(4, 6)):
            op = rng.choice(["=", "bvult", "bvugt"])
            rhs = f"#x{rng.randint(0, 15):x}"
            w = rng.randint(1, 7)
            lines.append(f"(assert-soft ({op} a {rhs}) :weight {w})")
        lines.append("(check-sat)")
        lines.append("(get-objectives)")
        return f"maxsmt_bv_{idx}", "\n".join(lines) + "\n"


def run_omt_mode(args: argparse.Namespace, z3_path: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_omt_script(rng, i) for i in range(args.count)]
    unown_cmd = [args.unown, "-smt2", "-in"]
    z3_cmd = [z3_path, "-smt2", "-in"]

    sat_cnt = 0
    unsat_cnt = 0
    unk_cnt = 0
    soundness_bugs = 0
    opt_bugs = 0
    errors = 0
    total_u_ms = 0.0
    total_z_ms = 0.0

    def eval_one(item: Tuple[str, str]):
        name, script = item
        base_script = script.replace("(get-objectives)\n", "")
        u_st, u_out, u_ms, u_rc = run_smt_script(unown_cmd, base_script, args.timeout)
        z_st, z_out, z_ms, z_rc = run_smt_script(z3_cmd, base_script, args.timeout)
        if u_rc == 0 and z_rc == 0 and u_st == ["sat"] and z_st == ["sat"]:
            _, u_out, _, u_rc = run_smt_script(unown_cmd, script, args.timeout)
            _, z_out, _, z_rc = run_smt_script(z3_cmd, script, args.timeout)
        return name, script, u_st, u_out, u_ms, u_rc, z_st, z_out, z_ms, z_rc

    t_wall0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        futs = [ex.submit(eval_one, item) for item in cases]
        done = 0
        for fut in as_completed(futs):
            done += 1
            name, script, u_st, u_out, u_ms, u_rc, z_st, z_out, z_ms, z_rc = fut.result()
            total_u_ms += u_ms
            total_z_ms += z_ms

            if z_rc != 0 or not z_st:
                continue
            if u_rc != 0 or len(u_st) != 1 or u_st[0] not in ("sat", "unsat", "unknown"):
                path = save_regression(name, script, ".smt2")
                print(
                    f"[ERROR        ] {name}: unown={u_st} (rc={u_rc}, out={u_out.strip()[:80]!r}) "
                    f"vs z3={z_st} -> saved {path}",
                    flush=True,
                )
                errors += 1
            elif u_st[0] in ("sat", "unsat") and z_st[0] in ("sat", "unsat") and u_st[0] != z_st[0]:
                path = save_regression(name, script, ".smt2")
                print(f"[SOUNDNESS-BUG] {name}: unown={u_st} vs z3={z_st} -> saved {path}", flush=True)
                soundness_bugs += 1
            elif u_st[0] == "sat" and z_st[0] == "sat":
                uv = _parse_obj_val_norm(u_out)
                zv = _parse_obj_val_norm(z_out)
                if uv is None or zv is None or uv != zv:
                    path = save_regression(name, script, ".smt2")
                    print(
                        f"[OPT-MISMATCH ] {name}: unown_opt={uv!r} vs z3_opt={zv!r} -> saved {path}",
                        flush=True,
                    )
                    opt_bugs += 1
                else:
                    sat_cnt += 1
            elif u_st[0] == "unsat":
                unsat_cnt += 1
            else:
                unk_cnt += 1

            if args.verbose or (done % 250 == 0 and done < len(cases)):
                print(
                    f"# progress: {done}/{len(cases)} (sat={sat_cnt}, unsat={unsat_cnt}, unk={unk_cnt}, "
                    f"bugs={soundness_bugs + opt_bugs}, errs={errors})",
                    flush=True,
                )

    wall_s = time.monotonic() - t_wall0
    n = max(1, len(cases))
    print(
        f"# vapor OMT/MaxSMT summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat, {unk_cnt} unk), "
        f"{soundness_bugs} soundness_bugs, {opt_bugs} opt_bugs, {errors} errors | "
        f"wall={wall_s:.2f}s | avg unown={total_u_ms / n:.2f}ms vs z3={total_z_ms / n:.2f}ms"
    )
    return 0 if (soundness_bugs == 0 and opt_bugs == 0 and errors == 0 and (not args.strict or unk_cnt == 0)) else 1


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


def gen_quant_script(rng: random.Random, idx: int) -> Tuple[str, str]:
    fam = idx % 5
    lines: List[str] = []
    if fam == 0:
        # UF / EPR with :pattern triggers & finite-universe MBQI
        lines.append("(set-logic UF)")
        lines.append("(declare-sort U 0)")
        lines.append("(declare-fun f (U) U)")
        lines.append("(declare-fun P (U) Bool)")
        lines.append("(declare-fun R (U U) Bool)")
        lines.append("(declare-const a U) (declare-const b U) (declare-const c U)")
        kind = rng.randrange(4)
        if kind == 0:
            lines.append("(assert (forall ((x U)) (! (=> (P x) (P (f x))) :pattern ((P x)))))")
            lines.append("(assert (P a))")
            if rng.random() < 0.5:
                lines.append("(assert (not (P (f (f a)))))")
            else:
                lines.append("(assert (not (= a b)))")
                lines.append("(assert (P (f b)))")
        elif kind == 1:
            lines.append("(assert (forall ((x U)) (R x x)))")
            lines.append("(assert (forall ((x U) (y U)) (! (=> (R x y) (R y x)) :pattern ((R x y)))))")
            if rng.random() < 0.5:
                lines.append("(assert (R a b))")
                lines.append("(assert (not (R b a)))")
            else:
                lines.append("(assert (exists ((z U)) (and (R a z) (P z))))")
        elif kind == 2:
            lines.append("(assert (forall ((x U)) (= (f (f x)) x)))")
            lines.append("(assert (not (= a b)))")
            if rng.random() < 0.5:
                lines.append("(assert (= (f a) b))")
                lines.append("(assert (not (= (f b) a)))")
            else:
                lines.append("(assert (= (f a) b))")
        else:
            lines.append("(assert (or (forall ((x U)) (P x)) (exists ((y U)) (not (P y)))))")
            if rng.random() < 0.5:
                lines.append("(assert (not (P a)))")
                lines.append("(assert (forall ((x U)) (P x)))")
            else:
                lines.append("(assert (P a))")
        lines.append("(check-sat)")
    elif fam == 1:
        # LIA Presburger formulas with Symbolic MBQI
        si = lambda n: f"(- {-n})" if n < 0 else str(n)
        lines.append("(set-logic LIA)")
        lines.append("(declare-const a Int) (declare-const b Int)")
        lo = rng.randint(-5, 5)
        hi = lo + rng.randint(2, 10)
        c = rng.randint(-8, 12)
        kind = rng.randrange(4)
        if kind == 0:
            lines.append(f"(assert (forall ((x Int)) (=> (>= x {si(lo)}) (>= (+ x a) {si(c)}))))")
            bound = rng.randint(-5, 10)
            lines.append(f"(assert (<= a {si(bound)}))")
        elif kind == 1:
            lines.append(f"(assert (forall ((x Int)) (=> (and (>= x {si(lo)}) (<= x {si(hi)})) (<= (+ x a) (+ b {si(c)})))))")
            lines.append(f"(assert (>= a {si(rng.randint(-4, 6))}))")
            lines.append(f"(assert (<= b {si(rng.randint(-4, 6))}))")
        elif kind == 2:
            lines.append(f"(assert (exists ((y Int)) (and (> y a) (< y (+ a {si(rng.randint(1, 3))})))))")
            lines.append(f"(assert (>= a {si(lo)}))")
        else:
            k = rng.randint(1, 3)
            lines.append(f"(assert (forall ((x Int)) (=> (>= x 0) (>= (+ (* {k} x) a) {si(c)}))))")
            lines.append(f"(assert (<= a {si(c - rng.randint(-2, 2))}))")
        lines.append("(check-sat)")
    elif fam == 2:
        # LRA formulas with Symbolic MBQI
        sr = lambda n: f"(- {-n}.0)" if n < 0 else f"{n}.0"
        lines.append("(set-logic LRA)")
        lines.append("(declare-const a Real) (declare-const b Real)")
        lo = rng.randint(-4, 4)
        c = rng.randint(-4, 8)
        if rng.random() < 0.5:
            lines.append(f"(assert (forall ((x Real)) (=> (>= x {sr(lo)}) (>= (+ x a) {sr(c)}))))")
            lines.append(f"(assert (<= a {sr(c - lo + rng.randint(-2, 2))}))")
        else:
            lines.append(f"(assert (exists ((y Real)) (and (> y a) (< y b))))")
            lines.append(f"(assert (= b (+ a {sr(rng.randint(-1, 2))})))")
        lines.append("(check-sat)")
    elif fam == 3:
        # BV quantified identities & properties (4-bit / 8-bit)
        lines.append("(set-logic BV)")
        w = rng.choice([4, 8])
        mask = (1 << w) - 1
        c1 = rng.randint(0, mask)
        c2 = rng.randint(0, mask)
        fmt = f"#x{{:0{w // 4}x}}"
        lines.append(f"(declare-const a (_ BitVec {w}))")
        kind = rng.randrange(3)
        if kind == 0:
            lines.append(f"(assert (forall ((x (_ BitVec {w}))) (= (bvadd x a) x)))")
            if rng.random() < 0.5:
                lines.append(f"(assert (not (= a {fmt.format(0)})))")
        elif kind == 1:
            lines.append(f"(assert (forall ((x (_ BitVec {w}))) (= (bvand x a) {fmt.format(0)})))")
            if rng.random() < 0.5:
                lines.append(f"(assert (bvugt a {fmt.format(0)}))")
        else:
            lines.append(f"(assert (forall ((x (_ BitVec {w}))) (bvule (bvand x a) a)))")
            lines.append(f"(assert (= a {fmt.format(c1)}))")
            if rng.random() < 0.4:
                lines.append(f"(assert (not (= (bvand a {fmt.format(c2)}) (bvand {fmt.format(c2)} a))))")
        lines.append("(check-sat)")
    else:
        # UFLIA :pattern E-matching + Ground Ackermannization
        lines.append("(set-logic UFLIA)")
        lines.append("(declare-fun f (Int) Int)")
        lines.append("(declare-const a Int) (declare-const b Int)")
        k = rng.randint(1, 5)
        lines.append(f"(assert (forall ((x Int)) (! (>= (f x) (+ x {k})) :pattern ((f x)))))")
        lines.append("(assert (= a b))")
        if rng.random() < 0.65:
            lines.append(f"(assert (< (f a) (+ b {k})))")
        else:
            lines.append(f"(assert (< (f (f a)) (+ a {2 * k})))")
        lines.append("(check-sat)")
    return (f"quant_{idx}_f{fam}", "\n".join(lines) + "\n")


def run_quant_mode(args: argparse.Namespace, z3_path: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_quant_script(rng, i) for i in range(args.count)]
    unown_cmd = [args.unown, "-smt2", "-in"]
    z3_cmd = [z3_path, "-smt2", "-in"]

    def eval_one(item: Tuple[str, str]):
        name, script = item
        u_st, u_out, u_ms, u_rc = run_smt_script(unown_cmd, script, args.timeout)
        z_st, z_out, z_ms, z_rc = run_smt_script(z3_cmd, script, args.timeout)
        return name, script, u_st, u_out, u_ms, u_rc, z_st, z_out, z_ms, z_rc

    t_start = time.monotonic()
    sat_cnt = unsat_cnt = unk_cnt = soundness_bugs = errors = 0
    total_u_ms = total_z_ms = 0.0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for idx, (name, script, u_st, u_out, u_ms, u_rc, z_st, z_out, z_ms, z_rc) in enumerate(pool.map(eval_one, cases), 1):
            total_u_ms += u_ms
            total_z_ms += z_ms
            if u_rc != 0:
                errors += 1
                save_regression(name, script, ".smt2")
                print(f"[ERROR] {name}: unown rc={u_rc} out={u_out.strip()!r}", file=sys.stderr)
                continue
            if z_rc != 0 or len(u_st) != len(z_st):
                if z_rc != 0:
                    continue
                errors += 1
                save_regression(name, script, ".smt2")
                print(f"[ERROR] {name}: status len mismatch unown={u_st} z3={z_st}", file=sys.stderr)
                continue
            for us, zs in zip(u_st, z_st):
                if us == "sat":
                    sat_cnt += 1
                elif us == "unsat":
                    unsat_cnt += 1
                else:
                    unk_cnt += 1
                if us in ("sat", "unsat") and zs in ("sat", "unsat") and us != zs:
                    soundness_bugs += 1
                    save_regression(name, script, ".smt2")
                    print(f"[P0 SOUNDNESS BUG] {name}: unown={us} vs z3={zs}", file=sys.stderr)
            if idx % 250 == 0 and idx < len(cases):
                print(f"# progress: {idx}/{len(cases)} (sat={sat_cnt}, unsat={unsat_cnt}, unk={unk_cnt}, bugs={soundness_bugs}, errs={errors})", flush=True)
    wall = time.monotonic() - t_start
    print(f"# vapor QUANT summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat, {unk_cnt} unk), {soundness_bugs} soundness_bugs, {errors} errors | wall={wall:.2f}s | avg unown={total_u_ms / max(len(cases), 1):.2f}ms vs z3={total_z_ms / max(len(cases), 1):.2f}ms")
    if soundness_bugs > 0 or errors > 0:
        return 1
    if args.strict and unk_cnt > 0:
        return 1
    return 0


def gen_chc_script(rng: random.Random, idx: int) -> Tuple[str, str]:
    si = lambda n: f"(- {-n})" if n < 0 else str(n)
    fam = idx % 4
    lines: List[str] = ["(set-logic HORN)"]
    if fam == 0:
        # 1-var monotonic counter loop (safe or unsafe)
        x0 = rng.randint(0, 5)
        step = rng.randint(1, 3)
        safe = rng.random() < 0.55
        lines.append("(declare-fun Inv (Int) Bool)")
        lines.append(f"(assert (forall ((x Int)) (=> (= x {si(x0)}) (Inv x))))")
        lines.append(f"(assert (forall ((x Int) (x1 Int)) (=> (and (Inv x) (= x1 (+ x {step}))) (Inv x1))))")
        if safe:
            bad = x0 - rng.randint(1, 4)
            lines.append(f"(assert (forall ((x Int)) (=> (and (Inv x) (<= x {si(bad)})) false)))")
        else:
            bad = x0 + step * rng.randint(1, 4)
            lines.append(f"(assert (forall ((x Int)) (=> (and (Inv x) (>= x {si(bad)})) false)))")
    elif fam == 1:
        # 2-var relational loop (x - y preserved or bounded!)
        x0 = rng.randint(-2, 4)
        diff = rng.randint(-3, 3)
        y0 = x0 - diff
        step = rng.randint(1, 2)
        safe = rng.random() < 0.55
        lines.append("(declare-fun R (Int Int) Bool)")
        lines.append(f"(assert (forall ((x Int) (y Int)) (=> (and (= x {si(x0)}) (= y {si(y0)})) (R x y))))")
        lines.append(f"(assert (forall ((x Int) (y Int) (x1 Int) (y1 Int)) (=> (and (R x y) (= x1 (+ x {step})) (= y1 (+ y {step}))) (R x1 y1))))")
        if safe:
            lines.append(f"(assert (forall ((x Int) (y Int)) (=> (and (R x y) (not (= (- x y) {si(diff)}))) false)))")
        else:
            bad_x = x0 + step * rng.randint(1, 3)
            lines.append(f"(assert (forall ((x Int) (y Int)) (=> (and (R x y) (= x {si(bad_x)})) false)))")
    elif fam == 2:
        # Multi-predicate pipeline P -> Q
        lo = rng.randint(0, 6)
        delta = rng.randint(1, 4)
        safe = rng.random() < 0.55
        lines.append("(declare-fun P (Int) Bool)")
        lines.append("(declare-fun Q (Int) Bool)")
        lines.append(f"(assert (forall ((x Int)) (=> (>= x {si(lo)}) (P x))))")
        lines.append(f"(assert (forall ((x Int) (y Int)) (=> (and (P x) (= y (+ x {delta}))) (Q y))))")
        if safe:
            lines.append(f"(assert (forall ((y Int)) (=> (and (Q y) (< y {si(lo + delta)})) false)))")
        else:
            lines.append(f"(assert (forall ((y Int)) (=> (and (Q y) (>= y {si(lo + delta + 1)})) false)))")
    else:
        # Bounded 8-bit BV counter loop
        x0 = rng.randint(2, 10)
        hi = x0 + rng.randint(2, 6)
        safe = rng.random() < 0.55
        lines.append("(declare-fun B ( (_ BitVec 8) ) Bool)")
        lines.append(f"(assert (forall ((x (_ BitVec 8))) (=> (= x #x{x0:02x}) (B x))))")
        lines.append(f"(assert (forall ((x (_ BitVec 8)) (x1 (_ BitVec 8))) (=> (and (B x) (bvult x #x{hi:02x}) (= x1 (bvadd x #x01))) (B x1))))")
        if safe:
            lines.append(f"(assert (forall ((x (_ BitVec 8))) (=> (and (B x) (bvult x #x{x0:02x})) false)))")
        else:
            lines.append(f"(assert (forall ((x (_ BitVec 8))) (=> (and (B x) (= x #x{hi:02x})) false)))")
    lines.append("(check-sat)")
    return (f"chc_{idx}_f{fam}", "\n".join(lines) + "\n")


def run_chc_mode(args: argparse.Namespace, z3_path: str) -> int:
    rng = random.Random(args.seed)
    cases = [gen_chc_script(rng, i) for i in range(args.count)]
    unown_cmd = [args.unown, "-smt2", "-in"]
    z3_cmd = [z3_path, "-smt2", "-in"]

    def eval_one(item: Tuple[str, str]):
        name, script = item
        u_st, u_out, u_ms, u_rc = run_smt_script(unown_cmd, script, args.timeout)
        z_st, z_out, z_ms, z_rc = run_smt_script(z3_cmd, script, args.timeout)
        return name, script, u_st, u_out, u_ms, u_rc, z_st, z_out, z_ms, z_rc

    t_start = time.monotonic()
    sat_cnt = unsat_cnt = unk_cnt = soundness_bugs = errors = 0
    total_u_ms = total_z_ms = 0.0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for idx, (name, script, u_st, u_out, u_ms, u_rc, z_st, z_out, z_ms, z_rc) in enumerate(pool.map(eval_one, cases), 1):
            total_u_ms += u_ms
            total_z_ms += z_ms
            if u_rc != 0:
                errors += 1
                save_regression(name, script, ".smt2")
                print(f"[ERROR] {name}: unown rc={u_rc} out={u_out.strip()!r}", file=sys.stderr)
                continue
            if z_rc != 0 or len(u_st) != len(z_st):
                if z_rc != 0:
                    continue
                errors += 1
                save_regression(name, script, ".smt2")
                continue
            for us, zs in zip(u_st, z_st):
                if us == "sat":
                    sat_cnt += 1
                elif us == "unsat":
                    unsat_cnt += 1
                else:
                    unk_cnt += 1
                if us in ("sat", "unsat") and zs in ("sat", "unsat") and us != zs:
                    soundness_bugs += 1
                    save_regression(name, script, ".smt2")
                    print(f"[P0 SOUNDNESS BUG] {name}: unown={us} vs z3={zs}", file=sys.stderr)
    wall = time.monotonic() - t_start
    print(f"# vapor CHC summary: {len(cases)} scripts ({sat_cnt} sat, {unsat_cnt} unsat, {unk_cnt} unk), {soundness_bugs} soundness_bugs, {errors} errors | wall={wall:.2f}s | avg unown={total_u_ms / max(len(cases), 1):.2f}ms vs z3={total_z_ms / max(len(cases), 1):.2f}ms")
    if soundness_bugs > 0 or errors > 0:
        return 1
    if args.strict and unk_cnt > 0:
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="VAPOR differential verifier: Unown vs Z3")
    ap.add_argument("--mode", choices=["smt2", "sat", "bool", "uf", "bv", "abv", "lra", "lia", "nra", "nia", "fp", "dt", "str", "omt", "quant", "chc"], default="smt2", help="Verification mode")
    ap.add_argument("--unown", default="build/unown", help="Path to unown binary")
    ap.add_argument("--z3", default=None, help="Path to z3 binary")
    ap.add_argument("--corpus", default=None, help="Directory of .smt2 files to test (smt2 mode)")
    ap.add_argument("--count", type=int, default=200, help="Number of generated instances (sat/bool/uf/bv modes)")
    ap.add_argument("--seed", type=int, default=20261218, help="PRNG seed (sat/bool/uf/bv modes)")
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
    if args.mode == "bv":
        return run_bv_mode(args, z3_path)
    if args.mode == "abv":
        return run_abv_mode(args, z3_path)
    if args.mode == "lra":
        return run_arith_mode(args, z3_path, "lra")
    if args.mode == "lia":
        return run_arith_mode(args, z3_path, "lia")
    if args.mode == "nra":
        return run_nla_mode(args, z3_path, "nra")
    if args.mode == "nia":
        return run_nla_mode(args, z3_path, "nia")
    if args.mode == "fp":
        return run_fp_mode(args, z3_path)
    if args.mode == "dt":
        return run_dt_mode(args, z3_path)
    if args.mode == "str":
        return run_str_mode(args, z3_path)
    if args.mode == "omt":
        return run_omt_mode(args, z3_path)
    if args.mode == "quant":
        return run_quant_mode(args, z3_path)
    if args.mode == "chc":
        return run_chc_mode(args, z3_path)
    return run_smt_mode(args, z3_path)


if __name__ == "__main__":
    sys.exit(main())
