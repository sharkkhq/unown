#!/usr/bin/env bash
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. IEEE-754 Specials: Signed Zeros, Infinities, Canonical NaN & fp.to_ieee_bv ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_FPBV)
(declare-const x Float32)
(declare-const y Float32)
(assert (fp.isNaN x))
(assert (fp.isNaN y))
; SMT-LIB structural = equates all NaNs, while fp.eq is false!
(assert (= x y))
(assert (not (fp.eq x y)))
; fp.to_ieee_bv(NaN) is unspecified, so it may differ from 0x7fc00000!
(assert (not (= (fp.to_ieee_bv x) #x7fc00000)))
(check-sat)
(get-model)
(get-value (x (fp.isNaN x) (fp.eq x y) (= x y)))
(reset)
(set-logic QF_FP)
; +0 and -0 are fp.eq but NOT structurally =!
(assert (fp.eq (_ +zero 8 24) (_ -zero 8 24)))
(assert (not (= (_ +zero 8 24) (_ -zero 8 24))))
; fp.min(+0, -0) can be either +0 or -0 (unspecified choice bit!)
(push 1)
(assert (= (fp.min (_ +zero 8 24) (_ -zero 8 24)) (_ +zero 8 24)))
(check-sat)
(pop 1)
(push 1)
(assert (= (fp.min (_ +zero 8 24) (_ -zero 8 24)) (_ -zero 8 24)))
(check-sat)
(pop 1)
; fp.min(x, NaN) == x
(declare-const a Float32)
(assert (not (fp.isNaN a)))
(assert (not (= (fp.min a (_ NaN 8 24)) a)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT1"
printf '%s\n' "$OUT1" | grep -qF '((x (_ NaN 8 24)) ((fp.isNaN x) true) ((fp.eq x y) false) ((= x y) true))'
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 3
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 1
echo "  PASS: signed zeros, canonical NaN, fp.to_ieee_bv(NaN) & fp.min/max semantics"

echo "=== 2. All 5 Rounding Modes (RNE/RNA/RTP/RTN/RTZ) & Exact Single-Rounding FMA ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_FP)
; Tiny format (_ FloatingPoint 4 4): bias=7, 3 fraction bits -> ULP at [1, 2) is 1/8 = 0.125
; Test tie at 1.0 + 1/16 = 1.0625 = 1 + 0.5 ULP (even LSB = 0) and 1.125 + 1/16 = 1.1875 (odd LSB = 1):
; 1.0 = (fp #b0 #b0111 #b000), 1/16 = (fp #b0 #b0011 #b000), 1.125 = (fp #b0 #b0111 #b001), 1.25 = (fp #b0 #b0111 #b010)
(define-fun one () (_ FloatingPoint 4 4) (fp #b0 #b0111 #b000))
(define-fun eps () (_ FloatingPoint 4 4) (fp #b0 #b0011 #b000))
(define-fun o1 () (_ FloatingPoint 4 4) (fp #b0 #b0111 #b001))
(define-fun o2 () (_ FloatingPoint 4 4) (fp #b0 #b0111 #b010))
; RNE: 1.0 + 1/16 -> 1.0 (tie to even), 1.125 + 1/16 -> 1.25 (tie to even)
(assert (= (fp.add RNE one eps) one))
(assert (= (fp.add RNE o1 eps) o2))
; RNA: 1.0 + 1/16 -> 1.125 (tie away from zero)
(assert (= (fp.add RNA one eps) o1))
; RTP: 1.0 + 1/16 -> 1.125; RTN & RTZ: 1.0 + 1/16 -> 1.0
(assert (= (fp.add RTP one eps) o1))
(assert (= (fp.add RTN one eps) one))
(assert (= (fp.add RTZ one eps) one))
; Negative tie: -1.0 + (-1/16): RTN -> -1.125, RTP/RTZ -> -1.0
(assert (= (fp.add RTN (fp.neg one) (fp.neg eps)) (fp.neg o1)))
(assert (= (fp.add RTP (fp.neg one) (fp.neg eps)) (fp.neg one)))
(assert (= (fp.add RTZ (fp.neg one) (fp.neg eps)) (fp.neg one)))
; Cancellation sign: x + (-x) is -0 under RTN and +0 under RNE!
(assert (= (fp.add RTN one (fp.neg one)) (_ -zero 4 4)))
(assert (= (fp.add RNE one (fp.neg one)) (_ +zero 4 4)))
(check-sat)
(reset)
(set-logic QF_FP)
; FMA exact single-rounding differs from double-rounded (fp.add (fp.mul a b) c)!
(declare-const a (_ FloatingPoint 3 4))
(declare-const b (_ FloatingPoint 3 4))
(declare-const c (_ FloatingPoint 3 4))
(assert (not (fp.isNaN a)))
(assert (not (fp.isNaN b)))
(assert (not (fp.isNaN c)))
(assert (not (= (fp.fma RNE a b c) (fp.add RNE (fp.mul RNE a b) c))))
(check-sat)
(get-value (a b c (fp.fma RNE a b c) (fp.add RNE (fp.mul RNE a b) c)))
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 2
echo "  PASS: all 5 rounding modes, cancellation signs & exact single-rounding FMA"

echo "=== 3. Exact fp.div, fp.sqrt, fp.roundToIntegral & Subnormals ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_FP)
; sqrt(-0) = -0, sqrt(+0) = +0, sqrt(+oo) = +oo, sqrt(-1) = NaN
(assert (= (fp.sqrt RNE (_ -zero 5 11)) (_ -zero 5 11)))
(assert (= (fp.sqrt RNE (_ +zero 5 11)) (_ +zero 5 11)))
(assert (= (fp.sqrt RNE (_ +oo 5 11)) (_ +oo 5 11)))
(assert (fp.isNaN (fp.sqrt RNE (fp #b1 #b01111 #b0000000000))))
; sqrt(4.0) == 2.0 in Float16: 4.0 = (fp #b0 #b10001 #b0000000000), 2.0 = (fp #b0 #b10000 #b0000000000)
(assert (= (fp.sqrt RNE (fp #b0 #b10001 #b0000000000)) (fp #b0 #b10000 #b0000000000)))
; div: 3.0 / 2.0 == 1.5 in Float16
(assert (= (fp.div RNE (fp #b0 #b10000 #b1000000000) (fp #b0 #b10000 #b0000000000)) (fp #b0 #b01111 #b1000000000)))
; roundToIntegral: 1.5 -> 2.0 under RNE, 1.0 under RTZ/RTN, 2.0 under RTP/RNA
(define-fun one_half () Float16 (fp #b0 #b01111 #b1000000000))
(define-fun one16 () Float16 (fp #b0 #b01111 #b0000000000))
(define-fun two16 () Float16 (fp #b0 #b10000 #b0000000000))
(assert (= (fp.roundToIntegral RNE one_half) two16))
(assert (= (fp.roundToIntegral RTZ one_half) one16))
(assert (= (fp.roundToIntegral RTN one_half) one16))
(assert (= (fp.roundToIntegral RTP one_half) two16))
(assert (= (fp.roundToIntegral RNA one_half) two16))
; Subnormal round-trip: smallest subnormal + smallest subnormal == 2 * smallest subnormal
(define-fun min_sub () (_ FloatingPoint 4 5) (fp #b0 #b0000 #b0001))
(assert (fp.isSubnormal min_sub))
(assert (= (fp.add RNE min_sub min_sub) (fp #b0 #b0000 #b0010)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT3"
test "$(printf '%s\n' "$OUT3" | grep -c '^sat$')" -eq 1
echo "  PASS: fp.div, fp.sqrt, fp.roundToIntegral & subnormal arithmetic"

echo "=== 4. Conversions (to_fp FP/BV/SBV/UBV, fp.to_ubv, fp.to_sbv) & QF_ABVFP ==="
OUT4="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_ABVFP)
; Float32 <-> Float64 exact round-trip for every finite normal Float32
(declare-const f32 Float32)
(assert (not (fp.isNaN f32)))
(assert (not (= ((_ to_fp 8 24) RNE ((_ to_fp 11 53) RNE f32)) f32)))
(check-sat)
(reset)
(set-logic QF_ABVFP)
; BV <-> FP conversions + Array memory store/select combined with Float32!
(declare-const mem (Array (_ BitVec 32) (_ BitVec 32)))
(declare-const addr (_ BitVec 32))
(declare-const x Float32)
(assert (= x ((_ to_fp 8 24) RNE #x0000002a))) ; +42.0f
(assert (= ((_ fp.to_ubv 8) RTZ x) #x2a))
(assert (= ((_ fp.to_sbv 8) RTZ (fp.neg x)) #xd6)) ; -42 in 8-bit 2's complement
(assert (= (select (store mem addr (fp.to_ieee_bv x)) addr) #x42280000)) ; 42.0f in IEEE-754!
(check-sat)
(get-value (x ((_ fp.to_ubv 8) RTZ x) ((_ fp.to_sbv 8) RTZ (fp.neg x))))
EOF
)"
printf '%s\n' "$OUT4"
test "$(printf '%s\n' "$OUT4" | grep -c '^unsat$')" -eq 1
test "$(printf '%s\n' "$OUT4" | grep -c '^sat$')" -eq 1
echo "  PASS: FP<->FP, BV<->FP, fp.to_ubv/sbv & QF_ABVFP arrays+floats"

echo "=== 5. Scope-0 DRAT Proof Verification on QF_FP UNSAT & fp.rem Fail-Closed ==="
OUT5="$("$UNOWN" -smt2 -in --check-drat <<'EOF'
(set-logic QF_FP)
(declare-const x (_ FloatingPoint 4 5))
(declare-const y (_ FloatingPoint 4 5))
(assert (not (fp.isNaN x)))
(assert (not (fp.isNaN y)))
; Commutativity of fp.add under RNE (exact structural = holds for ALL x, y including NaN and infinities!)
(assert (not (= (fp.add RNE x y) (fp.add RNE y x))))
(check-sat)
(reset)
(set-logic QF_FP)
; fp.rem fails closed to unknown cleanly (even across push/pop with --check-drat!)
(declare-const a Float32)
(declare-const b Float32)
(assert (fp.eq (fp.rem a b) (_ +zero 8 24)))
(push 1)
(pop 1)
(check-sat)
(reset)
(set-logic QF_FP)
; eb > 60 fails closed to unknown cleanly (no internal error!)
(declare-const big (_ FloatingPoint 61 4))
(assert (fp.isNormal big))
(check-sat)
(reset)
(set-logic QF_FPBV)
; get-value on unblasted out-of-range fp.to_ubv succeeds cleanly
(declare-const nx Float16)
(assert (fp.isNaN nx))
(check-sat)
(get-value (((_ fp.to_ubv 8) RNE nx) (fp.to_ieee_bv nx)))
EOF
)"
printf '%s\n' "$OUT5"
test "$(printf '%s\n' "$OUT5" | grep -c '^unsat$')" -eq 1
test "$(printf '%s\n' "$OUT5" | grep -c '^unknown$')" -eq 2
test "$(printf '%s\n' "$OUT5" | grep -c '^sat$')" -eq 1
echo "  PASS: DRAT-verified QF_FP UNSAT, fail-closed fp.rem/eb>60 & unblasted get-value"

echo "=== 6. VAPOR Differential QF_FPBV Fuzzer vs Z3 (1,000 scripts + Z3 model check) ==="
python3 tools/vapor_diff.py --mode fp --unown "$UNOWN" --count 1000 --seed 20261219 --strict

echo "ALL UNOWN M8A TESTS PASSED"
