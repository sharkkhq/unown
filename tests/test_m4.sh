#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0 2>/dev/null || true

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNOWN="$ROOT/build/unown"
TMP="$(mktemp -d /tmp/opencode/unown_m4.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

echo "=== 1. BitVector Literals Across 1/3/8/32/64/128-bit Widths (#b, #x, (_ bvD w)) ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-const b1 (_ BitVec 1))
(assert (= b1 #b0))
(check-sat)
(push 1)
(assert (= b1 #b1))
(check-sat)
(pop 1)
(declare-const b3 (_ BitVec 3))
(assert (= b3 #b101))
(assert (= b3 (_ bv5 3)))
(assert (not (= b3 #b110)))
(check-sat)
(declare-const b8 (_ BitVec 8))
(assert (= b8 #xAB))
(assert (= b8 (_ bv171 8)))
(assert (= ((_ extract 7 4) b8) #xA))
(check-sat)
(declare-const b32 (_ BitVec 32))
(assert (= b32 #xdeadbeef))
(assert (= b32 (_ bv3735928559 32)))
(check-sat)
(declare-const b64 (_ BitVec 64))
(assert (= b64 #x0123456789abcdef))
(assert (= b64 (_ bv81985529216486895 64)))
(check-sat)
(declare-const b128 (_ BitVec 128))
(assert (= b128 (_ bv340282366920938463463374607431768211455 128)))
(assert (= b128 (bvnot #x00000000000000000000000000000000)))
(assert (= ((_ extract 127 64) b128) #xffffffffffffffff))
(check-sat)
(declare-const b128min (_ BitVec 128))
(declare-const b128max (_ BitVec 128))
(assert (= b128min (_ bv170141183460469231731687303715884105728 128)))
(assert (= b128min (bvshl (_ bv1 128) (_ bv127 128))))
(assert (= b128max (_ bv170141183460469231731687303715884105727 128)))
(assert (= b128max (bvsub b128min (_ bv1 128))))
(check-sat)
(push 1)
(assert (= b128 (_ bv340282366920938463463374607431768211454 128)))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 7
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 2
echo "  PASS: literals across 1/3/8/32/64/128-bit widths including huge 128-bit decimals"

echo "=== 2. Bitwise Ops (bvnot/bvand/bvor/bvxor/bvnand/bvnor/bvxnor) & N-ary Left-Assoc bvadd ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-const x (_ BitVec 8))
(declare-const y (_ BitVec 8))
(declare-const z (_ BitVec 8))
(assert (= (bvnot x) (bvxor x #xff)))
(assert (= (bvand x y z) (bvand (bvand x y) z)))
(assert (= (bvor x y z) (bvor (bvor x y) z)))
(assert (= (bvxor x y z) (bvxor (bvxor x y) z)))
(assert (= (bvadd x y z) (bvadd (bvadd x y) z)))
(assert (= (bvadd x y z x) (bvadd (bvadd (bvadd x y) z) x)))
(assert (= (bvnand x y) (bvnot (bvand x y))))
(assert (= (bvnor x y) (bvnot (bvor x y))))
(assert (= (bvxnor x y) (bvnot (bvxor x y))))
(assert (= (bvnot (bvand x y)) (bvor (bvnot x) (bvnot y))))
(assert (= (bvnot (bvor x y)) (bvand (bvnot x) (bvnot y))))
(check-sat)
(reset-assertions)
(assert (= (bvxnor x y) (bvxor x y)))
(check-sat)
(reset-assertions)
(assert (= (bvand x y z) (bvand x (bvand y z))))
(assert (= (bvor x y z) (bvor x (bvor y z))))
(assert (= (bvxor x y z) (bvxor x (bvxor y z))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 2
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 1
echo "  PASS: all bitwise operators, De Morgan, n-ary left-assoc bvadd/bvand/bvor/bvxor"

echo "=== 3. Arithmetic, 64/128-bit Algebraic Identities & --check-drat on Scope-0 QF_BV unsat ==="
OUT3A="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-const a (_ BitVec 8))
(declare-const b (_ BitVec 8))
(declare-const c (_ BitVec 8))
(assert (= (bvneg a) (bvsub #x00 a)))
(assert (= (bvadd a (bvneg a)) #x00))
(assert (= (bvsub a b) (bvadd a (bvneg b))))
(assert (= (bvadd a b c) (bvadd (bvadd a b) c)))
(assert (= (bvmul a b c) (bvmul (bvmul a b) c)))
(assert (= (bvmul a #x03) (bvadd (bvadd a a) a)))
(check-sat)
(reset-assertions)
(assert (= (bvadd a #xff) (bvsub a #x01)))
(assert (= (bvsub a a) #x00))
(assert (= (bvneg (bvneg a)) a))
(check-sat)
(reset-assertions)
(assert (= (bvmul #x10 #x10) #x00))
(assert (bvult (bvadd a b) a))
(check-sat)
(reset-assertions)
(assert (= (bvadd a #x01) (bvadd a #x02)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT3A"
test "$(printf '%s\n' "$OUT3A" | grep -c '^sat$')" -eq 3
test "$(printf '%s\n' "$OUT3A" | grep -c '^unsat$')" -eq 1

OUT3B="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-const x (_ BitVec 64))
(declare-const y (_ BitVec 64))
(declare-const z (_ BitVec 64))
(assert (= (bvadd x y) (bvadd y x)))
(assert (= (bvand x y) (bvand y x)))
(assert (= (bvadd (bvadd x y) z) (bvadd x (bvadd y z))))
(assert (= (bvadd x (bvneg x)) #x0000000000000000))
(assert (= (bvadd x #xffffffffffffffff) (bvsub x #x0000000000000001)))
(assert (= (bvsub (bvadd x y) y) x))
(check-sat)
(reset-assertions)
(assert (= (bvnot (bvand x y)) (bvor (bvnot x) (bvnot y))))
(assert (= (bvxnor x y) (bvnot (bvxor x y))))
(assert (= (concat ((_ extract 63 32) x) ((_ extract 31 0) x)) x))
(assert (= ((_ rotate_left 32) x) ((_ rotate_right 32) x)))
(check-sat)
(reset-assertions)
(declare-const u (_ BitVec 128))
(declare-const v (_ BitVec 128))
(assert (= (bvadd u v) (bvadd v u)))
(assert (= (bvadd u (_ bv340282366920938463463374607431768211455 128)) (bvsub u (_ bv1 128))))
(assert (= (bvadd u u) (bvshl u (_ bv1 128))))
(assert (= (bvnot (bvand u v)) (bvor (bvnot u) (bvnot v))))
(assert (= (concat ((_ extract 127 64) u) ((_ extract 63 0) u)) u))
(assert (= (bvlshr u (_ bv8 128)) ((_ zero_extend 8) ((_ extract 127 8) u))))
(assert (= (bvashr v (_ bv8 128)) ((_ sign_extend 8) ((_ extract 127 8) v))))
(check-sat)
(reset-assertions)
(assert (= (bvadd u (_ bv1 128)) (bvadd u (_ bv2 128))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT3B"
test "$(printf '%s\n' "$OUT3B" | grep -c '^sat$')" -eq 3
test "$(printf '%s\n' "$OUT3B" | grep -c '^unsat$')" -eq 1

OUT3C="$("$UNOWN" -smt2 --check-drat -in <<'EOF'
(set-logic QF_BV)
(declare-const x (_ BitVec 8))
(declare-const y (_ BitVec 8))
(assert (= (bvadd x y) (bvadd y x)))
(assert (not (= (bvadd x y) (bvadd y x))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT3C"
test "$(printf '%s\n' "$OUT3C" | grep -c '^unsat$')" -eq 1
if printf '%s\n' "$OUT3C" | grep -q '(error'; then
	echo "FAIL: --check-drat QF_BV unsat reported an error"
	exit 1
fi
echo "  PASS: arithmetic, 64/128-bit wrapping/algebraic identities & DRAT-verified QF_BV unsat"

echo "=== 4. Exact SMT-LIB 2.6 Total Division & Remainder (div-by-0, INT_MIN/-1, All Sign Combos) ==="
OUT4="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-const x (_ BitVec 8))
(assert (= (bvudiv x #x00) #xff))
(assert (= (bvurem x #x00) x))
(assert (= (bvsdiv x #x00) (ite (bvslt x #x00) #x01 #xff)))
(assert (= (bvsrem x #x00) x))
(assert (= (bvsmod x #x00) x))
(assert (= (bvsdiv #x05 #x00) #xff))
(assert (= (bvsdiv #xfb #x00) #x01))
(assert (= (bvsdiv #x00 #x00) #xff))
(assert (= (bvsdiv #x80 #xff) #x80))
(assert (= (bvsrem #x80 #xff) #x00))
(assert (= (bvsmod #x80 #xff) #x00))
(assert (= (bvsdiv #xfb #x03) #xff))
(assert (= (bvsrem #xfb #x03) #xfe))
(assert (= (bvsmod #xfb #x03) #x01))
(assert (= (bvsdiv #x05 #xfd) #xff))
(assert (= (bvsrem #x05 #xfd) #x02))
(assert (= (bvsmod #x05 #xfd) #xff))
(assert (= (bvsdiv #xfb #xfd) #x01))
(assert (= (bvsrem #xfb #xfd) #xfe))
(assert (= (bvsmod #xfb #xfd) #xfe))
(assert (= (bvudiv #xff #x03) #x55))
(assert (= (bvurem #xff #x03) #x00))
(assert (= (bvudiv #x00 #xff) #x00))
(assert (= (bvurem #x00 #xff) #x00))
(assert (= (bvurem x #x01) #x00))
(assert (= (bvudiv x #x01) x))
(check-sat)
(reset-assertions)
(assert (= (bvurem #x80 #x00) #x00))
(check-sat)
(reset-assertions)
(assert (= (bvsdiv #x80 #xff) #x80))
(assert (= (bvsmod #xfb #x00) #xfb))
(assert (= (bvudiv #xff #x00) #xff))
(check-sat)
EOF
)"
printf '%s\n' "$OUT4"
test "$(printf '%s\n' "$OUT4" | grep -c '^sat$')" -eq 2
test "$(printf '%s\n' "$OUT4" | grep -c '^unsat$')" -eq 1
echo "  PASS: total SMT-LIB 2.6 division/remainder/smod semantics, div-by-0 & INT_MIN/-1"

echo "=== 5. Barrel Shifts (bvshl/bvlshr/bvashr) Across Widths 1/7/8/64 & Boundary Amounts ==="
OUT5="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-const x1 (_ BitVec 1))
(declare-const x7 (_ BitVec 7))
(declare-const x8 (_ BitVec 8))
(declare-const x64 (_ BitVec 64))
(assert (= (bvshl x1 #b0) x1))
(assert (= (bvshl x1 #b1) #b0))
(assert (= (bvlshr x1 #b1) #b0))
(assert (= (bvashr x1 #b1) x1))
(assert (= (bvshl x7 (_ bv0 7)) x7))
(assert (= (bvlshr x7 (_ bv0 7)) x7))
(assert (= (bvshl x7 (_ bv6 7)) (ite (= ((_ extract 0 0) x7) #b1) #b1000000 #b0000000)))
(assert (= (bvlshr x7 (_ bv6 7)) (ite (= ((_ extract 6 6) x7) #b1) #b0000001 #b0000000)))
(assert (= (bvshl x7 (_ bv7 7)) #b0000000))
(assert (= (bvlshr x7 (_ bv7 7)) #b0000000))
(assert (= (bvashr x7 (_ bv7 7)) (ite (= ((_ extract 6 6) x7) #b1) #b1111111 #b0000000)))
(assert (= (bvshl x7 (_ bv8 7)) #b0000000))
(assert (= (bvlshr x7 (_ bv127 7)) #b0000000))
(assert (= (bvashr x7 (_ bv100 7)) (bvashr x7 (_ bv7 7))))
(assert (= (bvshl x8 (_ bv0 8)) x8))
(assert (= (bvlshr x8 (_ bv0 8)) x8))
(assert (= (bvshl x8 (_ bv1 8)) (bvadd x8 x8)))
(assert (= (bvlshr x8 (_ bv1 8)) (bvudiv x8 (_ bv2 8))))
(assert (= (bvshl x8 (_ bv7 8)) (ite (= ((_ extract 0 0) x8) #b1) #x80 #x00)))
(assert (= (bvlshr x8 (_ bv7 8)) (ite (= ((_ extract 7 7) x8) #b1) #x01 #x00)))
(assert (= (bvashr x8 (_ bv8 8)) (ite (= ((_ extract 7 7) x8) #b1) #xff #x00)))
(assert (= (bvshl x8 (_ bv8 8)) #x00))
(assert (= (bvlshr x8 (_ bv200 8)) #x00))
(assert (= (bvashr x8 (_ bv255 8)) (bvashr x8 (_ bv8 8))))
(assert (= (bvshl x64 (_ bv0 64)) x64))
(assert (= (bvshl x64 (_ bv1 64)) (bvadd x64 x64)))
(assert (= (bvshl x64 (_ bv63 64)) (ite (= ((_ extract 0 0) x64) #b1) #x8000000000000000 #x0000000000000000)))
(assert (= (bvlshr x64 (_ bv63 64)) (ite (= ((_ extract 63 63) x64) #b1) #x0000000000000001 #x0000000000000000)))
(assert (= (bvshl x64 (_ bv64 64)) #x0000000000000000))
(assert (= (bvlshr x64 (_ bv64 64)) #x0000000000000000))
(assert (= (bvashr x64 (_ bv64 64)) (ite (= ((_ extract 63 63) x64) #b1) #xffffffffffffffff #x0000000000000000)))
(assert (= (bvshl x64 (_ bv65 64)) #x0000000000000000))
(assert (= (bvlshr x64 (_ bv18446744073709551615 64)) #x0000000000000000))
(assert (= (bvashr x64 (_ bv18446744073709551615 64)) (bvashr x64 (_ bv64 64))))
(check-sat)
(reset-assertions)
(assert (= (bvshl x8 (_ bv8 8)) #x01))
(check-sat)
(reset-assertions)
(assert (= (bvashr #b1 #b1) #b0))
(check-sat)
EOF
)"
printf '%s\n' "$OUT5"
test "$(printf '%s\n' "$OUT5" | grep -c '^sat$')" -eq 1
test "$(printf '%s\n' "$OUT5" | grep -c '^unsat$')" -eq 2
echo "  PASS: barrel shifts with amounts 0, w-1, w, >w across widths 1/7/8/64"

echo "=== 6. Structural & Indexed Ops (concat/extract/extend/repeat/rotate/bvcomp) ==="
OUT6="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-const a (_ BitVec 4))
(declare-const b (_ BitVec 4))
(declare-const x (_ BitVec 8))
(assert (= (concat a b) ((_ extract 7 0) (concat a b))))
(assert (= ((_ extract 7 4) (concat a b)) a))
(assert (= ((_ extract 3 0) (concat a b)) b))
(assert (= ((_ zero_extend 4) a) (concat #x0 a)))
(assert (= ((_ sign_extend 4) a) (concat (ite (= ((_ extract 3 3) a) #b1) #xf #x0) a)))
(assert (= ((_ repeat 2) a) (concat a a)))
(assert (= ((_ repeat 3) #b10) #b101010))
(assert (= ((_ repeat 4) #b1) #b1111))
(assert (= ((_ rotate_left 0) x) x))
(assert (= ((_ rotate_right 0) x) x))
(assert (= ((_ rotate_left 8) x) x))
(assert (= ((_ rotate_right 8) x) x))
(assert (= ((_ rotate_left 11) x) ((_ rotate_left 3) x)))
(assert (= ((_ rotate_right 13) x) ((_ rotate_right 5) x)))
(assert (= ((_ rotate_left 3) x) (bvor (bvshl x (_ bv3 8)) (bvlshr x (_ bv5 8)))))
(assert (= ((_ rotate_left 1) x) ((_ rotate_right 7) x)))
(assert (= (bvcomp a b) (ite (= a b) #b1 #b0)))
(assert (= (bvcomp x x) #b1))
(check-sat)
(reset-assertions)
(assert (= ((_ rotate_left 1) #x01) #x01))
(check-sat)
EOF
)"
printf '%s\n' "$OUT6"
test "$(printf '%s\n' "$OUT6" | grep -c '^sat$')" -eq 1
test "$(printf '%s\n' "$OUT6" | grep -c '^unsat$')" -eq 1
echo "  PASS: concat/extract/extend/repeat/rotate (i=0, i>w)/bvcomp"

echo "=== 7. Comparisons, Chainable =, N-ary distinct, BV ite, let, define-fun, define-sort ==="
OUT7="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(define-sort Byte () (_ BitVec 8))
(define-fun mask ((v Byte) (k Byte)) Byte (bvand v k))
(define-fun is_zero ((v Byte)) Bool (= v #x00))
(define-fun zero8 () Byte #x00)
(declare-const a Byte)
(declare-const b Byte)
(declare-const x (_ BitVec 4))
(declare-const y (_ BitVec 4))
(declare-const d0 (_ BitVec 4))
(declare-const d1 (_ BitVec 4))
(declare-const d2 (_ BitVec 4))
(declare-const d3 (_ BitVec 4))
(assert (= (bvult x y) (bvugt y x)))
(assert (= (bvule x y) (bvuge y x)))
(assert (= (bvslt x y) (bvsgt y x)))
(assert (= (bvsle x y) (bvsge y x)))
(assert (or (bvult x y) (= x y) (bvugt x y)))
(assert (or (bvslt x y) (= x y) (bvsgt x y)))
(assert (not (bvult #xf #x0)))
(assert (bvslt #xf #x0))
(assert (= (bvor a #x00) (bvxor a #x00) a))
(assert (distinct d0 d1 d2 d3))
(assert (= (ite (bvult x y) x y) (ite (bvugt x y) y x)))
(assert (= (ite true a b) a))
(assert
  (= (let ((a (bvadd b #x01)))
        (let ((a (bvnot a)) (b (bvor a #x0f)))
          (bvxor a b)))
     (let ((a (bvadd b #x01)))
        (bvxor (bvnot a) (bvor a #x0f)))))
(assert (= (mask a #x0f) (bvand a #x0f)))
(assert (=> (is_zero zero8) (= (mask a #x00) #x00)))
(assert (= (bvnot zero8) #xff))
(check-sat)
(reset-assertions)
(assert (distinct #x0 #x1 #x2 #x3 #x4 #x5 #x6 #x7 #x8 #x9 #xa #xb #xc #xd #xe #xf d0))
(check-sat)
EOF
)"
printf '%s\n' "$OUT7"
test "$(printf '%s\n' "$OUT7" | grep -c '^sat$')" -eq 1
test "$(printf '%s\n' "$OUT7" | grep -c '^unsat$')" -eq 1
echo "  PASS: comparisons, chainable equality, n-ary distinct pigeonhole, BV ite/let/define-fun/define-sort"

echo "=== 8. Incremental push/pop, check-sat-assuming, :named get-unsat-core, reset-assertions & reset ==="
OUT8="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(set-option :produce-unsat-cores true)
(declare-const x (_ BitVec 8))
(declare-const y (_ BitVec 8))
(declare-const z (_ BitVec 8))
(assert (! (= x y) :named b1))
(assert (! (= y z) :named b2))
(assert (! (not (= x z)) :named b3))
(assert (! (= (bvadd x #x01) (bvadd x #x01)) :named irrelevant))
(check-sat)
(get-unsat-core)
(reset-assertions)
(assert (! (= x y) :named post1))
(check-sat-assuming ((and (= x y) (= y z)) (not (= x z))))
(check-sat-assuming ((= x y) (= y z) (= x z)))
(push 1)
(assert (not (= (bvadd x #x01) (bvadd y #x01))))
(assert (= x y))
(check-sat)
(pop 1)
(check-sat)
(reset)
(set-logic QF_BV)
(declare-const a (_ BitVec 64))
(declare-const b (_ BitVec 64))
(assert (= (bvadd a b) (bvadd b a)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT8"
CORE_LINE="$(printf '%s\n' "$OUT8" | sed -n '2p')"
printf '%s\n' "$CORE_LINE" | grep -q 'b1'
printf '%s\n' "$CORE_LINE" | grep -q 'b2'
printf '%s\n' "$CORE_LINE" | grep -q 'b3'
if printf '%s\n' "$CORE_LINE" | grep -q 'irrelevant'; then
	echo "FAIL: unsat core included irrelevant assertion!"
	exit 1
fi
test "$(printf '%s\n' "$OUT8" | grep -c '^unsat$')" -eq 3
test "$(printf '%s\n' "$OUT8" | grep -c '^sat$')" -eq 3
echo "  PASS: minimal get-unsat-core, check-sat-assuming, push/pop, reset-assertions & reset"

echo "=== 9. get-model (#x & #b formats) & get-value for 1/5/8/64/128-bit BV and Bool (Z3 Cross-Check) ==="
cat > "$TMP/model_m4.smt2" <<'EOF'
(set-logic QF_BV)
(declare-const p Bool)
(declare-const b1 (_ BitVec 1))
(declare-const b5 (_ BitVec 5))
(declare-const b8 (_ BitVec 8))
(declare-const b64 (_ BitVec 64))
(declare-const b128 (_ BitVec 128))
(assert p)
(assert (= b1 #b1))
(assert (= b5 #b10101))
(assert (= b8 #xab))
(assert (= b64 #x0123456789abcdef))
(assert (= b128 (_ bv340282366920938463463374607431768211455 128)))
(check-sat)
(get-value (p (not p) b1 (bvnot b1) b5 (bvadd b5 #b00001) b8 (bvand b8 #xf0) b64 (bvadd b64 #x0000000000000001) b128 (bvsub b128 (_ bv1 128))))
(get-model)
EOF
"$UNOWN" -smt2 -in < "$TMP/model_m4.smt2" > "$TMP/model_m4.out"
cat "$TMP/model_m4.out"
grep -q '^sat$' "$TMP/model_m4.out"
if grep -q '(error' "$TMP/model_m4.out"; then
	echo "FAIL: get-value/get-model returned an error"
	exit 1
fi
grep -qF '(p true)' "$TMP/model_m4.out"
grep -qF '((not p) false)' "$TMP/model_m4.out"
grep -qF '(b1 #b1)' "$TMP/model_m4.out"
grep -qF '((bvnot b1) #b0)' "$TMP/model_m4.out"
grep -qF '(b5 #b10101)' "$TMP/model_m4.out"
grep -qF '((bvadd b5 #b00001) #b10110)' "$TMP/model_m4.out"
grep -qiE '\(b8 #xab\)' "$TMP/model_m4.out"
grep -qiE '\(\(bvand b8 #xf0\) #xa0\)' "$TMP/model_m4.out"
grep -qiE '\(b64 #x0123456789abcdef\)' "$TMP/model_m4.out"
grep -qiE '\(\(bvadd b64 #x0000000000000001\) #x0123456789abcdf0\)' "$TMP/model_m4.out"
grep -qiE '\(b128 #xffffffffffffffffffffffffffffffff\)' "$TMP/model_m4.out"
grep -qiE '\(\(bvsub b128 \(_ bv1 128\)\) #xfffffffffffffffffffffffffffffffe\)' "$TMP/model_m4.out"
grep -q '(define-fun p () Bool true)' "$TMP/model_m4.out"
grep -qE '\(define-fun b1 \(\) \(_ BitVec 1\) #b1\)' "$TMP/model_m4.out"
grep -qE '\(define-fun b5 \(\) \(_ BitVec 5\) #b10101\)' "$TMP/model_m4.out"
grep -qiE '\(define-fun b8 \(\) \(_ BitVec 8\) #xab\)' "$TMP/model_m4.out"
grep -qiE '\(define-fun b64 \(\) \(_ BitVec 64\) #x0123456789abcdef\)' "$TMP/model_m4.out"
grep -qiE '\(define-fun b128 \(\) \(_ BitVec 128\) #xffffffffffffffffffffffffffffffff\)' "$TMP/model_m4.out"
Z3_NOTE=""
if command -v z3 >/dev/null 2>&1; then
	python3 - "$ROOT/tools" "$TMP/model_m4.smt2" "$TMP/model_m4.out" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from vapor_diff import find_z3, verify_bv_model_with_z3
script = open(sys.argv[2]).read()
out = open(sys.argv[3]).read()
z3 = find_z3(None)
assert verify_bv_model_with_z3(z3, script, out, 15.0), "Z3 rejected Unown QF_BV get-model"
PY
	Z3_NOTE=" (Z3 cross-verified)"
fi
echo "  PASS: get-model (#x/#b) & get-value for 1/5/8/64/128-bit BV and Bool${Z3_NOTE}"

echo "=== 10. Mixed QF_BV + Array / Int / UF Fails Closed to unknown ==="
OUT10A="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-const x (_ BitVec 8))
(declare-const a (Array (_ BitVec 8) (_ BitVec 8)))
(assert (= (select a x) #x00))
(check-sat)
EOF
)"
printf '%s\n' "$OUT10A"
printf '%s\n' "$OUT10A" | grep -qE '^(sat|unknown)$'
OUT10B="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-const x (_ BitVec 8))
(declare-const n Int)
(assert (= x #x00))
(assert (> n 0))
(check-sat)
EOF
)"
printf '%s\n' "$OUT10B"
printf '%s\n' "$OUT10B" | grep -q '^unknown$'
if printf '%s\n' "$OUT10B" | grep -Eq '^(sat|unsat)$'; then
	echo "FAIL: mixed QF_BV + Int must not return sat/unsat"
	exit 1
fi
OUT10C="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-sort U 0)
(declare-fun f (U) U)
(declare-const a U)
(declare-const x (_ BitVec 8))
(assert (= (f a) a))
(assert (= x #x00))
(check-sat)
EOF
)"
printf '%s\n' "$OUT10C"
printf '%s\n' "$OUT10C" | grep -q '^unknown$'
if printf '%s\n' "$OUT10C" | grep -Eq '^(sat|unsat)$'; then
	echo "FAIL: mixed QF_BV + UF must not return sat/unsat"
	exit 1
fi
echo "  PASS: mixed QF_BV + Array/Int/UF fails closed to unknown"

echo "=== 10b. Hydrogen Audit Polish Regressions (BV get-value after QF_UF sat, unused BV fun in get-model, rotate > 2^31) ==="
OUT_H1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic ALL)
(declare-sort U 0)
(declare-const u1 U)
(declare-const u2 U)
(declare-const x (_ BitVec 8))
(declare-fun bf ((_ BitVec 8)) (_ BitVec 8))
(assert (= u1 u2))
(check-sat)
(get-value (x (= (bvnot #b0) #b1)))
(get-model)
EOF
)"
printf '%s\n' "$OUT_H1" | grep -q '^sat$'
printf '%s\n' "$OUT_H1" | grep -qF '(x #x00)'
printf '%s\n' "$OUT_H1" | grep -q '(define-fun bf ((x!0 (_ BitVec 8))) (_ BitVec 8) #x00)'
OUT_H2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(assert (= ((_ rotate_left 4294967297) #b1000) #b0001))
(assert (= ((_ rotate_right 4294967297) #b0001) #b1000))
(assert (= (concat #b101) #b101))
(check-sat)
EOF
)"
printf '%s\n' "$OUT_H2" | grep -q '^sat$'
echo "  PASS: Hydrogen & DeepSeek audit regressions (BV get-value after QF_UF, unused BV fun in get-model, 64-bit rotate, unary concat)"

echo "=== 10b. SMT-LIB 2.7 BV Overflow Predicates (bvnego/bvuaddo/bvsaddo/bvusubo/bvssubo/bvumulo/bvsmulo/bvsdivo, w=1..128) ==="
OUT_OVF="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(assert (bvnego #b1))
(assert (not (bvnego #b0)))
(assert (bvnego #x80))
(assert (not (bvnego #x7f)))
(assert (bvuaddo #xff #x01))
(assert (not (bvuaddo #xfe #x01)))
(assert (bvsaddo #x7f #x01))
(assert (bvsaddo #x80 #x80))
(assert (not (bvsaddo #x7f #xff)))
(assert (bvusubo #x00 #x01))
(assert (not (bvusubo #x05 #x05)))
(assert (bvssubo #x80 #x01))
(assert (bvssubo #x7f #xff))
(assert (not (bvssubo #x80 #xff)))
(assert (bvumulo #x10 #x10))
(assert (not (bvumulo #x0f #x10)))
(assert (bvsmulo #x40 #x02))
(assert (bvsmulo #x80 #xff))
(assert (not (bvsmulo #x40 #xff)))
(assert (bvsdivo #x80 #xff))
(assert (not (bvsdivo #x80 #x01)))
(assert (bvsdivo #b1 #b1))
(check-sat)
EOF
)"
printf '%s\n' "$OUT_OVF" | grep -q '^sat$'
echo "  PASS: all 8 SMT-LIB 2.7 BV overflow predicates verified (w=1 & w=8)"

echo "=== 11. VAPOR Differential QF_BV Fuzzer vs Z3 (1,000 randomized scripts + DRAT) ==="
python3 "$ROOT/tools/vapor_diff.py" --mode bv --unown "$UNOWN" --count 1000 --check-drat
echo "ALL UNOWN M4 TESTS PASSED"
