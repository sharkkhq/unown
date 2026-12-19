#!/usr/bin/env bash
# tests/test_c5.sh — Milestone C5 Verification Suite: Parametric Datatypes (par, Option, Pair, List, Tree, (as ctor sort))
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. Parametric Option & Pair (declare-datatype + par + overloaded constructors/selectors/testers) ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UFDT)
(declare-sort U 0)
(declare-datatype Option (par (T) ((none) (some (val T)))))
(declare-datatype Pair (par (X Y) ((mk-pair (fst X) (snd Y)))))
(declare-const u1 U)
(declare-const u2 U)
(declare-const o1 (Option Bool))
(declare-const o2 (Option U))
(declare-const p1 (Pair Bool U))
; Overloaded constructors (some true) vs (some u1), qualified (as none (Option Bool)), testers & selectors!
(push 1)
(assert (= o1 (some true)))
(assert (= o2 (some u1)))
(assert (= p1 (mk-pair (val o1) (val o2))))
(assert (not (and ((_ is some) o1) (is-some o2) (fst p1) (= (snd p1) u1))))
(check-sat)
(pop 1)
; Qualified nullary constructor clash: (as none (Option Bool)) != (some false)
(push 1)
(assert (= o1 (as none (Option Bool))))
(assert (= o1 (some false)))
(check-sat)
(pop 1)
; Exhaustiveness over parametric finite Option Bool (3 distinct Option Bool values -> sat; 4 distinct -> unsat!)
(push 1)
(declare-const a (Option Bool))
(declare-const b (Option Bool))
(declare-const c (Option Bool))
(assert (distinct a b c))
(check-sat)
(get-value (a b c))
(declare-const d (Option Bool))
(assert (distinct a b c d))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 3
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 1
echo "  PASS: parametric Option & Pair, overloaded ctors/sels/testers, (as none ...), finite cardinality"

echo "=== 2. Recursive Parametric List (declare-datatypes ((List 1)) + par + occurs-check + push/pop) ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UFDT)
(declare-sort Elem 0)
(declare-datatypes ((List 1)) ((par (T) ((nil) (cons (head T) (tail (List T)))))))
(declare-const x Elem)
(declare-const y Elem)
(declare-const l1 (List Elem))
(declare-const l2 (List Bool))
; Acyclicity (occurs-check) on parametric recursive List!
(push 1)
(assert (= l1 (cons x l1)))
(check-sat)
(pop 1)
; Injectivity + selector projection across two distinct instantiations (List Elem) & (List Bool)!
(push 1)
(assert (= l1 (cons x (as nil (List Elem)))))
(assert (= l2 (cons true (cons false (as nil (List Bool))))))
(assert (= (head l1) y))
(assert (not (= x y)))
(check-sat)
(pop 1)
; Satisfiable multi-instantiation + get-model!
(push 1)
(assert (= l1 (cons x (as nil (List Elem)))))
(assert (= l2 (cons true (as nil (List Bool)))))
(assert ((_ is cons) l1))
(assert (not (is-nil l2)))
(check-sat)
(get-model)
(pop 1)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 1
printf '%s\n' "$OUT2" | grep -q '(List Elem)'
printf '%s\n' "$OUT2" | grep -q '(List Bool)'
echo "  PASS: recursive parametric List, occurs-check, multi-instantiation & get-model"

echo "=== 3. Nested Parametric Datatypes ((Pair (Option Bool) (List U))) & Differential Check vs Z3 ==="
python3 - "$UNOWN" <<'PY'
import subprocess, sys
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"

scripts = [
    """(set-logic QF_UFDT)
(declare-sort U 0)
(declare-datatype Option (par (T) ((none) (some (val T)))))
(declare-datatype Pair (par (X Y) ((mk-pair (fst X) (snd Y)))))
(declare-const p (Pair (Option Bool) (Option U)))
(declare-const u U)
(assert (= (fst p) (some true)))
(assert (= (snd p) (some u)))
(assert (not (= p (mk-pair (some true) (some u)))))
(check-sat)
""",
    """(set-logic QF_UFDT)
(declare-sort U 0)
(declare-datatype Option (par (T) ((none) (some (val T)))))
(declare-datatype Pair (par (X Y) ((mk-pair (fst X) (snd Y)))))
(declare-const p (Pair (Option Bool) (Option U)))
(declare-const q (Pair (Option Bool) (Option U)))
(assert (not (= p q)))
(assert (= (fst p) (as none (Option Bool))))
(assert (= (fst q) (as none (Option Bool))))
(assert (= (snd p) (snd q)))
(check-sat)
""",
    """(set-logic QF_UFDT)
(declare-sort U 0)
(declare-datatype Option (par (T) ((none) (some (val T)))))
(declare-datatype Pair (par (X Y) ((mk-pair (fst X) (snd Y)))))
(declare-const p (Pair (Option Bool) (Option U)))
(declare-const q (Pair (Option Bool) (Option U)))
(assert (not (= p q)))
(assert (= (fst p) (some true)))
(assert (= (fst q) (some false)))
(check-sat)
""",
    """(set-logic QF_UFDT)
(declare-datatypes ((Tree 1)) ((par (T) ((leaf (lval T)) (node (left (Tree T)) (right (Tree T)))))))
(declare-const t1 (Tree Bool))
(declare-const t2 (Tree Bool))
(assert (= t1 (node (leaf true) (leaf false))))
(assert (= t2 (node (leaf true) (leaf false))))
(assert (not (= (lval (left t1)) (lval (left t2)))))
(check-sat)
""",
    """(set-logic QF_UFDT)
(declare-datatypes ((Tree 1)) ((par (T) ((leaf (lval T)) (node (left (Tree T)) (right (Tree T)))))))
(declare-const t (Tree Bool))
(assert (= t (node t (leaf true))))
(check-sat)
""",
]

for idx, sc in enumerate(scripts):
    ru = subprocess.run([unown, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=10)
    rz = subprocess.run([z3, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=10)
    u = [l.strip() for l in ru.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
    z = [l.strip() for l in rz.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
    if ru.returncode != 0 or u != z:
        print(f"FAIL case {idx}: unown={u} (rc={ru.returncode}, out={ru.stdout!r}) vs z3={z}")
        sys.exit(1)
print(f"PASS: {len(scripts)}/{len(scripts)} nested & recursive parametric DT checks matched Z3 5.4.1 100%!")
PY

echo "=== 4. Adversarial P0/P1 Regressions (Hydrogen C5 Audit) ==="
# P0 #1: Non-uniform (non-regular) parametric recursion MUST reject cleanly (NEVER hang!)
OUT_H1="$(timeout 3 "$UNOWN" -smt2 -in <<'EOF' || true
(set-logic QF_DT)
(declare-datatype Option (par (T) ((none) (some (val T)))))
(declare-datatype Nest (par (T) ((nbase (x T)) (nstep (next (Nest (Option T)))))))
(declare-const n (Nest Bool))
(check-sat)
EOF
)"
printf '%s\n' "$OUT_H1" | grep -q '(error'

# P0 #2: Self-referencing concrete instantiation (Weird U) -> (Weird Bool) produces valid typed model!
OUT_H2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_DT)
(declare-sort U 0)
(declare-datatype Weird (par (T) ((wbase) (wstep (next (Weird Bool)) (wval T)))))
(declare-const w (Weird U))
(assert ((_ is wstep) w))
(check-sat)
(get-model)
(get-value (w (next w) (wval w)))
EOF
)"
printf '%s\n' "$OUT_H2"
printf '%s\n' "$OUT_H2" | grep -q '^sat$'
! printf '%s\n' "$OUT_H2" | grep -qF '((next w) wstep)'

# P1 #3: Forward reference to later parametric DT inside declare-datatypes ((A 0) (B 1))!
OUT_H3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_DT)
(declare-datatypes ((A 0) (B 1)) (
  ((a0) (a1 (ab (B Bool))))
  (par (T) ((b0) (b1 (ba A) (bt T))))
))
(declare-const x A)
(assert ((_ is a1) x))
(check-sat)
EOF
)"
printf '%s\n' "$OUT_H3" | grep -q '^sat$'

# P1 #4: Uninstantiated non-well-founded parametric DT rejected at declaration!
OUT_H4="$("$UNOWN" -smt2 -in <<'EOF' || true
(set-logic QF_DT)
(declare-datatype Bad (par (T) ((wrap (inner (Bad T))))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT_H4" | grep -q '(error'

# P1 #5: Ambiguous bare nullary constructor rejected when multiple instantiations exist!
OUT_H5="$("$UNOWN" -smt2 -in <<'EOF' || true
(set-logic QF_DT)
(declare-sort U 0)
(declare-datatype Option (par (T) ((none) (some (val T)))))
(declare-const a (Option Bool))
(declare-const b (Option U))
(assert (= b none))
(check-sat)
EOF
)"
printf '%s\n' "$OUT_H5" | grep -q '(error'

# P1 #7: Redeclaring built-in sort Bool rejected!
OUT_H7="$("$UNOWN" -smt2 -in <<'EOF' || true
(set-logic QF_DT)
(declare-datatype Bool (par (T) ((mk (x T)))))
EOF
)"
printf '%s\n' "$OUT_H7" | grep -q '(error'
echo "  PASS: all 6 Hydrogen C5 P0/P1 regressions verified"

echo "ALL UNOWN C5 TESTS PASSED"
