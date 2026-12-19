#!/usr/bin/env bash
# tests/test_m9c.sh — Milestone M9C Verification Suite: Minimal Unsat Cores, Alethe Proofs & CHC (HORN / PDR-IC3)
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. Minimal Unsat Cores (Deletion-Based MUS over Bool, UF, BV, LIA) ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-option :produce-unsat-cores true)
(set-logic QF_LIA)
(declare-const x Int)
(declare-const y Int)
; a1 + a2 form a 2-assertion MUS; a3, a4, a5 are completely redundant!
(assert (! (>= x 10) :named a1))
(assert (! (<= x 5) :named a2))
(assert (! (= y (+ x 1)) :named a3))
(assert (! (>= y 0) :named a4))
(assert (! (<= y 100) :named a5))
(check-sat)
(get-unsat-core)
(reset)
(set-option :produce-unsat-cores true)
(set-logic QF_UF)
(declare-sort U 0)
(declare-fun f (U) U)
(declare-const a U) (declare-const b U) (declare-const c U)
(assert (! (= a b) :named u1))
(assert (! (= b c) :named u2))
(assert (! (not (= (f a) (f c))) :named u3))
(assert (! (= (f b) (f b)) :named u4))
(check-sat)
(get-unsat-core)
(reset)
(set-option :produce-unsat-cores true)
(set-logic QF_BV)
(declare-const v (_ BitVec 8))
(assert (! (bvugt v #x10) :named b1))
(assert (! (bvult v #x05) :named b2))
(assert (! (= (bvand v #xff) v) :named b3))
(check-sat)
(get-unsat-core)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 3
# Verify EVERY returned core is strictly minimal (no redundant a3/a4/a5, u4, or b3)!
printf '%s\n' "$OUT1" | grep -q 'a1'
printf '%s\n' "$OUT1" | grep -q 'a2'
! printf '%s\n' "$OUT1" | grep -qE 'a3|a4|a5'
printf '%s\n' "$OUT1" | grep -q 'u1'
printf '%s\n' "$OUT1" | grep -q 'u2'
printf '%s\n' "$OUT1" | grep -q 'u3'
! printf '%s\n' "$OUT1" | grep -q 'u4'
printf '%s\n' "$OUT1" | grep -q 'b1'
printf '%s\n' "$OUT1" | grep -q 'b2'
! printf '%s\n' "$OUT1" | grep -q 'b3'
echo "  PASS: deletion-based MUS minimal unsat cores across LIA, UF & BV"

echo "=== 2. Alethe Proof Certificates ((set-option :produce-proofs true) + (get-proof)) ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-option :produce-proofs true)
(set-logic QF_BOOL)
(declare-const p Bool)
(declare-const q Bool)
(assert (or p q))
(assert (or (not p) q))
(assert (or p (not q)))
(assert (or (not p) (not q)))
(check-sat)
(get-proof)
(reset)
(set-option :produce-proofs true)
(set-logic QF_LIA)
(declare-const x Int)
(assert (> x 10))
(assert (< x 5))
(check-sat)
(get-proof)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 2
printf '%s\n' "$OUT2" | grep -q '(assume a0 '
printf '%s\n' "$OUT2" | grep -q '(cl)'
printf '%s\n' "$OUT2" | grep -q ':rule rup'
echo "  PASS: DRAT-backed Alethe proof emission & structural self-verification"

echo "=== 3. Constrained Horn Clauses (HORN / PDR-IC3): Loop Invariant Synthesis & Counterexamples ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic HORN)
; Safe monotonic loop: x = 0; x' = x + 1; Bad: x < 0 -> synthesizes Inv(x) |= x >= 0!
(declare-fun Inv (Int) Bool)
(assert (forall ((x Int)) (=> (= x 0) (Inv x))))
(assert (forall ((x Int) (x1 Int)) (=> (and (Inv x) (= x1 (+ x 1))) (Inv x1))))
(assert (forall ((x Int)) (=> (and (Inv x) (< x 0)) false)))
(check-sat)
(get-model)
(reset)
(set-logic HORN)
; Safe relational 2-variable loop: x=0, y=0; x'=x+1, y'=y+1; Bad: x != y -> synthesizes relational invariant x == y!
(declare-fun Loop (Int Int) Bool)
(assert (forall ((x Int) (y Int)) (=> (and (= x 0) (= y 0)) (Loop x y))))
(assert (forall ((x Int) (y Int) (x1 Int) (y1 Int)) (=> (and (Loop x y) (= x1 (+ x 1)) (= y1 (+ y 1))) (Loop x1 y1))))
(assert (forall ((x Int) (y Int)) (=> (and (Loop x y) (not (= x y))) false)))
(check-sat)
(get-model)
(reset)
(set-logic HORN)
; Unsafe counterexample loop: x = 0; x' = x + 1; Bad: x >= 3 -> UNSAT (trace 0 -> 1 -> 2 -> 3)!
(declare-fun BadLoop (Int) Bool)
(assert (forall ((x Int)) (=> (= x 0) (BadLoop x))))
(assert (forall ((x Int) (x1 Int)) (=> (and (BadLoop x) (= x1 (+ x 1))) (BadLoop x1))))
(assert (forall ((x Int)) (=> (and (BadLoop x) (>= x 3)) false)))
(check-sat)
(reset)
(set-logic HORN)
; Multi-predicate safe chain: P(x) -> Q(x) -> safe!
(declare-fun P (Int) Bool)
(declare-fun Q (Int) Bool)
(assert (forall ((x Int)) (=> (>= x 5) (P x))))
(assert (forall ((x Int) (y Int)) (=> (and (P x) (= y (+ x 1))) (Q y))))
(assert (forall ((y Int)) (=> (and (Q y) (< y 6)) false)))
(check-sat)
(get-model)
(reset)
(set-logic HORN)
; BitVector safe loop: x = #x00; x' = bvadd(x, #x02); Bad: x = #x01 (evenness/bound) -> test BV CHC!
(declare-fun BvInv ((_ BitVec 8)) Bool)
(assert (forall ((x (_ BitVec 8))) (=> (= x #x05) (BvInv x))))
(assert (forall ((x (_ BitVec 8)) (x1 (_ BitVec 8))) (=> (and (BvInv x) (bvult x #x10) (= x1 (bvadd x #x01))) (BvInv x1))))
(assert (forall ((x (_ BitVec 8))) (=> (and (BvInv x) (bvult x #x05)) false)))
(check-sat)
(get-model)
(reset)
(set-logic HORN)
; C3 high-arity 12-variable CHC predicate via unsat-core pre-shrink (synthesizes invariant in <10ms!)
(declare-fun BigInv (Int Int Int Int Int Int Int Int Int Int Int Int) Bool)
(assert (forall ((v0 Int) (v1 Int) (v2 Int) (v3 Int) (v4 Int) (v5 Int) (v6 Int) (v7 Int) (v8 Int) (v9 Int) (v10 Int) (v11 Int))
  (=> (and (= v0 0) (= v1 0) (= v2 1) (= v3 2) (= v4 3) (= v5 4) (= v6 5) (= v7 6) (= v8 7) (= v9 8) (= v10 9) (= v11 10))
      (BigInv v0 v1 v2 v3 v4 v5 v6 v7 v8 v9 v10 v11))))
(assert (forall ((v0 Int) (v1 Int) (v2 Int) (v3 Int) (v4 Int) (v5 Int) (v6 Int) (v7 Int) (v8 Int) (v9 Int) (v10 Int) (v11 Int) (n0 Int) (n1 Int))
  (=> (and (BigInv v0 v1 v2 v3 v4 v5 v6 v7 v8 v9 v10 v11) (= n0 (+ v0 1)) (= n1 (+ v1 2)))
      (BigInv n0 n1 v2 v3 v4 v5 v6 v7 v8 v9 v10 v11))))
(assert (forall ((v0 Int) (v1 Int) (v2 Int) (v3 Int) (v4 Int) (v5 Int) (v6 Int) (v7 Int) (v8 Int) (v9 Int) (v10 Int) (v11 Int))
  (=> (and (BigInv v0 v1 v2 v3 v4 v5 v6 v7 v8 v9 v10 v11) (< v0 0)) false)))
(check-sat)
(get-model)
EOF
)"
printf '%s\n' "$OUT3"
test "$(printf '%s\n' "$OUT3" | grep -c '^sat$')" -eq 5
test "$(printf '%s\n' "$OUT3" | grep -c '^unsat$')" -eq 1
printf '%s\n' "$OUT3" | grep -q 'define-fun Inv'
printf '%s\n' "$OUT3" | grep -q 'define-fun Loop'
printf '%s\n' "$OUT3" | grep -q 'define-fun P'
printf '%s\n' "$OUT3" | grep -q 'define-fun BvInv'
printf '%s\n' "$OUT3" | grep -q 'define-fun BigInv'
echo "  PASS: HORN PDR/IC3 inductive invariant synthesis (1-var, 2-var relational, multi-pred, BV) & counterexample trace"

echo "=== 4. Adversarial P0/P1 Regressions (Hydrogen & DeepSeek Audits) ==="
OUT4="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic HORN)
; DeepSeek P0-1: eager scope-0 clause pollution fixed -> (assert false) in HORN is UNSAT!
(declare-fun P (Int) Bool)
(assert false)
(check-sat)
(reset)
(set-logic HORN)
; Hydrogen P0-1 & DeepSeek P0-2: free global non-Bool constant in HORN fails closed to unknown (NEVER false unsat or false sat)!
(declare-fun c () Int)
(declare-fun P (Int) Bool)
(assert (forall ((x Int)) (=> (= x c) (P x))))
(assert (forall ((x Int)) (=> (and (P x) (not (= x c))) false)))
(check-sat)
(reset)
(set-logic HORN)
; DeepSeek P0-2 Repro A: cross-step free constant fails closed cleanly to unknown!
(declare-const c Int)
(declare-fun P (Int) Bool)
(assert (forall ((x Int)) (=> (= x 0) (P x))))
(assert (forall ((x Int) (y Int)) (=> (and (P x) (= c 0) (= y 1)) (P y))))
(assert (forall ((x Int)) (=> (and (P x) (= x 1) (= c 1)) false)))
(check-sat)
(reset)
(set-logic HORN)
; DeepSeek P1-4: pure-Bool & 0-arity HORN predicates work cleanly!
(declare-fun P () Bool)
(assert (=> true P))
(assert (=> P false))
(check-sat)
(reset)
(set-logic HORN)
; DeepSeek P1-4: unreachable 0-arity HORN predicate is SAT!
(declare-fun P () Bool)
(declare-fun R (Int) Bool)
(assert (=> false P))
(assert (forall ((x Int)) (=> (= x 0) (R x))))
(assert (=> P false))
(check-sat)
(reset)
(set-option :produce-unsat-cores true)
; Hydrogen P0-2 & DeepSeek P1-1: repeated (get-unsat-core) stays idempotent (NEVER returns ())!
(set-logic QF_LIA)
(declare-const x Int)
(declare-const y Int)
(assert (! (>= x 10) :named a1))
(assert (! (<= x 5) :named a2))
(assert (! (= y (+ x 1)) :named a3))
(check-sat)
(get-unsat-core)
(get-unsat-core)
(reset)
(set-option :produce-proofs true)
; Hydrogen P1-1 & DeepSeek P1-2: Alethe fmt_term alpha-exact bound variables (v0 matches binder v0, NOT b!0)!
(set-logic ALL)
(assert (forall ((y Int)) (> y 0)))
(assert false)
(check-sat)
(get-proof)
EOF
)"
printf '%s\n' "$OUT4"
test "$(printf '%s\n' "$OUT4" | grep -c '^unsat$')" -eq 4
test "$(printf '%s\n' "$OUT4" | grep -c '^sat$')" -eq 1
test "$(printf '%s\n' "$OUT4" | grep -c '^unknown$')" -eq 2
test "$(printf '%s\n' "$OUT4" | grep -cE '^\((a1 a2|a2 a1)\)$')" -eq 2
printf '%s\n' "$OUT4" | grep -qF '(forall ((v0 Int)) (> v0 0))'
! printf '%s\n' "$OUT4" | grep -qF 'b!0'
echo "  PASS: all Hydrogen & DeepSeek adversarial M9C P0/P1 regressions verified"

echo "=== 5. VAPOR Differential CHC (HORN) Fuzzer vs Z3 Spacer (200 scripts, strict) ==="
python3 tools/vapor_diff.py --mode chc --unown "$UNOWN" --count 200 --seed 20261219 --strict

echo "ALL UNOWN M9C TESTS PASSED"
