#!/usr/bin/env bash
# tests/test_c9.sh — Milestone C9 Verification Suite: Long-Lived Incremental Scaling (Simplex Tableau Rollback, SAT Scope Compaction, AUFLIA Fast-Path & Batched Lemmas)
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. Long-Lived QF_LIA 1,000-Query Progressive Growing Session (Exact Simplex Tableau Rollback) ==="
python3 - "$UNOWN" <<'PY'
import random, subprocess, sys, time
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"
rng = random.Random(7002)
L = ["(set-logic QF_LIA)"]
for i in range(60):
    L.append(f"(declare-const x{i} Int)")
    L.append(f"(assert (>= x{i} 0))")
    L.append(f"(assert (<= x{i} 1000))")
for q in range(1000):
    if q % 10 == 0 and q // 10 < 59:
        k = q // 10
        L.append(f"(assert (>= x{k+1} (+ x{k} 1)))")
    v = min(59, q // 10 + 1)
    L.append("(push 1)")
    if q % 2 == 0:
        L.append(f"(assert (< x{v} x0))")
    else:
        L.append(f"(assert (= (+ x{v} x{v-1}) {rng.randint(200, 1500)}))")
    L.append("(check-sat)")
    L.append("(pop 1)")
sc = "\n".join(L) + "\n"
t0 = time.perf_counter()
ru = subprocess.run([unown, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=10)
dt = (time.perf_counter() - t0) * 1000.0
rz = subprocess.run([z3, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=10)
u = [l.strip() for l in ru.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
z = [l.strip() for l in rz.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
assert ru.returncode == 0 and len(u) == 1000 and u == z, f"QF_LIA 1000q mismatch: len={len(u)} rc={ru.returncode}"
print(f"  PASS: QF_LIA 1000q progressive growing matched Z3 1000/1000 in {dt:.1f} ms!")
PY

echo "=== 2. Nested Multi-Level Simplex Push/Pop Soundness (Pivoted Base & Scoped Slack Vars) ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_LIA)
(declare-const x Int)
(declare-const y Int)
(assert (>= (+ x y) 10))
(assert (<= (+ x y) 20))
(push 1)
(declare-const z Int)
(assert (= (+ x z) 5))
(assert (>= z 100))
(push 1)
(assert (>= x 0))
(check-sat)
(pop 1)
(check-sat)
(pop 1)
(assert (= x 7))
(assert (= y 8))
(check-sat)
(push 1)
(assert (= (+ x y) 21))
(check-sat)
(pop 1)
(check-sat)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | tr '\n' ' ')" = "unsat sat sat unsat sat "
echo "  PASS: nested multi-level Simplex push/pop with pivoted base & scoped variables"

echo "=== 3. Long-Lived QF_UF 1,000-Query Progressive Session (SAT Scope-Pop Compaction & Dead-Var Pruning) ==="
python3 - "$UNOWN" <<'PY'
import random, subprocess, sys, time
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"
rng = random.Random(7003)
L = ["(set-logic QF_UF)", "(declare-sort U 0)", "(declare-fun f (U) U)", "(declare-fun g (U U) U)"]
for i in range(80):
    L.append(f"(declare-const u{i} U)")
for q in range(1000):
    if q % 20 == 0 and q // 20 < 79:
        k = q // 20
        L.append(f"(assert (= (f u{k}) u{k+1}))")
    a = rng.randint(0, min(78, q // 20 + 1))
    L.append("(push 1)")
    if q % 2 == 0:
        L.append(f"(assert (not (= (g (f u{a}) u{a+1}) (g u{a+1} (f u{a})))))")
    else:
        L.append(f"(assert (not (= (g u{a} u{a+1}) u0)))")
    L.append("(check-sat)")
    L.append("(pop 1)")
sc = "\n".join(L) + "\n"
t0 = time.perf_counter()
ru = subprocess.run([unown, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=10)
dt = (time.perf_counter() - t0) * 1000.0
rz = subprocess.run([z3, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=10)
u = [l.strip() for l in ru.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
z = [l.strip() for l in rz.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
assert ru.returncode == 0 and len(u) == 1000 and u == z, f"QF_UF 1000q mismatch: len={len(u)} rc={ru.returncode}"
print(f"  PASS: QF_UF 1000q progressive growing matched Z3 1000/1000 in {dt:.1f} ms!")
PY

echo "=== 4. Progressive QF_AUFLIA 250-Query Session (O(1) Arith Cache & Batched Lemmas) ==="
python3 - "$UNOWN" <<'PY'
import random, subprocess, sys, time
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"
rng = random.Random(7005)
L = ["(set-logic QF_AUFLIA)", "(declare-const a (Array Int Int))", "(declare-fun h (Int) Int)"]
for i in range(30):
    L.append(f"(declare-const k{i} Int)")
    L.append(f"(assert (>= k{i} {i*10}))")
for q in range(250):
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
assert ru.returncode == 0 and len(u) == 250 and u == z, f"QF_AUFLIA 250q mismatch: len={len(u)} rc={ru.returncode}"
print(f"  PASS: QF_AUFLIA 250q progressive growing matched Z3 250/250 in {dt:.1f} ms!")
PY

echo "ALL UNOWN C9 TESTS PASSED"
