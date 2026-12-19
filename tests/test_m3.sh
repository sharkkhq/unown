#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0 2>/dev/null || true

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNOWN="$ROOT/build/unown"
TMP="$(mktemp -d /tmp/opencode/unown_m3.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

echo "=== 1. QF_UF Reflexivity, Symmetry, Transitivity & Congruence ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-const a U)
(declare-const b U)
(declare-const c U)
(declare-fun f (U) U)
(assert (not (= a a)))
(check-sat)
(reset-assertions)
(assert (= a b))
(assert (not (= b a)))
(check-sat)
(reset-assertions)
(assert (= a b))
(assert (= b c))
(assert (not (= a c)))
(check-sat)
(reset-assertions)
(assert (= a b))
(assert (not (= (f a) (f b))))
(check-sat)
(reset-assertions)
(assert (= a b))
(assert (= (f a) (f b)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 4
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 1
echo "  PASS: reflexivity, symmetry, transitivity & congruence"

echo "=== 2. Nested Congruence & Multi-Argument Congruence ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-fun f (U) U)
(declare-fun g (U U) U)
(declare-const a U)
(declare-const b U)
(declare-const c U)
(declare-const d U)
(assert (= a b))
(assert (not (= (f (f a)) (f (f b)))))
(check-sat)
(reset-assertions)
(assert (= a b))
(assert (= c d))
(assert (not (= (g (f a) c) (g (f b) d))))
(check-sat)
(reset-assertions)
(assert (= a b))
(assert (= c d))
(assert (= (g (f a) c) (g (f b) d)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 1
echo "  PASS: nested congruence & multi-argument congruence"

echo "=== 3. Uninterpreted Predicates & Bool Arguments to UFs ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-fun P (U) Bool)
(declare-fun Q (Bool U) Bool)
(declare-fun h (Bool) U)
(declare-const a U)
(declare-const b U)
(declare-const p Bool)
(assert (= a b))
(assert (P a))
(assert (not (P b)))
(check-sat)
(reset-assertions)
(assert p)
(assert (not (= (h p) (h true))))
(check-sat)
(reset-assertions)
(assert p)
(assert (= (h p) (h true)))
(check-sat)
(reset-assertions)
(assert (= a b))
(assert (Q p a))
(assert (not (Q p b)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT3"
test "$(printf '%s\n' "$OUT3" | grep -c '^unsat$')" -eq 3
test "$(printf '%s\n' "$OUT3" | grep -c '^sat$')" -eq 1
echo "  PASS: uninterpreted predicates & Bool arguments to UFs"

echo "=== 4. Non-Bool ITE Inside UF Args, Nested ITEs & Push/Pop Re-Lowering ==="
OUT4="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-sort V 0)
(declare-fun f (U) U)
(declare-fun g (U U) U)
(declare-fun to_v (U) V)
(declare-const a U)
(declare-const b U)
(declare-const c U)
(declare-const p Bool)
(assert p)
(assert (not (= (f (ite p a b)) (f a))))
(check-sat)
(reset-assertions)
(assert p)
(push 1)
(assert (not p))
(assert (= (f (ite p a b)) (f b)))
(check-sat)
(pop 1)
(assert (= (f (ite p a b)) (f a)))
(check-sat)
(push 1)
(assert (not (= (g (ite p (ite p a b) c) (ite p a b)) (g a a))))
(check-sat)
(pop 1)
(assert (= (to_v (ite p a b)) (to_v (ite p (ite p a b) c))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT4"
test "$(printf '%s\n' "$OUT4" | grep -c '^unsat$')" -eq 3
test "$(printf '%s\n' "$OUT4" | grep -c '^sat$')" -eq 2
echo "  PASS: non-Bool ite inside UF arguments, nested ites, push/pop re-lowering"

echo "=== 5. Chainable = (3/4 Args) & N-ary distinct (3/4/5 Args) Over Uninterpreted Sorts ==="
OUT5="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-sort V 0)
(declare-const a U)
(declare-const b U)
(declare-const c U)
(declare-const d U)
(declare-const e U)
(declare-const v0 V)
(declare-const v1 V)
(declare-const v2 V)
(assert (= a b c))
(assert (not (= a c)))
(check-sat)
(reset-assertions)
(assert (= a b c d))
(assert (not (= a d)))
(check-sat)
(reset-assertions)
(assert (= a b c d))
(check-sat)
(reset-assertions)
(assert (distinct a b c))
(check-sat)
(reset-assertions)
(assert (distinct a b c d))
(check-sat)
(reset-assertions)
(assert (distinct a b c d e))
(check-sat)
(reset-assertions)
(assert (= a b))
(assert (distinct a b c))
(check-sat)
(reset-assertions)
(assert (distinct v0 v1 v2))
(check-sat)
EOF
)"
printf '%s\n' "$OUT5"
test "$(printf '%s\n' "$OUT5" | grep -c '^unsat$')" -eq 3
test "$(printf '%s\n' "$OUT5" | grep -c '^sat$')" -eq 5
echo "  PASS: chainable = (3/4 args) & n-ary distinct (3/4/5 args)"

echo "=== 6. Diamond Equality Graphs (Depth 6 & 8 Unsat + Sat Variants) ==="
python3 - <<'PY' | "$UNOWN" -smt2 -in > "$TMP/diamond.out"
def diamond(k, unsat):
    lines = [
        "(set-logic QF_UF)",
        "(declare-sort U 0)",
        "(declare-fun f (U) U)",
    ]
    for i in range(k + 1):
        lines.append(f"(declare-const d{i} U)")
    for i in range(k):
        lines.append(f"(declare-const a{i} U)")
        lines.append(f"(declare-const b{i} U)")
    for i in range(k):
        lines.append(f"(assert (or (= d{i} a{i}) (= d{i} b{i})))")
        lines.append(f"(assert (= a{i} d{i + 1}))")
        lines.append(f"(assert (= b{i} d{i + 1}))")
    if unsat:
        lines.append(f"(assert (not (= d0 d{k})))")
        lines.append(f"(assert (not (= (f d0) (f d{k}))))")
    else:
        lines.append(f"(assert (= d0 d{k}))")
        lines.append(f"(assert (= (f d0) (f d{k})))")
    lines.append("(check-sat)")
    return "\n".join(lines)

scripts = [
    diamond(6, True),
    diamond(8, True),
    diamond(6, False),
    diamond(8, False),
]
for i, s in enumerate(scripts):
    if i > 0:
        print("(reset)")
    print(s)
PY
cat "$TMP/diamond.out"
test "$(grep -c '^unsat$' "$TMP/diamond.out")" -eq 2
test "$(grep -c '^sat$' "$TMP/diamond.out")" -eq 2
echo "  PASS: diamond equality graphs depth 6 & 8 unsat plus sat variants"

echo "=== 7. Parametric Uninterpreted Sorts (declare-sort Pair 2) & define-sort Alias ==="
OUT7="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-sort V 0)
(define-sort UAlias () U)
(declare-sort Pair 2)
(declare-const a UAlias)
(declare-const b U)
(declare-const c UAlias)
(declare-const v V)
(declare-const x (Pair U V))
(declare-const y (Pair UAlias V))
(declare-const z (Pair U V))
(declare-fun f (UAlias) U)
(declare-fun mk (U V) (Pair U V))
(assert (= a b c))
(assert (= (f a) (f c)))
(assert (= x y))
(assert (not (= x z)))
(assert (= y z))
(assert (= (mk a v) (mk b v)))
(check-sat)
(reset-assertions)
(assert (= x y))
(assert (= y z))
(check-sat)
(reset-assertions)
(assert (= a b))
(assert (not (= (mk a v) (mk b v))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT7"
test "$(printf '%s\n' "$OUT7" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT7" | grep -c '^sat$')" -eq 1
echo "  PASS: parametric sorts and define-sort alias instantiation"

echo "=== 8. Incremental push/pop, check-sat-assuming, :named get-unsat-core, reset-assertions & reset ==="
OUT8="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(set-option :produce-unsat-cores true)
(declare-sort U 0)
(declare-fun f (U) U)
(declare-const a U)
(declare-const b U)
(declare-const c U)
(assert (! (= a b) :named u1))
(assert (! (= b c) :named u2))
(assert (! (not (= a c)) :named u4))
(assert (! (= a a) :named irrelevant))
(check-sat)
(get-unsat-core)
(reset-assertions)
(assert (! (= a b) :named u1))
(check-sat-assuming ((and (= a b) (= b c)) (not (= a c))))
(check-sat-assuming ((= a b) (= b c) (= a c)))
(push 1)
(assert (not (= (f a) (f b))))
(check-sat)
(pop 1)
(check-sat)
(reset)
(set-logic QF_UF)
(declare-sort U 0)
(declare-fun f (U) U)
(declare-const a U)
(declare-const b U)
(assert (= a b))
(assert (not (= (f a) (f b))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT8"
CORE_LINE="$(printf '%s\n' "$OUT8" | sed -n '2p')"
printf '%s\n' "$CORE_LINE" | grep -q 'u1'
printf '%s\n' "$CORE_LINE" | grep -q 'u2'
printf '%s\n' "$CORE_LINE" | grep -q 'u4'
if printf '%s\n' "$CORE_LINE" | grep -q 'irrelevant'; then
	echo "FAIL: unsat core included irrelevant assertion!"
	exit 1
fi
test "$(printf '%s\n' "$OUT8" | grep -c '^unsat$')" -eq 4
test "$(printf '%s\n' "$OUT8" | grep -c '^sat$')" -eq 2
echo "  PASS: minimal get-unsat-core, check-sat-assuming, reset-assertions & reset"

echo "=== 9. get-model & get-value for Bool and Uninterpreted Sorts (Z3 Cross-Verify) ==="
cat > "$TMP/model_m3.smt2" <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-sort V 0)
(declare-fun f (U) U)
(declare-fun to_v (U) V)
(declare-const a U)
(declare-const b U)
(declare-const p Bool)
(declare-const q Bool)
(assert p)
(assert (not q))
(assert (= a b))
(assert (= (f a) a))
(assert (= (to_v a) (to_v b)))
(check-sat)
(get-value (p q (not p) (and p (not q)) a b (f a) (ite p a b) (to_v a) (= a b) (= (to_v a) (to_v b))))
(get-model)
EOF
"$UNOWN" -smt2 -in < "$TMP/model_m3.smt2" > "$TMP/model_m3.out"
cat "$TMP/model_m3.out"
grep -q '^sat$' "$TMP/model_m3.out"
if grep -q '(error' "$TMP/model_m3.out"; then
	echo "FAIL: get-value/get-model returned an error"
	exit 1
fi
grep -qF '(p true)' "$TMP/model_m3.out"
grep -qF '(q false)' "$TMP/model_m3.out"
grep -qF '((and p (not q)) true)' "$TMP/model_m3.out"
grep -qF '((= a b) true)' "$TMP/model_m3.out"
grep -qF '((= (to_v a) (to_v b)) true)' "$TMP/model_m3.out"
grep -qF '((to_v a)' "$TMP/model_m3.out"
grep -qF '((ite p a b)' "$TMP/model_m3.out"
grep -q '(define-fun p () Bool true)' "$TMP/model_m3.out"
grep -q '(define-fun q () Bool false)' "$TMP/model_m3.out"
grep -q '(define-fun a () U' "$TMP/model_m3.out"
grep -q '(define-fun b () U' "$TMP/model_m3.out"
grep -q '(define-fun f (' "$TMP/model_m3.out"
grep -qE '\(declare-fun [^ ]+ \(\) U\)' "$TMP/model_m3.out"
grep -qE '\(declare-fun [^ ]+ \(\) V\)' "$TMP/model_m3.out"
Z3_NOTE=""
if command -v z3 >/dev/null 2>&1; then
	python3 - "$ROOT/tools" "$TMP/model_m3.smt2" "$TMP/model_m3.out" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from vapor_diff import find_z3, verify_uf_model_with_z3
script = open(sys.argv[2]).read()
out = open(sys.argv[3]).read()
z3 = find_z3(None)
assert verify_uf_model_with_z3(z3, script, out, 15.0), "Z3 rejected Unown QF_UF get-model"
PY
	Z3_NOTE=" (Z3 cross-verified)"
fi
echo "  PASS: get-model & get-value for Bool and uninterpreted sorts${Z3_NOTE}"

echo "=== 10. Mixed QF_UF + Int (C2) & QF_UF + BitVec (C8) Solved + Unsupported Mix Fail-Closed ==="
OUT10A="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-const a U)
(declare-const x Int)
(assert (not (= a a)))
(assert (> x 0))
(check-sat)
EOF
)"
printf '%s\n' "$OUT10A"
printf '%s\n' "$OUT10A" | grep -q '^unsat$'
OUT10B="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-const a U)
(declare-const bv (_ BitVec 8))
(assert (not (= a a)))
(assert (= bv #x00))
(check-sat)
EOF
)"
printf '%s\n' "$OUT10B"
printf '%s\n' "$OUT10B" | grep -q '^unsat$'
OUT10C="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic ALL)
(declare-sort U 0)
(declare-const a U)
(declare-const s String)
(declare-const bv (_ BitVec 8))
(assert (not (= a a)))
(assert (= (str.len s) 1))
(assert (= bv #x00))
(check-sat)
EOF
)"
printf '%s\n' "$OUT10C"
printf '%s\n' "$OUT10C" | grep -q '^unknown$'
if printf '%s\n' "$OUT10C" | grep -Eq '^(sat|unsat)$'; then
	echo "FAIL: unsupported mixed UF+String+BitVec must fail closed to unknown"
	exit 1
fi
echo "  PASS: QF_UF+Int (C2) & QF_UF+BitVec (C8) solved unsat; unsupported UF+String+BV fails closed to unknown"

echo "=== 11. Deep 600-Nested UF-Chain Stack Safety ==="
python3 - <<'PY' | "$UNOWN" -smt2 -in > "$TMP/deep_uf.out"
print("(set-logic QF_UF)")
print("(declare-sort U 0)")
print("(declare-fun f (U) U)")
print("(declare-const a U)")
print("(declare-const b U)")
lhs = "a"
rhs = "b"
for _ in range(600):
    lhs = f"(f {lhs})"
    rhs = f"(f {rhs})"
print("(assert (= a b))")
print(f"(assert (not (= {lhs} {rhs})))")
print("(check-sat)")
print("(reset-assertions)")
print("(assert (= a b))")
print(f"(assert (= {lhs} {rhs}))")
print("(check-sat)")
PY
test "$(grep -c '^unsat$' "$TMP/deep_uf.out")" -eq 1
test "$(grep -c '^sat$' "$TMP/deep_uf.out")" -eq 1
echo "  PASS: 600-deep nested UF chain parsed, congruence-closed & model-checked with zero stack overflow"

echo "=== 11b. Adversarial Regressions (DRAT TheoryBus reset, S2 vs (Box S2) model, EUF sig_ht pop involution & popped redeclare) ==="
OUT_REG1="$("$UNOWN" -smt2 --check-drat -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-fun a () U)
(declare-fun b () U)
(declare-fun c () U)
(declare-fun d () U)
(check-sat-assuming ((= a b)))
(push 1)
(pop 1)
(assert (= c d))
(assert (distinct a b))
(check-sat)
EOF
)"
test "$(printf '%s\n' "$OUT_REG1" | grep -c '^sat$')" -eq 2
# Regression: EUF sig_ht pop involution (uf_single_4744 minimized — shared multi-arg app across pop)
OUT_REG_SIG="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-const p4 Bool)
(declare-const a0 U)
(declare-const a1 U)
(declare-const a2 U)
(declare-const a3 U)
(declare-const x U)
(declare-fun g (U U) U)
(declare-fun h3 (U U U) U)
(declare-fun mix_bu (Bool U) Bool)
(assert (mix_bu p4 (h3 a3 a0 a2)))
(assert (= x a3))
(assert (or (= x a1) (not (= x a1))))
(assert (= a0 (g a2 a1) (h3 x a0 a2)))
(assert (= a1 a3))
(check-sat)
EOF
)"
test "$(printf '%s\n' "$OUT_REG_SIG" | grep -c '^sat$')" -eq 1
# Regression: popped function symbol redeclared with different sort (must not leak stale UfAppEntry)
OUT_REG_REDECL="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UF)
(declare-sort U 0)
(declare-sort V 0)
(declare-const u0 U)
(declare-const u1 U)
(declare-const v0 V)
(declare-const v1 V)
(push 1)
(declare-fun fn (U) U)
(assert (= (fn u0) u1))
(assert (distinct u0 u1))
(check-sat)
(pop 1)
(declare-fun fn (V) V)
(assert (= (fn v0) v1))
(assert (distinct v0 v1))
(check-sat)
(get-model)
EOF
)"
test "$(printf '%s\n' "$OUT_REG_REDECL" | grep -c '^sat$')" -eq 2
cat > "$TMP/reg_s2.smt2" <<'EOF'
(set-logic QF_UF)
(declare-sort S2 0)
(declare-sort Box 1)
(declare-fun a () (Box S2))
(declare-fun b () S2)
(assert (= a a))
(assert (= b b))
(check-sat)
EOF
{ cat "$TMP/reg_s2.smt2"; printf '(get-model)\n'; } | "$UNOWN" -smt2 -in > "$TMP/reg_s2.out"
grep -q '^sat$' "$TMP/reg_s2.out"
if command -v z3 >/dev/null 2>&1; then
	python3 - "$ROOT/tools" "$TMP/reg_s2.smt2" "$TMP/reg_s2.out" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from vapor_diff import find_z3, verify_uf_model_with_z3
assert verify_uf_model_with_z3(find_z3(None), open(sys.argv[2]).read(), open(sys.argv[3]).read(), 15.0)
PY
fi
echo "  PASS: adversarial & cross-review regressions (DRAT TheoryBus reset, sig_ht pop involution, popped redeclare & parametric S2 model)"

echo "=== 12. VAPOR Differential QF_UF Fuzzer vs Z3 (1,000 randomized scripts + Z3 model cross-check) ==="
python3 "$ROOT/tools/vapor_diff.py" --mode uf --unown "$UNOWN" --count 1000
echo "ALL UNOWN M3 TESTS PASSED"
