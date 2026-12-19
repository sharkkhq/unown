#!/usr/bin/env bash
# tests/test_c2.sh — Milestone C2 Verification Suite: QF_AX, QF_UFLIA, QF_UFLRA, QF_AUFLIA, QF_AUFLIRA
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. QF_AX (General Arrays Over Uninterpreted Sorts: ROW, Congruence, Extensionality, Push/Pop) ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_AX)
(declare-sort Index 0)
(declare-sort Elem 0)
(declare-const a (Array Index Elem))
(declare-const b (Array Index Elem))
(declare-const i Index)
(declare-const j Index)
(declare-const v Elem)
; ROW-1 unsat
(push 1)
(assert (= i j))
(assert (not (= (select (store a i v) j) v)))
(check-sat)
(pop 1)
; ROW-2 unsat
(push 1)
(assert (not (= i j)))
(assert (not (= (select (store a i v) j) (select a j))))
(check-sat)
(pop 1)
; Extensionality unsat: store(a, i, select(a, i)) == a
(push 1)
(assert (not (= (store a i (select a i)) a)))
(check-sat)
(pop 1)
; Extensionality sat: a != b and store(a, i, v) == store(b, i, v)
(push 1)
(assert (not (= a b)))
(assert (= (store a i v) (store b i v)))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 3
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 1
echo "  PASS: QF_AX ROW-1, ROW-2, extensionality sat & unsat"

echo "=== 2. QF_UFLIA & QF_UFLRA (Combined UF + Linear Int/Real Arithmetic via DTC) ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UFLIA)
(declare-fun f (Int) Int)
(declare-const x Int)
(declare-const y Int)
; Congruence through LIA equality x = y + 1 /\ y = x - 1 -> f(x) = f(y + 1)
(push 1)
(assert (= x (+ y 1)))
(assert (> (f x) (f (+ y 1))))
(check-sat)
(pop 1)
; Sat UFLIA
(push 1)
(assert (< x y))
(assert (= (f x) (+ (f y) 10)))
(check-sat)
(pop 1)
(reset)
(set-logic QF_AUFLIRA)
(declare-const m (Array Int Real))
(declare-const i Int)
(declare-const j Int)
(assert (= (+ (* 2 i) 1) (+ (* 2 j) 1)))
(assert (> (select m i) (+ (select m j) 0.5)))
(check-sat)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 1
echo "  PASS: QF_UFLIA & QF_AUFLIRA Nelson-Oppen / DTC"

echo "=== 3. QF_AUFLIA: Int Arrays, Store Chains, Const Arrays, Nested Arrays & Check-Sat-Assuming ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const b (Array Int Int))
(declare-const i Int)
(declare-const j Int)
; Store chain + arithmetic index equality
(push 1)
(assert (= b (store (store a i 10) (+ i 1) 20)))
(assert (= j (+ i 1)))
(assert (not (= (+ (select b i) (select b j)) 30)))
(check-sat)
(pop 1)
; Const array + store sat
(push 1)
(assert (= a ((as const (Array Int Int)) 7)))
(assert (= b (store a 0 5)))
(assert (= (select b 0) 5))
(assert (= (select b 99) 7))
(check-sat)
(pop 1)
; Const array + store unsat
(push 1)
(assert (= a ((as const (Array Int Int)) 7)))
(assert (= b (store a 0 5)))
(assert (= (select b 99) 5))
(check-sat)
(pop 1)
; Nested 2D Array Int -> (Array Int Int)
(push 1)
(declare-const grid (Array Int (Array Int Int)))
(declare-const row (Array Int Int))
(assert (= row (store (select grid 2) 3 42)))
(assert (not (= (select (select (store grid 2 row) 2) 3) 42)))
(check-sat)
(pop 1)
; Finite Bool-key array extensionality unsat!
(push 1)
(declare-const ba (Array Bool Int))
(assert (= (select ba true) 1))
(assert (= (select ba false) 1))
(assert (not (= ba ((as const (Array Bool Int)) 1))))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT3"
test "$(printf '%s\n' "$OUT3" | grep -c '^unsat$')" -eq 4
test "$(printf '%s\n' "$OUT3" | grep -c '^sat$')" -eq 1
echo "  PASS: QF_AUFLIA store chains, const arrays, 2D nested arrays & Bool-key extensionality"

echo "=== 4. Randomized QF_AX / QF_UFLIA / QF_AUFLIA Differential Fuzzing vs Z3 (200 scripts) ==="
python3 - "$UNOWN" <<'PY'
import random, subprocess, sys
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"

def run(cmd, smt):
    r = subprocess.run(cmd, input=smt, text=True, capture_output=True, timeout=10)
    out = [ln.strip() for ln in r.stdout.splitlines() if ln.strip() in ("sat", "unsat", "unknown")]
    if r.returncode != 0 or not out:
        raise RuntimeError(f"FAIL {cmd}: rc={r.returncode} out={r.stdout!r} err={r.stderr!r}\n{smt}")
    return out[0]

rng = random.Random(20261219)
si = lambda n: f"(- {-n})" if n < 0 else str(n)
sat_c = unsat_c = unk_c = 0
for idx in range(200):
    fam = idx % 3
    lines = []
    if fam == 0:
        lines.append("(set-logic QF_AUFLIA)")
        lines.append("(declare-const a (Array Int Int)) (declare-const b (Array Int Int))")
        lines.append("(declare-const i Int) (declare-const j Int) (declare-const k Int)")
        v1, v2 = rng.randint(-5, 10), rng.randint(-5, 10)
        lines.append(f"(assert (= b (store (store a i {si(v1)}) j {si(v2)})))")
        if rng.random() < 0.5:
            lines.append(f"(assert (= k (+ i {si(rng.randint(-1, 1))})))")
        if rng.random() < 0.5:
            lines.append(f"(assert (= j (+ i {si(rng.randint(-1, 2))})))")
        if rng.random() < 0.5:
            lines.append(f"(assert (not (= (select b k) {si(rng.choice([v1, v2]))})))")
        else:
            lines.append(f"(assert (> (+ (select b i) (select b j)) {si(v1 + v2 + rng.randint(-2, 2))}))")
    elif fam == 1:
        lines.append("(set-logic QF_UFLIA)")
        lines.append("(declare-fun f (Int) Int) (declare-fun g (Int Int) Int)")
        lines.append("(declare-const x Int) (declare-const y Int) (declare-const z Int)")
        lines.append(f"(assert (>= x {si(rng.randint(-3, 3))}))")
        lines.append(f"(assert (<= x {si(rng.randint(2, 6))}))")
        if rng.random() < 0.5:
            lines.append("(assert (= y (+ x 0)))")
        else:
            lines.append(f"(assert (= y (+ x {si(rng.randint(-1, 1))})))")
        lines.append(f"(assert (= (f x) {si(rng.randint(0, 5))}))")
        lines.append(f"(assert (not (= (g (f x) y) (g (f y) x))))")
    else:
        lines.append("(set-logic QF_AX)")
        lines.append("(declare-sort I 0) (declare-sort E 0)")
        lines.append("(declare-const a (Array I E)) (declare-const b (Array I E))")
        lines.append("(declare-const i I) (declare-const j I) (declare-const v E) (declare-const w E)")
        if rng.random() < 0.5:
            lines.append("(assert (= b (store a i v)))")
            lines.append("(assert (= (select b j) w))")
            if rng.random() < 0.5:
                lines.append("(assert (= i j))")
                lines.append("(assert (not (= v w)))")
            else:
                lines.append("(assert (not (= a b)))")
        else:
            lines.append("(assert (= (store a i v) (store b i v)))")
            lines.append("(assert (not (= a b)))")
            if rng.random() < 0.5:
                lines.append("(assert (= (select a i) (select b i)))")
    lines.append("(check-sat)")
    smt = "\n".join(lines) + "\n"
    u = run([unown, "-smt2", "-in"], smt)
    z = run([z3, "-smt2", "-in"], smt)
    if u in ("sat", "unsat") and u != z:
        print(f"[P0 SOUNDNESS BUG] case {idx}: unown={u} z3={z}\n{smt}", file=sys.stderr)
        sys.exit(1)
    if u == "sat":
        sat_c += 1
    elif u == "unsat":
        unsat_c += 1
    else:
        unk_c += 1

print(f"PASS: 200 QF_AX/QF_UFLIA/QF_AUFLIA differential scripts vs Z3 ({sat_c} sat, {unsat_c} unsat, {unk_c} unk, 0 soundness bugs)!")
PY

echo "=== 5. Adversarial P0/P1 Regressions (Hydrogen & DeepSeek Audits) ==="
OUT5="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_AUFLIA)
; Hydrogen P1 #2 & DeepSeek P1-1: false-valued Bool keys & elements in (Array Bool Int) & (Array Int Bool)!
(declare-const abi0 (Array Bool Int))
(assert (= (select abi0 false) 1))
(check-sat)
(reset)
(set-logic QF_AUFLIA)
(declare-const a (Array Int Bool))
(declare-const x Int)
(assert (= (select (store a x false) x) false))
(check-sat)
(reset)
(set-logic QF_UFLIA)
; Hydrogen P1 #3 & DeepSeek P1-2: Int/Real EXPR_ITE inside UF/Arith pre-encodes Bool conds!
(declare-fun f (Int) Int)
(declare-const x Int)
(assert (< x 0))
(assert (= (f (ite (> x 0) x (- x))) 5))
(assert (not (= (f (- x)) 5)))
(check-sat)
(reset)
(set-logic QF_UFLIA)
; DeepSeek P1-3: compound Bool predicate `(> x 0)` as UF arg / Array Bool key!
(declare-fun g (Bool) Int)
(declare-const x Int)
(assert (> x 0))
(assert (= (g (> x 0)) 3))
(check-sat)
(reset)
(set-logic QF_AUFLIA)
; Hydrogen P1 #4: Array-as-key extensionality witness registered in arr_terms!
(declare-const a1 (Array (Array Int Int) Int))
(declare-const a2 (Array (Array Int Int) Int))
(declare-const k1 (Array Int Int))
(assert (= k1 ((as const (Array Int Int)) 0)))
(assert (= (select a1 k1) 0))
(assert (= (select a2 k1) 0))
(assert (not (= a1 a2)))
(check-sat)
(reset)
(set-logic QF_AUFLIA)
; Hydrogen P2 #1: bidirectional store/const default inheritance!
(declare-const a (Array Int Int))
(assert (= (store a 0 1) ((as const (Array Int Int)) 1)))
(assert (= (select a 0) 2))
(check-sat)
EOF
)"
printf '%s\n' "$OUT5"
test "$(printf '%s\n' "$OUT5" | grep -c '^sat$')" -eq 5
test "$(printf '%s\n' "$OUT5" | grep -c '^unsat$')" -eq 1
# C4: Real independently verified get-model & get-value for QF_AUFLIA (cross-verified in Z3!)
OUT5M="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_AUFLIA)
(declare-const a (Array Int Int))
(declare-const x Int)
(declare-fun f (Int) Int)
(assert (= x 42))
(assert (= (select a x) 7))
(assert (= (f x) 9))
(check-sat)
(get-value (x (select a x) (f x)))
(get-model)
EOF
)"
printf '%s\n' "$OUT5M"
printf '%s\n' "$OUT5M" | grep -q '^sat$'
printf '%s\n' "$OUT5M" | grep -qF '((x 42) ((select a x) 7) ((f x) 9))'
printf '%s\n' "$OUT5M" | grep -qF '(define-fun x () Int 42)'
printf '%s\n' "$OUT5M" | grep -qF '(define-fun a () (Array Int Int)'
printf '%s\n' "$OUT5M" | grep -qF '(define-fun f ((x!0 Int)) Int'
# Hydrogen C4 P1 #1 & #3: quoted sort names emit valid |My Sort!val!0|, and unused unsupported-sort decls don't truncate get-model!
OUT5H="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic ALL)
(declare-sort |My Sort| 0)
(declare-const bv (_ BitVec 8))
(declare-const a (Array |My Sort| Int))
(declare-const i |My Sort|)
(assert (= (select a i) 42))
(check-sat)
(get-model)
(get-value (i (select a i)))
EOF
)"
printf '%s\n' "$OUT5H"
printf '%s\n' "$OUT5H" | grep -q '^sat$'
printf '%s\n' "$OUT5H" | grep -qF '|My Sort!val!0|'
printf '%s\n' "$OUT5H" | grep -qF '((i |My Sort!val!0|) ((select a i) 42))'
echo "  PASS: all Hydrogen & DeepSeek adversarial C2/C4 regressions + verified get-model/get-value passed"

echo "ALL UNOWN C2 TESTS PASSED"
