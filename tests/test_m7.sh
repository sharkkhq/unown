#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0 2>/dev/null || true

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNOWN="$ROOT/build/unown"
TMP="$(mktemp -d /tmp/opencode/unown_m7.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

echo "=== 1. Univariate QF_NRA: Irrational Roots (sqrt(2), Cubic, Quartic), Multiple Roots & Unsat ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_NRA)
(declare-const x Real)
; sqrt(2): x^2 = 2 /\ x > 0
(assert (= (* x x) 2.0))
(assert (> x 0.0))
(check-sat)
(get-model)
(get-value (x (* x x) (> (* x x) 1.5) (< (* x x) 2.5)))
(reset-assertions)
; Cubic x^3 - 3x + 1 = 0 has 3 real irrational roots; unique root in (1, 2)
(assert (= (+ (* x x x) (- (* 3.0 x)) 1.0) 0.0))
(assert (< 1.0 x 2.0))
(check-sat)
(get-model)
(reset-assertions)
; Unsat quadratic: x^2 - 2x + 2 = 0 (discriminant < 0)
(assert (= (+ (* x x) (- (* 2.0 x)) 2.0) 0.0))
(check-sat)
(reset-assertions)
; Multiple root tangent: (x - 2)^2 * (x + 1) = 0 /\ x != 2 /\ x != -1 -> unsat
(assert (= (* (- x 2.0) (- x 2.0) (+ x 1.0)) 0.0))
(assert (not (= x 2.0)))
(assert (not (= x (- 1.0))))
(check-sat)
(reset-assertions)
; Quartic with 4 real roots: (x^2 - 2)(x^2 - 3) = 0 /\ x > 1.5 -> sqrt(3)
(assert (= (* (- (* x x) 2.0) (- (* x x) 3.0)) 0.0))
(assert (> x 1.5))
(check-sat)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 3
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 2
printf '%s\n' "$OUT1" | grep -qF '(root-obj (+ (* 1.0 (^ x 2)) (- 2.0)) 2)'
printf '%s\n' "$OUT1" | grep -qF '((* x x) 2.0)'
printf '%s\n' "$OUT1" | grep -qF '((> (* x x) 1.5) true)'
echo "  PASS: univariate QF_NRA Sturm root isolation, RealAlg (root-obj), multiple roots & unsat"

echo "=== 2. Multivariate QF_NRA: Sum-of-Squares, Bilinear Boxes & Incremental Linearization ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_NRA)
(declare-const x Real)
(declare-const y Real)
; Sum of squares < 0 -> unsat via unconditional square lower bound
(assert (< (+ (* x x) (* y y)) 0.0))
(check-sat)
(reset-assertions)
; Bilinear inequality inside finite box
(assert (>= x (- 3.0)))
(assert (<= x 0.0))
(assert (>= y (- 1.0)))
(assert (<= y 3.0))
(assert (< (+ (* x y) (* 3.0 x)) (- 10.0)))
(check-sat)
(get-value (x y (+ (* x y) (* 3.0 x))))
(reset-assertions)
; Circle boundary check: x^2 + y^2 <= 25 /\ x = 3 /\ y = 4 -> sat
(assert (<= (+ (* x x) (* y y)) 25.0))
(assert (= x 3.0))
(assert (= y 4.0))
(check-sat)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 1
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 2
echo "  PASS: multivariate QF_NRA sum-of-squares, bilinear boxes & exact verified models"

echo "=== 3. QF_NIA: Pythagorean Triple, Factorizations, Unsat Bounds & Incremental push/pop ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_NIA)
(declare-const a Int)
(declare-const b Int)
(declare-const c Int)
; Pythagorean triple a^2 + b^2 = c^2 with a >= 3, b >= 4, 0 <= c <= 6 -> (3, 4, 5)
(assert (= (+ (* a a) (* b b)) (* c c)))
(assert (>= a 3))
(assert (>= b 4))
(assert (>= c 0))
(assert (<= c 6))
(check-sat)
(get-value (a b c))
(reset-assertions)
; Integer factorization a * b = 15, a > 1, b > 1
(assert (= (* a b) 15))
(assert (> a 1))
(assert (> b 1))
(check-sat)
(get-value (a b (* a b)))
(push 1)
; Prime 13 has no factorization with a > 1, b > 1!
(reset-assertions)
(assert (= (* a b) 13))
(assert (> a 1))
(assert (> b 1))
(assert (<= a 13))
(assert (<= b 13))
(check-sat)
(reset-assertions)
; Incremental push/pop over QF_NIA
(assert (>= a 0))
(assert (<= a 6))
(assert (>= b 0))
(assert (<= b 6))
(assert (= (* a b) 12))
(check-sat)
(push 1)
(assert (= a 5))
(check-sat)
(pop 1)
(check-sat)
EOF
)"
printf '%s\n' "$OUT3"
printf '%s\n' "$OUT3" | grep -qF '((a 3) (b 4) (c 5))'
printf '%s\n' "$OUT3" | grep -qF '((* a b) 15)'
test "$(printf '%s\n' "$OUT3" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT3" | grep -c '^sat$')" -eq 4
echo "  PASS: QF_NIA Pythagorean triple, factorization, primality unsat & push/pop"

echo "=== 4. Fail-Closed Discipline: Symbolic / 0 & Non-Constant div/mod Return unknown ==="
OUT4="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_NRA)
(declare-const x Real)
(declare-const y Real)
(assert (= (/ x y) 1.0))
(check-sat)
(reset)
(set-logic QF_NIA)
(declare-const a Int)
(declare-const b Int)
(assert (= (div a b) 2))
(check-sat)
EOF
)"
printf '%s\n' "$OUT4"
test "$(printf '%s\n' "$OUT4" | tr '\n' ' ')" = "unknown unknown "
echo "  PASS: symbolic Real division and non-constant Int div fail closed cleanly"

echo "=== 5. VAPOR Differential QF_NRA & QF_NIA Fuzzers vs Z3 (1,000 + 1,000 scripts) ==="
python3 "$ROOT/tools/vapor_diff.py" --mode nra --unown "$UNOWN" --count 1000
python3 "$ROOT/tools/vapor_diff.py" --mode nia --unown "$UNOWN" --count 1000
echo "ALL UNOWN M7 TESTS PASSED"
