#!/usr/bin/env bash
# tests/test_m10.sh — Milestone M10 Verification Suite: CaDiCaL SAT Inprocessing, Parallel Portfolio & Full Dashboard
set -euo pipefail

UNOWN="${1:-./build/unown}"
TMPDIR_M10="/tmp/opencode/unown_m10_$$"
mkdir -p "$TMPDIR_M10"
trap 'rm -rf "$TMPDIR_M10"' EXIT

echo "=== 1. Generate Pigeonhole PHP(6,5) UNSAT & Hard BVE-Eliminable SAT Benchmarks ==="
python3 - "$TMPDIR_M10" <<'PY'
import os, random, sys

out_dir = sys.argv[1]

def write_php(path, pigeons, holes):
    # var(p, h) = p * holes + h + 1
    clauses = []
    for p in range(pigeons):
        clauses.append([p * holes + h + 1 for h in range(holes)])
    for h in range(holes):
        for p1 in range(pigeons):
            for p2 in range(p1 + 1, pigeons):
                clauses.append([-(p1 * holes + h + 1), -(p2 * holes + h + 1)])
    with open(path, "w") as f:
        f.write(f"p cnf {pigeons * holes} {len(clauses)}\n")
        for c in clauses:
            f.write(" ".join(map(str, c)) + " 0\n")

write_php(os.path.join(out_dir, "php65.cnf"), 6, 5)
write_php(os.path.join(out_dir, "php76.cnf"), 7, 6)

# Structured SAT circuit with many low-occurrence BVE-eliminable gate variables!
rng = random.Random(20261219)
nvars = 120
assign = [rng.choice([True, False]) for _ in range(nvars + 1)]
clauses = []
# Chain of XOR/AND gate definitions (low occurrences -> BVE eliminates aggressively!)
for v in range(21, nvars + 1):
    a = rng.randint(1, v - 1)
    b = rng.randint(1, v - 1)
    va = assign[a]
    vb = assign[b]
    assign[v] = (va and vb)
    # Tseitin for v <-> (a /\ b): (~v \/ a), (~v \/ b), (v \/ ~a \/ ~b)
    clauses.append([-v, a])
    clauses.append([-v, b])
    clauses.append([v, -a, -b])
# Plus 200 random satisfied 3-clauses over the variables
for _ in range(200):
    vs = rng.sample(range(1, nvars + 1), 3)
    cl = []
    for v in vs:
        cl.append(v if rng.random() < 0.5 else -v)
    if not any((l > 0 and assign[l]) or (l < 0 and not assign[-l]) for l in cl):
        cl[0] = -cl[0]
    clauses.append(cl)
with open(os.path.join(out_dir, "bve_sat.cnf"), "w") as f:
    f.write(f"p cnf {nvars} {len(clauses)}\n")
    for c in clauses:
        f.write(" ".join(map(str, c)) + " 0\n")
PY

echo "=== 2. CaDiCaL Inprocessing (FLP + Vivification + Subsumption/SSR + BVE) with --check-drat ==="
OUT_U1="$("$UNOWN" --dimacs --check-drat --stats "$TMPDIR_M10/php65.cnf")"
printf '%s\n' "$OUT_U1" | grep -q '^s UNSATISFIABLE$'
OUT_U2="$("$UNOWN" --dimacs --check-drat "$TMPDIR_M10/php76.cnf")"
printf '%s\n' "$OUT_U2" | grep -q '^s UNSATISFIABLE$'
OUT_S1="$("$UNOWN" --dimacs --check-drat --stats "$TMPDIR_M10/bve_sat.cnf")"
printf '%s\n' "$OUT_S1" | grep -q '^s SATISFIABLE$'
OUT_S2="$("$UNOWN" --dimacs --no-inproc --check-drat "$TMPDIR_M10/bve_sat.cnf")"
printf '%s\n' "$OUT_S2" | grep -q '^s SATISFIABLE$'
echo "  PASS: Inprocessing + BVE model reconstruction + DRAT proof verification on PHP(6,5), PHP(7,6) & BVE-SAT"

echo "=== 3. Zero-Libc Parallel Portfolio (-j 4, --threads 0 auto, --check-drat, --drat file) ==="
OUT_P1="$("$UNOWN" --dimacs -j 4 --check-drat --drat "$TMPDIR_M10/p65.drat" --stats "$TMPDIR_M10/php65.cnf")"
printf '%s\n' "$OUT_P1"
printf '%s\n' "$OUT_P1" | grep -q '^s UNSATISFIABLE$'
test -s "$TMPDIR_M10/p65.drat"
OUT_P2="$("$UNOWN" --dimacs --threads 4 --check-drat --stats "$TMPDIR_M10/bve_sat.cnf")"
printf '%s\n' "$OUT_P2" | grep -q '^s SATISFIABLE$'
OUT_P3="$("$UNOWN" --dimacs --threads 0 --check-drat "$TMPDIR_M10/php76.cnf")"
printf '%s\n' "$OUT_P3" | grep -q '^s UNSATISFIABLE$'
echo "  PASS: Multi-threaded Parallel Portfolio (4T & auto-threads) with DRAT & model verification"

echo "=== 4. VAPOR Differential SAT + Inprocessing + DRAT Stress Run (500 instances vs Z3) ==="
python3 tools/vapor_diff.py --mode sat --unown "$UNOWN" --count 500 --seed 20261219

echo "ALL UNOWN M10 TESTS PASSED"
