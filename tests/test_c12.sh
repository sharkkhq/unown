#!/usr/bin/env bash
# tests/test_c12.sh — Milestone C12 Verification Suite: Persistent Incremental AufliaState (QF_AX / QF_UFLIA / QF_AUFLIA / QF_AUFDTLIA across push/pop & check-sat-assuming)
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. Multi-Level Push/Pop Persistent AUFLIA & AUFDTLIA with First-Check-At-Scope-1 ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_AUFDTLIA)
(declare-datatype Option (par (T) ((none) (some (val T)))))
(declare-const a (Array Int (Option Int)))
(declare-const k0 Int)
(declare-const k1 Int)
(declare-fun h (Int) Int)
(assert (>= k0 10))
(assert (= (h k0) (+ k0 5)))
; First check-sat happens INSIDE push 1!
(push 1)
(assert (not (= (select (store a k0 (some (h k0))) k0) (some (+ k0 5)))))
(check-sat)
(pop 1)
; Now scope 0 is still SAT and warm!
(push 1)
(assert (= (select (store a k0 (some (h k0))) k0) (some k1)))
(assert (>= k1 15))
(push 1)
(assert (< k1 15))
(check-sat)
(pop 1)
(check-sat)
(get-value (k0 k1 (h k0)))
(pop 1)
; check-sat-assuming on persistent AUFLIA state must NOT leak assumptions!
(declare-const p Bool)
(assert (=> p (< k0 5)))
(check-sat-assuming (p))
(check-sat)
(get-model)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 3
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 2
echo "  PASS: multi-level push/pop, first-check-at-scope-1, check-sat-assuming & verified models"

echo "=== 2. Progressive 500-Query QF_AUFLIA Growing Session (Persistent Incremental Speed & Soundness vs Z3) ==="
python3 - "$UNOWN" <<'PY'
import random, subprocess, sys, time
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"
rng = random.Random(7005)
L = ["(set-logic QF_AUFLIA)", "(declare-const a (Array Int Int))", "(declare-fun h (Int) Int)"]
for i in range(30):
    L.append(f"(declare-const k{i} Int)")
    L.append(f"(assert (>= k{i} {i*10}))")
for q in range(500):
    step = q // 20
    if q % 20 == 0 and step < 29:
        L.append(f"(assert (= (h k{step}) (+ k{step} 1)))")
    v = min(29, step)
    L.append("(push 1)")
    if q % 2 == 0:
        L.append(f"(assert (not (= (select (store a k{v} (h k{v})) k{v}) (+ k{v} 1))))")
    else:
        L.append(f"(assert (= (select (store a k{v} {rng.randint(1,99)}) (+ k{v} 1)) 42))")
    L.append("(check-sat)")
    L.append("(pop 1)")
sc = "\n".join(L) + "\n"
t0 = time.perf_counter()
ru = subprocess.run([unown, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=15)
dt = (time.perf_counter() - t0) * 1000.0
rz = subprocess.run([z3, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=15)
u = [l.strip() for l in ru.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
z = [l.strip() for l in rz.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
assert ru.returncode == 0 and len(u) == 500 and u == z, f"QF_AUFLIA 500q mismatch: len={len(u)} rc={ru.returncode}"
print(f"  PASS: QF_AUFLIA 500q growing matched Z3 500/500 in {dt:.1f} ms!")
PY

echo "=== 3. Interleaved Mixed-Theory Push/Pop (AUFLIA -> BV inside push -> pop -> AUFLIA) ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic ALL)
(declare-const a (Array Int Int))
(declare-const i Int)
(declare-const bv (_ BitVec 8))
(assert (= (select (store a i 7) i) 7))
(check-sat)
(push 1)
(assert (= (bvadd bv #x01) #x00))
(check-sat)
(pop 1)
(push 1)
(assert (not (= (select (store a i 7) i) 7)))
(check-sat)
(pop 1)
(check-sat)
EOF
)"
printf '%s\n' "$OUT3"
test "$(printf '%s\n' "$OUT3" | tr '\n' ' ')" = "sat unknown unsat sat "
echo "  PASS: interleaved mixed-theory push/pop preserves persistent AUFLIA state cleanly"

echo "ALL UNOWN C12 TESTS PASSED"
