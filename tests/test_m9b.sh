#!/usr/bin/env bash
# tests/test_m9b.sh — Milestone M9B Verification Suite: First-Order Quantifiers (forall/exists, :pattern E-Matching & MBQI)
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. Quantified UF / EPR: :pattern E-Matching, Skolemization, Finite-Universe MBQI & get-model ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic UF)
(declare-sort U 0)
(declare-fun f (U) U)
(declare-fun P (U) Bool)
(declare-const a U)
(declare-const b U)
; E-matching chain with explicit :pattern -> unsat
(assert (forall ((x U)) (! (=> (P x) (P (f x))) :pattern ((P x)) :qid step)))
(assert (P a))
(assert (not (P (f (f (f a))))))
(check-sat)
(reset)
(set-logic UF)
; Complete Finite-Universe MBQI sat + get-model!
(declare-sort U 0)
(declare-fun P (U) Bool)
(declare-const a U)
(declare-const b U)
(assert (not (= a b)))
(assert (forall ((x U)) (P x)))
(check-sat)
(get-value ((P a) (P b)))
(push 1)
(assert (exists ((y U)) (not (P y))))
(check-sat)
(pop 1)
(check-sat)
(reset)
(set-logic UF)
; Negated forall (= exists) & embedded quantifier inside OR!
(declare-sort U 0)
(declare-fun Q (U) Bool)
(assert (not (forall ((x U)) (Q x))))
(assert (forall ((y U)) (Q y)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 3
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 2
printf '%s\n' "$OUT1" | grep -qF '(((P a) true) ((P b) true))'
echo "  PASS: UF/EPR :pattern E-matching, MBQI sat/unsat, push/pop & Skolemization"

echo "=== 2. Quantified LIA & LRA: Symbolic MBQI Certification & Counterexample Instantiation ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic LIA)
(declare-const a Int)
(assert (forall ((x Int)) (=> (>= x 0) (>= (+ x a) 0))))
(assert (<= a 0))
(check-sat)
(get-value (a))
(push 1)
(assert (< a 0))
(check-sat)
(pop 1)
(check-sat)
(reset)
(set-logic LRA)
(declare-const r Real)
(assert (forall ((x Real)) (=> (>= x 2.0) (>= (+ x r) 5.0))))
(assert (<= r 3.0))
(check-sat)
(get-value (r))
(push 1)
(assert (< r 3.0))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 3
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 2
printf '%s\n' "$OUT2" | grep -qF '((a 0))'
printf '%s\n' "$OUT2" | grep -qF '((r 3.0))'
echo "  PASS: LIA & LRA Symbolic MBQI sat certification, counterexample unsat & get-value"

echo "=== 3. Quantified BV: Symbolic MBQI Over 8-bit & 64-bit BitVectors ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic BV)
(declare-const a (_ BitVec 8))
(assert (forall ((x (_ BitVec 8))) (= (bvadd x a) x)))
(check-sat)
(get-value (a))
(push 1)
(assert (not (= a #x00)))
(check-sat)
(pop 1)
(reset)
(set-logic BV)
(declare-const m (_ BitVec 64))
(assert (forall ((x (_ BitVec 64))) (= (bvor x m) #xffffffffffffffff)))
(check-sat)
(get-value (m))
EOF
)"
printf '%s\n' "$OUT3"
test "$(printf '%s\n' "$OUT3" | grep -c '^sat$')" -eq 2
test "$(printf '%s\n' "$OUT3" | grep -c '^unsat$')" -eq 1
printf '%s\n' "$OUT3" | grep -qF '((a #x00))'
printf '%s\n' "$OUT3" | grep -qF '((m #xffffffffffffffff))'
echo "  PASS: 8-bit & 64-bit Quantified BV Symbolic MBQI"

echo "=== 4. Quantified UFLIA / AUFLIA: :pattern E-Matching + Ground Ackermannization ==="
OUT4="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic UFLIA)
(declare-fun f (Int) Int)
(declare-const a Int)
(declare-const b Int)
(assert (forall ((x Int)) (! (> (f x) x) :pattern ((f x)))))
(assert (= a b))
(assert (<= (f a) b))
(check-sat)
(reset)
(set-logic AUFLIA)
(declare-const arr (Array Int Int))
(declare-const k Int)
(assert (forall ((i Int)) (! (>= (select arr i) 0) :pattern ((select arr i)))))
(assert (< (select arr k) 0))
(check-sat)
(reset)
(set-logic LIA)
; Capture-free let inside nested quantifiers!
(assert (forall ((x Int)) (let ((s (+ x 1))) (forall ((y Int)) (=> (= y s) (> y x))))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT4"
test "$(printf '%s\n' "$OUT4" | grep -c '^unsat$')" -eq 2
echo "  PASS: UFLIA/AUFLIA E-matching + Ground Ackermannization & nested-let capture safety"

echo "=== 5. Adversarial P0/P1 Regressions (Hydrogen & DeepSeek Audits) ==="
OUT5="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic ALL)
; Hydrogen P0 #1: popped constant c_dead owns t2v=0 -> closed D_live default prevents phantom element 0!
(declare-sort U 0)
(declare-const c_dead U)
(push 1)
(assert (= c_dead c_dead))
(check-sat)
(pop 1)
(declare-const a U)
(declare-fun f (U) U)
(assert (forall ((x U)) (= x a)))
(assert (forall ((x U)) (not (= (f x) x))))
(check-sat)
(reset)
(set-logic ALL)
; Hydrogen P0 #2: popped constant c_dead + ungrounded free constant a!
(declare-sort U 0)
(declare-const c_dead U)
(push 1)
(assert (= c_dead c_dead))
(check-sat)
(pop 1)
(declare-const a U)
(declare-const b U)
(assert (= b b))
(assert (forall ((x U)) (= x b)))
(assert (forall ((x U)) (not (= x a))))
(check-sat)
(reset)
(set-logic UF)
; DeepSeek P0 #1: stale Skolem !qsk!0 at t2v=0 + ungrounded c + second quantifier seeding!
(declare-sort U 0)
(declare-fun P (U) Bool)
(declare-const a U)
(declare-const c U)
(assert (exists ((z U)) (P z)))
(check-sat)
(assert (P a))
(assert (forall ((y U)) (= y y)))
(assert (forall ((x U)) (not (= x c))))
(check-sat)
(reset)
(set-logic UF)
; DeepSeek P0 #2: stale Skolem !qsk!0 at t2v=0 + missing UF app (g a)!
(declare-sort U 0)
(declare-fun P (U) Bool)
(declare-fun g (U) U)
(declare-const a U)
(assert (exists ((z U)) (P z)))
(check-sat)
(assert (P a))
(assert (forall ((y U)) (= y y)))
(assert (forall ((x U)) (not (= x (g a)))))
(check-sat)
(reset)
(set-logic LIA)
; Hydrogen P1 #2: single-binder duplicate variable shadowing (SMT-LIB 2.6 §3.6.3)!
(assert (forall ((x Int) (x Int)) (= x 0)))
(check-sat)
(reset)
(set-logic UFLIA)
; DeepSeek P1 #3: 3-term :pattern multi-pattern matching & termination (NEVER hangs/times out)!
(declare-fun f (Int) Int)
(declare-fun g (Int) Int)
(declare-fun h (Int) Int)
(assert (forall ((x Int)) (! (=> (= (f x) (g x)) (= (h x) 0)) :pattern ((f x) (g x) (h x)))))
(assert (= (f 3) (g 3)))
(assert (= (h 3) 1))
(check-sat)
(reset)
(set-logic UFLIA)
; DeepSeek P1 #3 non-matching 3-term :pattern terminates immediately!
(declare-fun f (Int) Int)
(declare-fun g (Int) Int)
(declare-fun h (Int) Int)
(assert (forall ((x Int)) (! (= (f x) (g x)) :pattern ((f x) (g x) (h x)))))
(check-sat)
(reset)
(set-logic ABV)
; DeepSeek P1 #1: embedded quantifier inside ARR_OP_SELECT preserves aux/aux2!
(declare-const arr (Array Bool Bool))
(assert (not (= (select arr (forall ((x Bool)) (= x x))) (select arr true))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT5"
test "$(printf '%s\n' "$OUT5" | grep -c '^sat$')" -eq 4
test "$(printf '%s\n' "$OUT5" | grep -c '^unsat$')" -eq 7
test "$(printf '%s\n' "$OUT5" | grep -c '^unknown$')" -eq 1
echo "  PASS: all Hydrogen & DeepSeek adversarial M9B P0/P1 regressions verified"

echo "=== 6. VAPOR Differential Quantifier Fuzzer vs Z3 (500 scripts, strict) ==="
python3 tools/vapor_diff.py --mode quant --unown "$UNOWN" --count 500 --seed 20261219 --strict

echo "ALL UNOWN M9B TESTS PASSED"
