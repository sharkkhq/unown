#!/usr/bin/env python3
"""VAPOR Differential SMT Oracle for Unown.

Compares Unown against Z3 (and optionally Bitwuzla/cvc5) on SMT-LIB 2.6 formulas.
Any sat vs unsat disagreement is a CRITICAL SOUNDNESS BUG (exit code 1).
`unknown` is tracked as coverage (never treated as a soundness failure unless --strict).
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
from typing import List, Optional, Tuple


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


def run_solver(cmd: List[str], smt: str, timeout_s: float) -> Tuple[str, float, int]:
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


def main() -> int:
    ap = argparse.ArgumentParser(description="VAPOR differential verifier: Unown vs Z3")
    ap.add_argument("--unown", default="build/unown", help="Path to unown binary")
    ap.add_argument("--z3", default=None, help="Path to z3 binary")
    ap.add_argument("--corpus", default=None, help="Directory of .smt2 files to test")
    ap.add_argument("--timeout", type=float, default=10.0, help="Per-query timeout (seconds)")
    ap.add_argument("--strict", action="store_true", help="Fail if unown returns unknown where z3 solved")
    args = ap.parse_args()

    z3_path = find_z3(args.z3)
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
        u_res, u_ms, u_rc = run_solver([args.unown, "-smt2", "-in"], smt, args.timeout)
        z_res, z_ms, _ = run_solver([z3_path, "-smt2", "-in"], smt, args.timeout)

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


if __name__ == "__main__":
    sys.exit(main())
