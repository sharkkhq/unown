#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0 2>/dev/null || true

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNOWN="$ROOT/build/unown"
TMP="$(mktemp -d /tmp/opencode/unown_m6.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

echo "=== 1. QF_LRA & QF_RDL: Strict Bounds, Exact Rationals, Farkas Unsat & Chainable Comparisons ==="
OUT1="$("$UNOWN" -smt2 --check-drat -in <<'EOF'
(set-logic QF_LRA)
(declare-const x Real)
(declare-const y Real)
(declare-const z Real)
; Strict open interval + exact rational equation
(assert (< 0 x y 1))
(assert (= (+ (* 3 x) (* 2 y)) (/ 5 2)))
(check-sat)
(get-value (x y (+ (* 3 x) (* 2 y))))
(reset-assertions)
; Strict Farkas infeasibility: x + y >= 5, x <= 2, y < 3
(assert (>= (+ x y) 5))
(assert (<= x 2))
(assert (< y 3))
(check-sat)
(reset-assertions)
; Difference logic negative cycle: x - y <= -1, y - z <= -1, z - x <= 1
(assert (<= (- x y) (- 1)))
(assert (<= (- y z) (- 1)))
(assert (<= (- z x) 1))
(check-sat)
EOF
)"
printf '%s\n' "$OUT1"
printf '%s\n' "$OUT1" | grep -q '^sat$'
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 2
echo "  PASS: QF_LRA/QF_RDL strict bounds, exact rationals, Farkas unsat & chainable comparisons"

echo "=== 2. QF_LIA & QF_IDL: GCD Unsat, Gomory/Diophantine, Euclidean div/mod, abs & (_ divisible n) ==="
OUT2="$("$UNOWN" -smt2 --check-drat -in <<'EOF'
(set-logic QF_LIA)
(declare-const a Int)
(declare-const b Int)
(declare-const c Int)
; GCD infeasibility: 2a + 4b = 3
(assert (= (+ (* 2 a) (* 4 b)) 3))
(check-sat)
(reset-assertions)
; Diophantine / Gomory: 3a + 5b = 1, 10 <= a <= 20
(assert (= (+ (* 3 a) (* 5 b)) 1))
(assert (<= 10 a 20))
(check-sat)
(get-value (a b (+ (* 3 a) (* 5 b))))
(reset-assertions)
; Exact SMT-LIB 2.6 Euclidean div/mod across all 4 sign combinations!
(assert (= (div 7 3) 2))
(assert (= (mod 7 3) 1))
(assert (= (div (- 7) 3) (- 3)))
(assert (= (mod (- 7) 3) 2))
(assert (= (div 7 (- 3)) (- 2)))
(assert (= (mod 7 (- 3)) 1))
(assert (= (div (- 7) (- 3)) 3))
(assert (= (mod (- 7) (- 3)) 2))
; Symbolic div/mod & abs & divisible
(assert (= (abs a) 13))
(assert (< a 0))
(assert (= (div a 5) (- 3)))
(assert (= (mod a 5) 2))
(assert ((_ divisible 17) b))
(assert (> b 100))
(assert (< b 120))
(check-sat)
(get-value (a b))
(reset-assertions)
; Unsatisfiable divisible
(assert ((_ divisible 6) c))
(assert (= (mod c 2) 1))
(check-sat)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 2
printf '%s\n' "$OUT2" | grep -qF '(a (- 13))'
printf '%s\n' "$OUT2" | grep -qF '(b 102)'
echo "  PASS: QF_LIA GCD, Diophantine, all-4-signs Euclidean div/mod, abs & (_ divisible n)"

echo "=== 3. Arbitrary-Precision >64-Bit BigInt/BigRat & Huge (_ divisible 10^25) ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_LIA)
(declare-const big Int)
(assert (= big (+ 10000000000000000000000000000000000000000 123456789012345678901234567890)))
(assert (> big 10000000000000000000000000000000000000000))
(check-sat)
(get-value (big))
(reset-assertions)
(assert ((_ divisible 10000000000000000000000000) big))
(assert (> big 0))
(assert (< big 10000000000000000000000000))
(check-sat)
EOF
)"
printf '%s\n' "$OUT3"
printf '%s\n' "$OUT3" | grep -q '^sat$'
printf '%s\n' "$OUT3" | grep -qF '(big 10000000000123456789012345678901234567890)'
printf '%s\n' "$OUT3" | grep -q '^unsat$'
echo "  PASS: 40+ digit BigInt arithmetic & huge (_ divisible 10^25)"

echo "=== 4. Mixed QF_LIRA (to_real, to_int, is_int, Int->Real Coercion & Arithmetic ITE) ==="
OUT4="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_LIRA)
(declare-const r Real)
(declare-const k Int)
(declare-const c Bool)
(assert (> r (- 3.5)))
(assert (< r (- 3.1)))
(assert (= k (to_int r)))
(assert (not (is_int r)))
(assert (= (ite c (+ r 1) (- r 1)) (+ r 1)))
(check-sat)
(get-value (k (is_int r) c))
(reset-assertions)
; Floor boundary unsat: to_int(r) == 3 requires 3 <= r < 4
(assert (= (to_int r) 3))
(assert (or (< r 3) (>= r 4)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT4"
printf '%s\n' "$OUT4" | grep -q '^sat$'
printf '%s\n' "$OUT4" | grep -qF '(k (- 4))'
printf '%s\n' "$OUT4" | grep -qF '((is_int r) false)'
printf '%s\n' "$OUT4" | grep -q '^unsat$'
echo "  PASS: QF_LIRA to_real/to_int/is_int, negative floor (-3.x -> -4), coercion & ITE"

echo "=== 5. Incremental push/pop, check-sat-assuming, :named get-unsat-core, distinct & get-model ==="
OUT5="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_LIA)
(set-option :produce-unsat-cores true)
(declare-const x Int)
(declare-const y Int)
(declare-const z Int)
(assert (! (distinct x y z) :named d3))
(assert (! (>= x 1) :named lo_x))
(assert (! (<= x 2) :named hi_x))
(assert (! (>= y 1) :named lo_y))
(assert (! (<= y 2) :named hi_y))
(assert (! (>= z 1) :named lo_z))
(assert (! (<= z 2) :named hi_z))
(check-sat)
(get-unsat-core)
(reset-assertions)
(assert (>= x 0))
(push 1)
(assert (< x 0))
(check-sat)
(pop 1)
(check-sat-assuming ((<= x 5) (>= x 5)))
(get-value (x))
(get-model)
EOF
)"
printf '%s\n' "$OUT5"
test "$(printf '%s\n' "$OUT5" | grep -c '^unsat$')" -eq 2
printf '%s\n' "$OUT5" | grep -q '^sat$'
printf '%s\n' "$OUT5" | grep -qF '(x 5)'
printf '%s\n' "$OUT5" | grep -qF '(define-fun x () Int 5)'
echo "  PASS: pigeonhole distinct, unsat core, push/pop, check-sat-assuming & get-model"

echo "=== 6. M7 Nonlinear (* x y), Division by 0 & Mixed BV+Int Fail-Closed Discipline ==="
OUT6="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_NIA)
(declare-const x Int)
(declare-const y Int)
(assert (= (* x y) 6))
(check-sat)
(reset)
(set-logic QF_LRA)
(declare-const r Real)
(assert (= (/ r 0.0) 1.0))
(check-sat)
(reset)
(set-logic ALL)
(declare-const n Int)
(declare-const b (_ BitVec 8))
(assert (and (> n 0) (= b #x2a)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT6"
test "$(printf '%s\n' "$OUT6" | tr '\n' ' ')" = "sat unknown unknown "
echo "  PASS: nonlinear QF_NIA solved, div-by-0 & mixed BV+Int fail closed cleanly to unknown"

echo "=== 6b. Hydrogen Audit Regression (Nonlinear check-sat-assuming Must Not Poison Later check-sat) ==="
OUT6B="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic ALL)
(declare-const x Int)
(declare-const y Int)
(assert (= (+ x y) 6))
(check-sat-assuming ((= (* x y) 6)))
(check-sat)
(get-value (x y (= (+ x y) 6)))
EOF
)"
printf '%s\n' "$OUT6B"
printf '%s\n' "$OUT6B" | head -n 2 | tr '\n' ' ' | grep -qx 'unsat sat '
printf '%s\n' "$OUT6B" | grep -qF '((= (+ x y) 6) true)'
echo "  PASS: nonlinear assumption solved without poisoning subsequent linear check-sat"

echo "=== 7. VAPOR Differential QF_LRA & QF_LIA/LIRA Fuzzers vs Z3 (1,000 + 1,000 scripts + Z3 model check) ==="
python3 "$ROOT/tools/vapor_diff.py" --mode lra --unown "$UNOWN" --count 1000 --strict
python3 "$ROOT/tools/vapor_diff.py" --mode lia --unown "$UNOWN" --count 1000
echo "ALL UNOWN M6 TESTS PASSED"
