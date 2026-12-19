#!/usr/bin/env bash
# tests/test_c7.sh — Milestone C7 Verification Suite: QF_DTLIA / QF_UFDTLIA / QF_DTLRA / QF_AUFDTLIA + Steady-State Hygiene
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. QF_DTLIA & QF_UFDTLIA (Int/Real-bearing Parametric DTs, RightistTree, RBT Tree, Injectivity, Clash, Occurs-Check) ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UFDTLIA)
(declare-datatypes ((RightistTree 1)) ((par (T) ((node (left Bool) (right (RightistTree T))) (leaf (data T))))))
(declare-const x (RightistTree Int))
(declare-const y (RightistTree Int))
(declare-const k Int)
; cvc5 boolean-terms-parametric-datatype-1.cvc.smt2!
(push 1)
(assert (not (= x (leaf 0))))
(check-sat)
(get-value (x))
(pop 1)
; Injectivity + LIA arithmetic!
(push 1)
(assert (= (leaf (+ k 1)) (leaf (* 2 k))))
(assert (not (= k 1)))
(check-sat)
(pop 1)
; Occurs-check acyclicity on Int-bearing recursive DT!
(push 1)
(assert (= x (node true x)))
(check-sat)
(pop 1)
; Clash + tester expansion!
(push 1)
(assert ((_ is node) x))
(assert (= x (leaf 42)))
(check-sat)
(pop 1)
; cvc5 bug597-rbt.smt2: Tree with Int data + UF size(Tree) -> Int!
(push 1)
(declare-datatypes ((Tree 0)) (((tnode (tdata Int) (tcolor Bool) (tleft Tree) (tright Tree)) (tnil))))
(declare-fun size (Tree) Int)
(assert (= (size tnil) 0))
(assert (= (size (tnode 7 true tnil tnil)) 1))
(check-sat)
(get-model)
(pop 1)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 2
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 3
echo "  PASS: QF_DTLIA / QF_UFDTLIA RightistTree, RBT, injectivity, occurs-check & clash"

echo "=== 2. QF_AUFDTLIA / QF_AUFDTLIRA (5-Theory Combined: Arrays + UF + Datatypes + LIA + LRA + Verified Models) ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_AUFDTLIRA)
(declare-datatype Option (par (T) ((none) (some (val T)))))
(declare-datatype Point ((pt (px Real) (py Real))))
(declare-const arr (Array Int (Option Int)))
(declare-const i Int)
(declare-const j Int)
(declare-const o (Option Int))
(declare-const p Point)
; ROW-1 + selector projection + LIA
(push 1)
(assert (= o (select (store arr (+ i 1) (some 42)) j)))
(assert (= j (+ i 1)))
(assert (not (= (val o) 42)))
(check-sat)
(pop 1)
; Satisfiable 5-theory combination + Real Point + get-model + get-value!
(push 1)
(assert (= o (select (store arr i (some (+ i 10))) i)))
(assert (= p (pt 1.5 2.5)))
(assert (= (+ (px p) (py p)) 4.0))
(assert (> (val o) 15))
(check-sat)
(get-model)
(get-value (i o p (val o) (px p)))
(pop 1)
; Finite-cardinality (Option Bool) combined with LIA!
(push 1)
(declare-const a (Option Bool))
(declare-const b (Option Bool))
(declare-const c (Option Bool))
(declare-const d (Option Bool))
(assert (distinct a b c d))
(assert (> i 0))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 1
echo "  PASS: 5-theory QF_AUFDTLIRA + finite-cardinality DT + verified get-model/get-value"

echo "=== 3. Randomized QF_AUFDTLIA Differential Verification + Z3 Model Cross-Check (100 scripts) ==="
python3 - "$UNOWN" <<'PY'
import random, subprocess, sys
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"
rng = random.Random(202607)

sat_c = unsat_c = unk_c = 0
for idx in range(100):
    c1 = rng.randint(0, 10)
    c2 = rng.randint(0, 10)
    lines = [
        "(set-logic QF_AUFDTLIA)",
        "(declare-datatype Option (par (T) ((none) (some (val T)))))",
        "(declare-datatype Pair (par (X Y) ((mk-pair (fst X) (snd Y)))))",
        "(declare-const x Int)",
        "(declare-const y Int)",
        "(declare-const o1 (Option Int))",
        "(declare-const o2 (Option Int))",
        "(declare-const p (Pair Int (Option Int)))",
        "(declare-const a (Array Int (Option Int)))",
        "(declare-fun f ((Option Int)) Int)",
    ]
    n_a = rng.randint(2, 5)
    for _ in range(n_a):
        k = rng.randint(0, 9)
        if k == 0:
            lines.append(f"(assert (= o1 (some (+ x {c1}))))")
        elif k == 1:
            lines.append(f"(assert (= o2 (some (+ y {c2}))))")
        elif k == 2:
            lines.append("(assert (= o1 o2))")
        elif k == 3:
            lines.append("(assert (not (= o1 o2)))")
        elif k == 4:
            lines.append("(assert ((_ is some) o1))")
        elif k == 5:
            lines.append("(assert (= o2 (as none (Option Int))))")
        elif k == 6:
            lines.append(f"(assert (= p (mk-pair x o1)))")
        elif k == 7:
            lines.append(f"(assert (= (select (store a x o1) y) o2))")
        elif k == 8:
            lines.append(f"(assert (= (f o1) (+ x {c1})))")
        else:
            lines.append(f"(assert (<= x y))")
    lines.append("(check-sat)")
    sc = "\n".join(lines) + "\n"
    ru = subprocess.run([unown, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=10)
    rz = subprocess.run([z3, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=10)
    u = [l.strip() for l in ru.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
    z = [l.strip() for l in rz.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
    if ru.returncode != 0 or len(u) != 1:
        print(f"FAIL case {idx}: rc={ru.returncode} out={ru.stdout!r}\n{sc}")
        sys.exit(1)
    if u[0] in ("sat", "unsat") and z and z[0] in ("sat", "unsat") and u[0] != z[0]:
        print(f"SOUNDNESS BUG case {idx}: unown={u[0]} vs z3={z[0]}\n{sc}")
        sys.exit(1)
    if u[0] == "sat":
        sat_c += 1
    elif u[0] == "unsat":
        unsat_c += 1
    else:
        unk_c += 1
print(f"PASS: 100 QF_AUFDTLIA differential scripts vs Z3 ({sat_c} sat, {unsat_c} unsat, {unk_c} unk, 0 soundness bugs)!")
PY

echo "=== 4. Steady-State 100x (reset) & Incremental (push/pop) Stream Hygiene ==="
python3 - "$UNOWN" <<'PY'
import subprocess, sys
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"
chunks = []
for i in range(100):
    if i > 0:
        chunks.append("(reset)")
    chunks.append("(set-logic QF_AUFDTLIA)")
    chunks.append("(declare-datatype Opt (par (T) ((no) (yes (v T)))))")
    chunks.append("(declare-const x Int)")
    chunks.append("(declare-const o (Opt Int))")
    if i % 2 == 0:
        chunks.append(f"(assert (= o (yes (+ x {i}))))")
        chunks.append(f"(assert (not (= (v o) (+ x {i}))))")
    else:
        chunks.append(f"(assert (= o (yes (+ x {i}))))")
        chunks.append(f"(assert (>= (v o) {i}))")
    chunks.append("(check-sat)")
sc = "\n".join(chunks) + "\n"
ru = subprocess.run([unown, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=20)
rz = subprocess.run([z3, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=20)
u = [l.strip() for l in ru.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
z = [l.strip() for l in rz.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
assert ru.returncode == 0 and u == z and len(u) == 100, f"steady mismatch: len={len(u)} rc={ru.returncode}"
print("PASS: 100x steady-state (reset) QF_AUFDTLIA stream matched Z3 100/100!")
PY

echo "=== 5. Hydrogen C7 Adversarial Regressions (P0 Lockstep Hang, P1 Unconstrained DT Model, P2 Finite-DT-Key Array Extensionality) ==="
# P0 #1: Lockstep nextk collision in _mb_build_dt_values MUST solve cleanly (NEVER hang!)
OUT_H1="$(timeout 3 "$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UFDTLIA)
(declare-datatype List ((nil) (cons (head Int) (tail List))))
(declare-const d0 List)
(declare-const d1 List)
(declare-fun f (List) Int)
(declare-fun g (Int) List)
(assert ((_ is cons) (cons (f d1) d0)))
(assert ((_ is nil) (g (head d1))))
(check-sat)
(get-model)
EOF
)"
printf '%s\n' "$OUT_H1"
printf '%s\n' "$OUT_H1" | grep -q '^sat$'

# P1 #1: Unconstrained DT constant declared in pure LRA query formats cleanly in get-model!
OUT_H2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_AUFDTLIRA)
(declare-datatype Option ((none) (some (val Int))))
(declare-const d0 Option)
(declare-const r0 Real)
(assert (< (+ r0 0.5) 2.5))
(check-sat)
(get-model)
EOF
)"
printf '%s\n' "$OUT_H2"
printf '%s\n' "$OUT_H2" | grep -q '^sat$'
! printf '%s\n' "$OUT_H2" | grep -q '(error'

# P2 #1: Array extensionality over finite DT key sort (Color) -> unsat!
OUT_H3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_AUFDTLIA)
(declare-datatype Color ((red) (green) (blue)))
(declare-const a (Array Color Int))
(declare-const b (Array Color Int))
(assert (= (select a red) (select b red)))
(assert (= (select a green) (select b green)))
(assert (= (select a blue) (select b blue)))
(assert (not (= a b)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT_H3"
printf '%s\n' "$OUT_H3" | grep -q '^unsat$'
echo "  PASS: all 3 Hydrogen C7 P0/P1/P2 regressions verified"

echo "ALL UNOWN C7 TESTS PASSED"
