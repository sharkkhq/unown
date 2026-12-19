#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0 2>/dev/null || true

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNOWN="$ROOT/build/unown"
TMP="$(mktemp -d /tmp/opencode/unown_m2.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

echo "=== 1. Core QF_BOOL Operators, Right-Assoc =>, Chainable =, Distinct >= 3, ITE, Quoted Symbols ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BOOL)
(declare-const p Bool)
(declare-const q Bool)
(declare-const |r 1| Bool)
(declare-const |let| Bool)
; (=> false true false) == (=> false (=> true false)) == true!
(assert (=> false true false))
; chainable (= p q |r 1|)
(assert (= p q |r 1|))
; (ite p q (not |r 1|))
(assert (ite p q (not |r 1|)))
(assert p)
(assert |let|)
(check-sat)
(get-value (p q |r 1| (and p q) (distinct p q |r 1|) (xor p q)))
(get-model)
EOF
)"
printf '%s\n' "$OUT1"
printf '%s\n' "$OUT1" | grep -q '^sat$'
printf '%s\n' "$OUT1" | grep -qF '((p true) (q true) (|r 1| true) ((and p q) true) ((distinct p q |r 1|) false) ((xor p q) false))'
printf '%s\n' "$OUT1" | grep -q '(define-fun |r 1| () Bool true)'
printf '%s\n' "$OUT1" | grep -q '(define-fun |let| () Bool true)'
echo "  PASS: core Bool operators, right-assoc =>, chainable =, distinct>=3, reserved-word quoting, get-value & get-model"

echo "=== 2. Parallel let Shadowing, define-fun & Parametric define-sort ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BOOL)
(define-sort MyBool () Bool)
(declare-const x MyBool)
(declare-const y MyBool)
(define-fun iff ((a MyBool) (b MyBool)) MyBool (and (=> a b) (=> b a)))
(define-fun maj ((a Bool) (b Bool) (c Bool)) Bool (or (and a b) (and b c) (and a c)))
; Parallel let test: x=true, y=false -> in (let ((x (not x)) (y x)) (and (not x) y))
; inner x is false, inner y is OUTER x (true!) -> (and true true) == true!
(assert x)
(assert (not y))
(assert (let ((x (not x)) (y x)) (and (not x) y)))
(assert (iff (maj x y x) x))
(check-sat)
(push 1)
(assert (not (let ((x (not x)) (y x)) y)))
(check-sat)
(pop 1)
(check-sat)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 2
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 1
echo "  PASS: parallel let shadowing, define-fun, define-sort & incremental push/pop"

echo "=== 3. :named Assertions, get-unsat-core, check-sat-assuming, reset-assertions & reset ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BOOL)
(set-option :produce-unsat-cores true)
(declare-const a Bool)
(declare-const b Bool)
(declare-const c Bool)
(declare-const d Bool)
(assert (! (=> a b) :named h1))
(assert (! (=> b c) :named h2))
(assert (! a :named h3))
(assert (! (not c) :named h4))
(assert (! (or d (not d)) :named irrelevant))
(check-sat)
(get-unsat-core)
(reset-assertions)
; Verify :named symbol h1 can be cleanly re-used after reset-assertions!
(assert (! (=> a b) :named h1))
(check-sat-assuming (a (not b)))
(check-sat-assuming (a b))
; Verify push/pop + --check-drat re-enables DRAT verification at scope 0!
(reset)
(push 1)
(pop 1)
(declare-const z Bool)
(assert z)
(check-sat)
EOF
)"
printf '%s\n' "$OUT3"
CORE_LINE="$(printf '%s\n' "$OUT3" | sed -n '2p')"
printf '%s\n' "$CORE_LINE" | grep -q 'h1'
printf '%s\n' "$CORE_LINE" | grep -q 'h2'
printf '%s\n' "$CORE_LINE" | grep -q 'h3'
printf '%s\n' "$CORE_LINE" | grep -q 'h4'
if printf '%s\n' "$CORE_LINE" | grep -q 'irrelevant'; then
	echo "FAIL: unsat core included irrelevant assertion!"
	exit 1
fi
test "$(printf '%s\n' "$OUT3" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT3" | grep -c '^sat$')" -eq 2
printf '(push 1)\n(pop 1)\n(assert false)\n(check-sat)\n' | "$UNOWN" -smt2 --check-drat -in | grep -q '^unsat$'
echo "  PASS: minimal get-unsat-core, check-sat-assuming, reset-assertions, push/pop DRAT restore & reset"

echo "=== 4. Strict Sort Checking & Syntax Error Rejection ==="
for bad in \
	'(declare-const p Bool) (declare-const n Int) (assert (and p n))' \
	'(declare-const p Bool) (assert (not p p))' \
	'(declare-const p Bool) (declare-const n Int) (assert (= p n))' \
	'(declare-const p Bool) (assert undeclared_var)' \
	'(declare-const p Bool) (pop 1)' \
	'(declare-const p Bool) (assert (let ((x p) (x (not p))) x))' \
	'(declare-const p Bool) (assert (p))' \
	'(declare-const p Bool) (assert (! p))' \
	'(set-option :produce-models false) (declare-const p Bool) (assert p) (check-sat) (get-model)' \
	'(declare-const |false| Bool)' \
	'(assert (= ((_ extract 99 0) #b01) #b01))' \
	'(assert (= (bvcomp true false) #b1))' \
	'(assert (< true false))' \
	'(set-logic BOGUS_LOGIC)' \
	'(set-logic QF_BOOL) (set-logic QF_BOOL)' \
	'(echo "hi" extra)'
do
	if printf '%s\n' "$bad" | "$UNOWN" -smt2 -in > "$TMP/err.out" 2>&1; then
		echo "FAIL: expected error on: $bad"
		exit 1
	fi
	grep -q '(error ' "$TMP/err.out"
done
echo "  PASS: strict sort checking & malformed SMT-LIB2 rejection"

echo "=== 5. Deep 10,000-Nested AST & let Stack Safety (Zero Recursion Overflow!) ==="
python3 - <<'PY' | "$UNOWN" -smt2 -in > "$TMP/deep.out"
print("(set-logic QF_BOOL)")
print("(declare-const p Bool)")
print("(assert p)")
# 10,000 nested (not (not ... p ...)) -> even count => equivalent to p => sat!
print("(assert " + "(not " * 10000 + "p" + ")" * 10000 + ")")
print("(check-sat)")
# 10,001 nested (not ...) -> odd count => equivalent to (not p) => unsat!
print("(assert " + "(not " * 10001 + "p" + ")" * 10001 + ")")
print("(check-sat)")
PY
test "$(grep -c '^sat$' "$TMP/deep.out")" -eq 1
test "$(grep -c '^unsat$' "$TMP/deep.out")" -eq 1
echo "  PASS: 10,000-deep nested AST parsed, Tseitin-encoded & model-checked with zero stack overflow"

echo "=== 6. Non-Bool Theories Still Fail-Closed to unknown ==="
python3 "$ROOT/tools/vapor_diff.py" --mode smt2 --unown "$UNOWN" > "$TMP/smt_default.out"
cat "$TMP/smt_default.out"
grep -q '\[AGREE   \] bool_unsat: unsat' "$TMP/smt_default.out"
grep -q '\[AGREE   \] bool_sat: sat' "$TMP/smt_default.out"
grep -q '0 soundness_bugs, 0 errors' "$TMP/smt_default.out"
echo "  PASS: QF_BOOL solved & agreed with Z3; unsupported theories fail-closed with 0 bugs"

echo "=== 7. VAPOR Differential QF_BOOL Fuzzer vs Z3 (1,000 randomized incremental scripts + Z3 model cross-check) ==="
python3 "$ROOT/tools/vapor_diff.py" --mode bool --unown "$UNOWN" --count 1000
echo "ALL UNOWN M2 TESTS PASSED"
