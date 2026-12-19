#!/usr/bin/env bash
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. Finite Enums, Nested Finite Options/Pairs & Pigeonhole Cardinality ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_DT)
(declare-datatype Color ((Red) (Green) (Blue)))
(declare-const a Color) (declare-const b Color) (declare-const c Color) (declare-const d Color)
(push 1)
(assert (distinct a b c))
(check-sat)
(get-model)
(get-value (a b c ((_ is Red) a) (is-Green b)))
(pop 1)
(push 1)
(assert (distinct a b c d)) ; 4 distinct colors impossible (pigeonhole!)
(check-sat)
(pop 1)
(declare-datatype Pair ((mk (p1 Bool) (p2 Bool))))
(declare-const q1 Pair) (declare-const q2 Pair) (declare-const q3 Pair) (declare-const q4 Pair) (declare-const q5 Pair)
(assert (distinct q1 q2 q3 q4 q5)) ; 5 distinct Bool pairs impossible!
(check-sat)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 1
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 2
echo "  PASS: finite enum/record cardinality, testers & pigeonhole"

echo "=== 2. Recursive List/Nat: Injectivity, Selector Projection, Wrong-Ctor & Acyclicity ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_DT)
(declare-datatype Nat ((zero) (succ (pred Nat))))
(declare-const x Nat) (declare-const y Nat)
; Injectivity: succ(x) == succ(y) /\ x != y -> unsat
(push 1)
(assert (= (succ x) (succ y)))
(assert (not (= x y)))
(check-sat)
(pop 1)
; Acyclicity (occurs-check): x == succ(succ(x)) -> unsat
(push 1)
(assert (= x (succ (succ x))))
(check-sat)
(pop 1)
; Clash: zero == succ(x) -> unsat
(push 1)
(assert (= zero (succ x)))
(check-sat)
(pop 1)
; Selector projection + distinctness: x != zero /\ x != succ(zero) -> sat with height >= 2!
(push 1)
(assert (not (= x zero)))
(assert (not (= x (succ zero))))
(assert (= (pred x) y))
(check-sat)
(get-model)
(get-value (x y ((_ is succ) x)))
(pop 1)
; Wrong-constructor selector (pred zero) is unspecified -> sat with (not (= (pred zero) zero))
(assert (not (= (pred zero) zero)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 3
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 2
echo "  PASS: injectivity, occurs-check acyclicity, clash, selector projection & wrong-ctor"

echo "=== 3. Mutually Recursive Tree <-> Forest & QF_UFDT ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UFDT)
(declare-datatypes ((Tree 0) (Forest 0)) (
  ((leaf (lv Bool)) (node (ch Forest)))
  ((fnil) (fcons (ft Tree) (fr Forest)))
))
(declare-const t Tree)
(declare-const f Forest)
; Mutual acyclicity cycle: t = node(f) /\ f = fcons(t, fnil) -> unsat!
(push 1)
(assert (= t (node f)))
(assert (= f (fcons t fnil)))
(check-sat)
(pop 1)
; Valid mutually recursive witness
(push 1)
(assert (= t (node f)))
(assert ((_ is fcons) f))
(assert (= (ft f) (leaf true)))
(check-sat)
(get-value (t f (lv (ft f))))
(pop 1)
; QF_UFDT: uninterpreted sort + UF function over datatypes
(declare-sort U 0)
(declare-datatype Box ((box (bv U))))
(declare-fun h (Box) Tree)
(declare-const u1 U) (declare-const u2 U)
(assert (= u1 u2))
(assert (not (= (h (box u1)) (h (box u2)))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT3"
test "$(printf '%s\n' "$OUT3" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT3" | grep -c '^sat$')" -eq 1
echo "  PASS: mutually recursive Tree/Forest, mutual occurs-check & QF_UFDT"

echo "=== 4. Non-Well-Founded, Duplicate Ctor, Mixed-Sort Fail-Closed, Popped Finite DT & Pure-Bool get-model ==="
OUT4="$("$UNOWN" -smt2 -in <<'EOF' || true
(set-logic QF_DT)
(declare-datatype Bad ((mkbad (x Bad))))
EOF
)"
printf '%s\n' "$OUT4"
printf '%s\n' "$OUT4" | grep -qF '(error'
OUT4B="$("$UNOWN" -smt2 -in <<'EOF' || true
(set-logic QF_DT)
(declare-datatype Dup ((c) (c)))
EOF
)"
printf '%s\n' "$OUT4B"
printf '%s\n' "$OUT4B" | grep -qF '(error'
OUT4C="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_DT)
; Mixed DT with Int field is now solved cleanly by C7 (QF_DTLIA)!
(declare-datatype IntBox ((ib (v Int))))
(declare-const ibx IntBox)
(assert ((_ is ib) ibx))
(check-sat)
(reset)
(set-logic QF_DT)
; Unsupported DT with BitVec field fails closed cleanly to unknown (zero crash!)
(declare-datatype BvBox ((bb (bv (_ BitVec 8)))))
(declare-const bbx BvBox)
(assert ((_ is bb) bbx))
(check-sat)
(reset)
(set-logic QF_DT)
; Popped finite DT assertion does not poison subsequent check-sat!
(declare-datatype D2 ((da) (db)))
(declare-const dx D2)
(push 1)
(assert ((_ is da) dx))
(check-sat)
(pop 1)
(assert ((_ is db) dx))
(check-sat)
(reset)
(set-logic QF_UFDT)
; Pure-Bool assertions with declared DT const & UF return DT format valid model!
(declare-datatype Color3 ((R3) (G3) (B3)))
(declare-const c3 Color3)
(declare-fun f3 (Bool) Color3)
(assert true)
(check-sat)
(get-model)
(get-value (c3))
(reset)
(set-logic QF_UFDT)
; Uninterp sort inside DT field declares all synthesized U!val!k in get-model!
(declare-sort U 0)
(declare-datatype UBox ((ubox (uv U))))
(declare-const b0 UBox) (declare-const b1 UBox)
(assert (distinct b0 b1))
(check-sat)
(get-model)
EOF
)"
printf '%s\n' "$OUT4C"
test "$(printf '%s\n' "$OUT4C" | grep -c '^unknown$')" -eq 1
test "$(printf '%s\n' "$OUT4C" | grep -c '^sat$')" -eq 5
printf '%s\n' "$OUT4C" | grep -qF '(declare-fun U!val!0 () U)'
printf '%s\n' "$OUT4C" | grep -qF '(declare-fun U!val!1 () U)'
echo "  PASS: all Hydrogen & DeepSeek adversarial M8B regressions verified"

echo "=== 5. VAPOR Differential QF_DT/QF_UFDT Fuzzer vs Z3 (1,000 scripts + Z3 model check) ==="
python3 tools/vapor_diff.py --mode dt --unown "$UNOWN" --count 1000 --seed 20261219 --strict

echo "ALL UNOWN M8B TESTS PASSED"
