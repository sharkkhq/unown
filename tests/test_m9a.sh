#!/usr/bin/env bash
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. QF_LIA OMT: Maximize, Minimize, Unbounded (oo / -oo) & Lexicographic Multi-Objective ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_LIA)
(declare-const x Int)
(declare-const y Int)
(assert (and (>= x 0) (<= x 10) (>= y 0) (<= y 10) (<= (+ x (* 2 y)) 15)))
(maximize (+ (* 3 x) (* 4 y)))
(check-sat)
(get-objectives)
(get-value (x y (+ (* 3 x) (* 4 y))))
(reset)
(set-logic QF_LIA)
; Lexicographic multi-objective: maximize x first (= 5), then minimize y (= 2)!
(declare-const x Int)
(declare-const y Int)
(assert (and (<= x 5) (>= y 0) (or (and (= x 5) (>= y 2)) (and (<= x 4) (= y 0)))))
(maximize x)
(minimize y)
(check-sat)
(get-objectives)
(get-value (x y))
(reset)
(set-logic QF_LIA)
; Unbounded maximize -> oo, unbounded minimize -> (* (- 1) oo)
(declare-const u Int)
(assert (>= u 0))
(maximize u)
(check-sat)
(get-objectives)
(reset)
(set-logic QF_LIA)
(declare-const v Int)
(assert (<= v 3))
(minimize v)
(check-sat)
(get-objectives)
EOF
)"
printf '%s\n' "$OUT1"
printf '%s\n' "$OUT1" | grep -qF ' 39)'
printf '%s\n' "$OUT1" | grep -qF '((x 5) (y 2))'
printf '%s\n' "$OUT1" | grep -qF '(u oo)'
printf '%s\n' "$OUT1" | grep -qF '(v (* (- 1) oo))'
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 4
echo "  PASS: QF_LIA OMT bounded, lexicographic & unbounded (oo / -oo)"

echo "=== 2. QF_LRA OMT: Exact Rational, Strict Open Bounds (epsilon) & Unbounded ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_LRA)
(declare-const a Real)
(assert (and (>= a 0.0) (< a 5.0)))
(maximize a)
(check-sat)
(get-objectives)
(reset)
(set-logic QF_LRA)
(declare-const a Real)
(assert (or (and (>= a 0.0) (<= a 3.5)) (and (>= a 10.0) (< a 12.5))))
(maximize a)
(check-sat)
(get-objectives)
(reset)
(set-logic QF_LRA)
(declare-const b Real)
(assert (> b 2.0))
(minimize b)
(check-sat)
(get-objectives)
EOF
)"
printf '%s\n' "$OUT2"
printf '%s\n' "$OUT2" | grep -qF '(a (+ 5.0 (* (- 1.0) epsilon)))'
printf '%s\n' "$OUT2" | grep -qF '(a (+ (/ 25.0 2.0) (* (- 1.0) epsilon)))'
printf '%s\n' "$OUT2" | grep -qF '(b (+ 2.0 epsilon))'
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 3
echo "  PASS: QF_LRA OMT exact rational & strict epsilon bounds"

echo "=== 3. QF_BV OMT: Arbitrary-Width Unsigned Maximize/Minimize & Lexicographic ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-const b (_ BitVec 8))
(declare-const c (_ BitVec 8))
(assert (bvult b #x50))
(assert (bvule c #x30))
(assert (bvule (bvadd b c) #x60))
(maximize b)
(maximize c)
(check-sat)
(get-objectives)
(get-value (b c))
(reset)
(set-logic QF_BV)
; 64-bit minimize
(declare-const w (_ BitVec 64))
(assert (bvugt w #x0000000000001000))
(minimize w)
(check-sat)
(get-objectives)
(get-value (w))
EOF
)"
printf '%s\n' "$OUT3"
printf '%s\n' "$OUT3" | grep -qF '(b 79)'
printf '%s\n' "$OUT3" | grep -qF '(c 17)'
printf '%s\n' "$OUT3" | grep -qF '(w 4097)'
test "$(printf '%s\n' "$OUT3" | grep -c '^sat$')" -eq 2
echo "  PASS: QF_BV OMT 8-bit lexicographic & 64-bit minimize"

echo "=== 4. Weighted MaxSMT (RC2/OLL + Totalizer) Across Bool, BV, LIA, UF & push/pop ==="
OUT4="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BOOL)
(declare-const p Bool)
(declare-const q Bool)
(declare-const r Bool)
(assert (not (and p q)))
(assert (not (and q r)))
(assert-soft p :weight 3)
(assert-soft q :weight 5)
(assert-soft r :weight 4)
(check-sat)
(get-objectives)
(get-value (p q r))
(push 1)
(assert p)
(assert q) ; hard constraints UNSAT!
(check-sat)
(pop 1)
(check-sat)
(get-objectives)
(reset)
(set-logic QF_LIA)
; Weighted MaxSMT over LIA with rational weights!
(declare-const x Int)
(assert (and (>= x 0) (<= x 10)))
(assert-soft (= x 1) :weight 2.5)
(assert-soft (= x 2) :weight 4.5)
(assert-soft (>= x 5) :weight 3.0)
(check-sat)
(get-objectives)
(get-value (x))
(reset)
(set-logic QF_BV)
; Weighted MaxSMT over BV
(declare-const b (_ BitVec 4))
(assert-soft (= b #x5) :weight 2)
(assert-soft (= b #x9) :weight 7)
(assert-soft (bvult b #x8) :weight 3)
(check-sat)
(get-objectives)
(get-value (b))
EOF
)"
printf '%s\n' "$OUT4"
printf '%s\n' "$OUT4" | grep -qF ' 5)'
printf '%s\n' "$OUT4" | grep -qF '((p true) (q false) (r true))'
printf '%s\n' "$OUT4" | grep -qF '((x 2))'
printf '%s\n' "$OUT4" | grep -qF '((b #x9))'
test "$(printf '%s\n' "$OUT4" | grep -c '^sat$')" -eq 4
test "$(printf '%s\n' "$OUT4" | grep -c '^unsat$')" -eq 1
echo "  PASS: weighted MaxSMT (Bool, LIA rational weights, BV, hard-unsat & push/pop)"

echo "=== 5. Adversarial P0/P1 Regressions (Hydrogen & DeepSeek Audits) ==="
OUT5="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_LIRA)
; Hydrogen & DeepSeek P0: mixed QF_LIRA Real objective fails closed cleanly to unknown (NEVER false unsat or wrong opt!)
(declare-const x Int)
(declare-const r Real)
(assert (>= x 0))
(assert (<= r (to_real x)))
(assert (<= (+ r (to_real x)) 1.5))
(maximize r)
(check-sat)
(reset)
(set-logic QF_BV)
; DeepSeek P1-1: pure-Bool hard assert + BV maximize + check-sat-assuming BV assumption!
(declare-const b (_ BitVec 8))
(assert true)
(maximize b)
(check-sat-assuming ((= b #x05)))
(get-objectives)
(get-value (b))
(reset)
(set-logic QF_LIA)
; DeepSeek P1-2: lazily lowered abs / div / mod objectives!
(declare-const x Int)
(assert (and (>= x (- 10)) (<= x 10)))
(maximize (abs x))
(check-sat)
(get-objectives)
(reset)
(set-logic QF_LIA)
; DeepSeek P1-2 nonlinear objective fails closed to unknown (NEVER bogus oo!)
(declare-const x Int)
(assert (and (>= x (- 10)) (<= x 10)))
(maximize (* x x))
(check-sat)
(reset)
(set-logic QF_LIA)
; Hydrogen P1-1: disjunctive unbounded QF_LIA (#28) resolves immediately to -oo!
(declare-const x0 Int) (declare-const x1 Int) (declare-const x2 Int)
(assert (or (> (+ (* (- 3) x0) (* (- 1) x1) (* 2 x2)) (- 6)) (< (+ (* (- 2) x0) (* (- 1) x1) (* 2 x2)) 8)))
(assert (or (<= (+ (* 1 x0) (* (- 3) x1) (* 1 x2)) 8) (>= (+ (* (- 3) x0) (* (- 1) x1)) (- 6))))
(assert (or (> (+ (* 1 x0) (* 1 x1) (* 2 x2)) (- 1)) (<= (+ (* 1 x0) (* 1 x1) (* (- 1) x2)) 4)))
(assert (or (<= (+ (* 3 x0) (* (- 1) x1) (* (- 1) x2)) (- 1)) (> (+ (* 2 x0) (* 3 x1) (* (- 3) x2)) (- 1))))
(minimize (+ (* 1 x1) (* 2 x2)))
(check-sat)
(get-objectives)
(reset)
(set-logic QF_LRA)
; Hydrogen P1-2 & DeepSeek P1-3: lex objective after open eps-bound fails closed to unknown!
(declare-const a Real) (declare-const b Real)
(assert (< a 5.0)) (assert (>= a 0.0)) (assert (= b (- 5.0 a)))
(maximize a) (maximize b)
(check-sat)
(reset)
(set-logic QF_SLIA)
; DeepSeek P1-4: QF_SLIA with assert-soft fails closed cleanly to unknown!
(declare-const s String)
(assert (= s "abc"))
(assert-soft (= s "def") :weight 5)
(check-sat)
EOF
)"
printf '%s\n' "$OUT5"
printf '%s\n' "$OUT5" | grep -qF '(b 5)'
printf '%s\n' "$OUT5" | grep -qF '((abs x) 10)'
printf '%s\n' "$OUT5" | grep -qF '(* (- 1) oo)'
test "$(printf '%s\n' "$OUT5" | grep -c '^sat$')" -eq 3
test "$(printf '%s\n' "$OUT5" | grep -c '^unknown$')" -eq 4
echo "  PASS: all Hydrogen & DeepSeek adversarial M9A P0/P1 regressions verified"

echo "=== 6. VAPOR Differential OMT & Weighted MaxSMT Fuzzer vs Z3 (500 scripts) ==="
python3 tools/vapor_diff.py --mode omt --unown "$UNOWN" --count 500 --seed 20261219 --strict

echo "ALL UNOWN M9A TESTS PASSED"
