#!/usr/bin/env bash
# tests/test_c6.sh — Milestone C6 Verification Suite: QF_SLIA Extensions (str.replace_all, legacy aliases, string axioms), SMT-LIB Logic Grammar & QF_BV Canonicalization
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. str.replace_all Semantics (empty needle, non-overlapping, symbolic, length bounds, get-value) ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_SLIA)
(declare-const s String)
(declare-const r String)
; Non-overlapping: replace_all("aaaa", "aa", "b") == "bb"
(push 1)
(assert (not (= (str.replace_all "aaaa" "aa" "b") "bb")))
(check-sat)
(pop 1)
; Empty needle is identity: replace_all(s, "", "xyz") == s
(push 1)
(assert (not (= (str.replace_all s "" "xyz") s)))
(check-sat)
(pop 1)
; Same src/dst is identity: replace_all(s, "ab", "ab") == s
(push 1)
(assert (not (= (str.replace_all s "ab" "ab") s)))
(check-sat)
(pop 1)
; Ground satisfiable + get-value
(push 1)
(assert (= r (str.replace_all "foo-bar-foo" "foo" "baz")))
(assert (= r "baz-bar-baz"))
(check-sat)
(get-value (r))
(pop 1)
; Symbolic non-occurrence reduction: not contains(s, "x") => replace_all(s, "x", "yy") == s
(push 1)
(assert (not (str.contains s "x")))
(assert (not (= (str.replace_all s "x" "yy") s)))
(check-sat)
(pop 1)
; Length monotonicity: |dst| == |src| => len(replace_all(s, "ab", "cd")) == len(s)
(push 1)
(assert (not (= (str.len (str.replace_all s "ab" "cd")) (str.len s))))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 5
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 1
echo "  PASS: str.replace_all exact SMT-LIB 2.6 semantics, non-occurrence & length axioms"

echo "=== 2. Legacy SMT-LIB String Aliases & Complete Logic Grammar ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic SLIA)
(declare-const s String)
(assert (str.in.re s (str.to.re "42")))
(assert (= (str.to.int s) 42))
(assert (= (int.to.str 42) s))
(check-sat)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 1

for lg in QF_ALIA SLIA ASLIA AUFBV QF_FPLRA QF_AUFDTLIA QF_UFBVFP UFDTLIA; do
	OUT_LG="$("$UNOWN" -smt2 -in <<EOF
(set-logic $lg)
(check-sat)
EOF
)"
	printf '%s\n' "$OUT_LG" | grep -q '^sat$'
done
OUT_BAD="$("$UNOWN" -smt2 -in <<'EOF' || true
(set-logic BOGUS_LOGIC)
EOF
)"
printf '%s\n' "$OUT_BAD" | grep -q '(error'
echo "  PASS: legacy string aliases & complete SMT-LIB 2.6/2.7 logic grammar"

echo "=== 3. Real-World QF_SLIA Axioms (Brzozowski concrete-contains, single-char concat-contains, structural containment, finite regex) ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_SLIA)
(declare-const s String)
(declare-const x String)
(declare-const y String)
(declare-const z String)
(declare-const w String)
; bug612: contains(s, "xy") /\ not contains(s, "x") -> unsat via Brzozowski regex intersection!
(push 1)
(assert (str.contains s "xy"))
(assert (not (str.contains s "x")))
(check-sat)
(pop 1)
; ctn-concat-char: single-char contains distributes over str.++!
(push 1)
(assert (not (= (str.contains (str.++ x y z) "b") (or (str.contains x "b") (str.contains y "b") (str.contains z "b")))))
(check-sat)
(pop 1)
; com-ctn: structural concat containment with split literal "AB" = "A" ++ "B"!
(push 1)
(assert (not (str.contains (str.++ x y z "AB" w) (str.++ y z "A"))))
(check-sat)
(pop 1)
; 652-substr-len-norm: small finite regex re.range "0" "1" + str.at + str.to_int!
(push 1)
(assert (str.in_re x (re.range "0" "1")))
(assert (>= (str.to_int (str.at x 0)) 2))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT3"
test "$(printf '%s\n' "$OUT3" | grep -c '^unsat$')" -eq 4
echo "  PASS: Brzozowski contains, single-char concat distribution, structural containment & finite regex"

echo "=== 4. QF_BV Commutative Canonicalization & Algebraic Simplification ==="
OUT4="$(timeout 2 "$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_BV)
(declare-fun x () (_ BitVec 8))
(declare-fun y () (_ BitVec 8))
(declare-fun z () (_ BitVec 11))
(define-fun c () (_ BitVec 11) (concat #b1 #b0 #b1 #b0 ((_ extract 6 6) x) ((_ extract 5 5) x) ((_ extract 4 4) x) ((_ extract 3 3) x) ((_ extract 2 2) x) ((_ extract 1 1) x) ((_ extract 7 7) y)))
; Commutativity of 11-bit bvmul (previously >5s timeout, now 0-conflict instant unsat!)
(push 1)
(assert (not (= (bvmul z c) (bvmul c z))))
(check-sat)
(pop 1)
; 64-bit commutativity & self-identities
(push 1)
(declare-const a (_ BitVec 64))
(declare-const b (_ BitVec 64))
(assert (or
  (not (= (bvmul a b) (bvmul b a)))
  (not (= (bvadd a b) (bvadd b a)))
  (not (= (bvsub a a) (_ bv0 64)))
  (not (= (bvxor a a) (_ bv0 64)))
  (not (= (bvand a a) a))
  (not (= (bvor a a) a))
  (not (= (bvmul a (_ bv0 64)) (_ bv0 64)))
))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT4"
test "$(printf '%s\n' "$OUT4" | grep -c '^unsat$')" -eq 2
echo "  PASS: QF_BV commutative canonicalization & algebraic identities"

echo "ALL UNOWN C6 TESTS PASSED"
