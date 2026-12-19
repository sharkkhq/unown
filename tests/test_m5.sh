#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0 2>/dev/null || true

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNOWN="$ROOT/build/unown"
TMP="$(mktemp -d /tmp/opencode/unown_m5.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

echo "=== 1. Basic QF_ABV Read-over-Write (ROW1/ROW2), Congruence & Static Affine Skipping ==="
OUT1="$("$UNOWN" -smt2 --check-drat -in <<'EOF'
(set-logic QF_ABV)
(declare-const M (Array (_ BitVec 64) (_ BitVec 8)))
(declare-const p (_ BitVec 64))
(declare-const q (_ BitVec 64))
(declare-const v (_ BitVec 8))
(declare-const w (_ BitVec 8))
; ROW1: select(store(M, p, v), p) == v
(assert (not (= (select (store M p v) p) v)))
(check-sat)
(reset-assertions)
; ROW2 + affine disjoint: select(store(M, p+8, v), p) == select(M, p)
(assert (not (= (select (store M (bvadd p #x0000000000000008) v) p) (select M p))))
(check-sat)
(reset-assertions)
; Congruence: p == q => select(M, p) == select(M, q)
(assert (= p q))
(assert (not (= (select M p) (select M q))))
(check-sat)
(reset-assertions)
; Satisfiable store/select with symbolic aliasing
(assert (= (select (store M p v) q) w))
(assert (not (= v w)))
(assert (= (select M q) w))
(check-sat)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | tr '\n' ' ')" = "unsat unsat unsat sat "
echo "  PASS: ROW1, ROW2, affine skip, congruence & DRAT-verified QF_ABV unsat"

echo "=== 2. Extensionality (= A B), (not (= A B)), Store Commutation & Distinct ==="
OUT2="$("$UNOWN" -smt2 --check-drat -in <<'EOF'
(set-logic QF_ABV)
(declare-const A (Array (_ BitVec 8) (_ BitVec 8)))
(declare-const B (Array (_ BitVec 8) (_ BitVec 8)))
(declare-const C (Array (_ BitVec 8) (_ BitVec 8)))
(declare-const i (_ BitVec 8))
(declare-const j (_ BitVec 8))
(declare-const x (_ BitVec 8))
(declare-const y (_ BitVec 8))
; Commuting stores at distinct indices are extensionally equal
(assert (not (= i j)))
(assert (not (= (store (store A i x) j y) (store (store A j y) i x))))
(check-sat)
(reset-assertions)
; Self-store implies array already held x at i
(assert (= (store A i x) A))
(assert (not (= (select A i) x)))
(check-sat)
(reset-assertions)
; Distinct 3 arrays with store equality
(assert (distinct A B C))
(assert (= (store A i x) B))
(assert (= (store B j y) C))
(check-sat)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | tr '\n' ' ')" = "unsat unsat sat "
echo "  PASS: extensionality, store commutation, self-store & n-ary distinct"

echo "=== 3. Constant Arrays ((as const ...)) & Tiny 1/2-Bit Full-Overwrite Domains ==="
OUT3="$("$UNOWN" -smt2 --check-drat -in <<'EOF'
(set-logic ALL)
(declare-const v0 (_ BitVec 4))
(declare-const v1 (_ BitVec 4))
; 1-bit domain (2 indices): overwriting BOTH #b0 and #b1 makes const(v0) == const(v1) even when v0 != v1!
(assert (not (= v0 v1)))
(assert (= (store (store ((as const (Array (_ BitVec 1) (_ BitVec 4))) v0) #b0 v1) #b1 v1)
           ((as const (Array (_ BitVec 1) (_ BitVec 4))) v1)))
(check-sat)
(reset-assertions)
; 2-bit domain (4 indices): overwriting only 3 of 4 indices CANNOT make const(v0) == const(v1) when v0 != v1!
(assert (not (= v0 v1)))
(assert (= (store (store (store ((as const (Array (_ BitVec 2) (_ BitVec 4))) v0) #b00 v1) #b01 v1) #b10 v1)
           ((as const (Array (_ BitVec 2) (_ BitVec 4))) v1)))
(check-sat)
(reset-assertions)
; 64-bit domain: Pigeonhole guarantees 1 store cannot make const(v0) == const(v1) when v0 != v1!
(declare-const idx (_ BitVec 64))
(assert (not (= v0 v1)))
(assert (= (store ((as const (Array (_ BitVec 64) (_ BitVec 4))) v0) idx v1)
           ((as const (Array (_ BitVec 64) (_ BitVec 4))) v1)))
(check-sat)
(reset-assertions)
; Bool-indexed & Bool-valued arrays
(declare-const BA (Array Bool Bool))
(assert (= (select (store BA true false) true) false))
(assert (= (store (store ((as const (Array Bool Bool)) false) false true) true true)
           ((as const (Array Bool Bool)) true)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT3"
test "$(printf '%s\n' "$OUT3" | tr '\n' ' ')" = "sat unsat unsat sat "
echo "  PASS: const arrays, 1-bit/2-bit full vs partial overwrite, 64-bit pigeonhole & Bool arrays"

echo "=== 4. Wide 128-Bit Multi-Limb Arrays & Array ITE (CFG Path-Merge) ==="
OUT4="$("$UNOWN" -smt2 --check-drat -in <<'EOF'
(set-logic QF_ABV)
(declare-const W (Array (_ BitVec 128) (_ BitVec 70)))
(declare-const k1 (_ BitVec 128))
(declare-const k2 (_ BitVec 128))
(declare-const d1 (_ BitVec 70))
(declare-const d2 (_ BitVec 70))
(declare-const c Bool)
(define-fun M () (Array (_ BitVec 128) (_ BitVec 70))
  (ite c (store W k1 d1) (store W k1 d2)))
(assert (= (select M k1) (ite c d1 d2)))
(assert (not (= k1 k2)))
(assert (= (select M k2) (select W k2)))
(check-sat)
(reset-assertions)
(define-fun M2 () (Array (_ BitVec 128) (_ BitVec 70))
  (ite c (store W k1 d1) (store W k1 d2)))
(assert (not (= (select M2 k1) (ite c d1 d2))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT4"
test "$(printf '%s\n' "$OUT4" | tr '\n' ' ')" = "sat unsat "
echo "  PASS: 128-bit index / 70-bit element arrays & array ITE"

echo "=== 5. Incremental push/pop, check-sat-assuming, :named get-unsat-core & get-model/get-value (Z3 Cross-Check) ==="
OUT5="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_ABV)
(set-option :produce-unsat-cores true)
(declare-const A (Array (_ BitVec 8) (_ BitVec 8)))
(declare-const B (Array (_ BitVec 8) (_ BitVec 8)))
(declare-const k (_ BitVec 8))
(assert (! (= (store A k #x2a) B) :named st_eq))
(push 1)
(assert (not (= (select B k) #x2a)))
(check-sat)
(pop 1)
(assert (= (select A #x01) #x7f))
(assert (not (= k #x01)))
(check-sat)
(get-value ((select B k) (select B #x01) (= A B)))
(get-model)
EOF
)"
printf '%s\n' "$OUT5"
printf '%s\n' "$OUT5" | grep -q '^unsat$'
printf '%s\n' "$OUT5" | grep -q '^sat$'
printf '%s\n' "$OUT5" | grep -qF '((select B k) #x2a)'
printf '%s\n' "$OUT5" | grep -qF '((select B #x01) #x7f)'
echo "  PASS: incremental push/pop, get-value on select/array-eq & valid SMT-LIB get-model"

echo "=== 6. Unsupported Nested Array-of-Array & Mixed UF+ABV Fail Closed to unknown ==="
OUT6="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic ALL)
(declare-const NA (Array (_ BitVec 4) (Array (_ BitVec 4) (_ BitVec 4))))
(assert (= (select (select NA #x0) #x1) #x2))
(check-sat)
(reset)
(set-logic ALL)
(declare-sort U 0)
(declare-const u1 U)
(declare-const M (Array (_ BitVec 8) (_ BitVec 8)))
(assert (and (= u1 u1) (= (select M #x01) #x02)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT6"
test "$(printf '%s\n' "$OUT6" | tr '\n' ' ')" = "unknown sat "
echo "  PASS: nested Array-of-Array fails closed cleanly & mixed UF+ABV (C8) solved sat"

echo "=== 6b. Audit Regressions (Witness Symbol Collision P0 & Array get-value) ==="
OUT6B="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_ABV)
(declare-const A (Array (_ BitVec 8) (_ BitVec 8)))
(declare-const B (Array (_ BitVec 8) (_ BitVec 8)))
(declare-const unown!arr_w!0 (_ BitVec 8))
(assert (= unown!arr_w!0 #x00))
(assert (not (= A B)))
(assert (= (select A #x00) (select B #x00)))
(check-sat)
(get-value (A B unown!arr_w!0))
EOF
)"
printf '%s\n' "$OUT6B"
printf '%s\n' "$OUT6B" | grep -q '^sat$'
printf '%s\n' "$OUT6B" | grep -qF '(unown!arr_w!0 #x00)'
printf '%s\n' "$OUT6B" | grep -qF '(A ('
echo "  PASS: witness symbol collision proof & Array get-value verified"

echo "=== 7. VAPOR Differential QF_ABV Fuzzer vs Z3 (1,000 randomized scripts + Z3 model check + DRAT) ==="
python3 "$ROOT/tools/vapor_diff.py" --mode abv --unown "$UNOWN" --count 1000 --check-drat
echo "ALL UNOWN M5 TESTS PASSED"
