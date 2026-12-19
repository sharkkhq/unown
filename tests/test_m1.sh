#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0 2>/dev/null || true

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNOWN="$ROOT/build/unown"
SAPPHIRE="${SAPPHIRE:-$HOME/projects/sapphire/sapphire}"
HYDRO="${HYDRO:-$HOME/projects/sapphire/hydro}"
TMP="$(mktemp -d /tmp/opencode/unown_m1.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

UNAME_S="$(uname -s)"
UNAME_M="$(uname -m)"
if [ "$UNAME_S" = "Darwin" ]; then
	if [ "$UNAME_M" = "arm64" ]; then HOST_ABI="darwin_a64"; else HOST_ABI="darwin_x64"; fi
elif [ "$UNAME_M" = "aarch64" ] || [ "$UNAME_M" = "arm64" ]; then
	HOST_ABI="aapcs64"
else
	HOST_ABI="sysv_x64"
fi

echo "=== 1. L1 Freestanding Unit Tests (scopes, assumptions, unsat cores, budgets, adversarial DRAT, 0-byte leak check) ==="
mkdir -p "$ROOT/build/asm/tests"
"$HYDRO" check "$ROOT/tests/test_sat_unit.hydro"
"$HYDRO" compile --reproducible "$ROOT/tests/test_sat_unit.hydro" -o "$ROOT/build/asm/tests/test_sat_unit.asm"
"$SAPPHIRE" build --target "$HOST_ABI" "$ROOT/tests/test_sat_unit.asm" -o "$TMP/test_sat_unit"
chmod +x "$TMP/test_sat_unit"
"$TMP/test_sat_unit"

echo "=== 2. CLI DIMACS Mode, --check-drat, --drat <file>, --stats & Malformed Input Rejection ==="
# SAT case
OUT_SAT="$(printf 'c sample sat\np cnf 3 3\n1 2 0\n-1 3 0\n-2 -3 0\n' | "$UNOWN" --dimacs --stats -in)"
printf '%s\n' "$OUT_SAT" | grep -q '^s SATISFIABLE$'
printf '%s\n' "$OUT_SAT" | grep -q '^v .* 0$'
printf '%s\n' "$OUT_SAT" | grep -q '^c decisions='

# UNSAT case + --check-drat + --drat file export
OUT_UNSAT="$(printf 'p cnf 2 4\n1 2 0\n1 -2 0\n-1 2 0\n-1 -2 0\n' | "$UNOWN" --dimacs --check-drat --drat "$TMP/proof.drat" -in)"
printf '%s\n' "$OUT_UNSAT" | grep -q '^s UNSATISFIABLE$'
test -s "$TMP/proof.drat"
tail -n 1 "$TMP/proof.drat" | grep -q '^0$'

# Empty formula (SAT) & empty clause (UNSAT + DRAT)
printf 'p cnf 0 0\n' | "$UNOWN" --dimacs -in | grep -q '^s SATISFIABLE$'
printf 'p cnf 0 1\n0\n' | "$UNOWN" --dimacs --check-drat -in | grep -q '^s UNSATISFIABLE$'

# Malformed DIMACS must exit non-zero
if printf 'p cnf 2 1\n1 foo 0\n' | "$UNOWN" --dimacs -in > "$TMP/bad1.out" 2>&1; then
	echo "FAIL: malformed DIMACS token should fail"
	exit 1
fi
if printf 'p cnf 2 1\n1 2\n' | "$UNOWN" --dimacs -in > "$TMP/bad2.out" 2>&1; then
	echo "FAIL: unterminated DIMACS clause should fail"
	exit 1
fi
if "$UNOWN" --bogus-flag > "$TMP/bad3.out" 2>&1; then
	echo "FAIL: unknown CLI option should fail"
	exit 1
fi
grep -q 'error: unknown option' "$TMP/bad3.out"
echo "  PASS: CLI DIMACS, --check-drat, --drat <file>, --stats & malformed/flag rejection"

echo "=== 3. Large >256 KiB DIMACS Formula + Compaction DRAT Regression + Hard PHP(8,7) with DRAT ==="
python3 - <<'PY' > "$TMP/compact_drat.cnf"
# Put original propagation chain (-1 v 2) & (-2 v 3) and 12,000 padding clauses BEFORE unit (1)
# so they enter the clause arena (>65536 words), then unit (1) propagates 2 and 3 at level 0
# through original arena clauses, and PHP(8,7) DB reductions trigger _compact_clauses under --check-drat!
clauses = [[-1, 2], [-2, 3]]
for k in range(12000):
    clauses.append([3, 200 + (k % 50), -(200 + ((k + 1) % 50)), 250 + (k % 50)])
clauses.append([1])
base = 10
pigeons, holes = 8, 7
def v(p, h): return base + p * holes + h + 1
for p in range(pigeons):
    clauses.append([v(p, h) for h in range(holes)] + [-3])
for h in range(holes):
    for p1 in range(pigeons):
        for p2 in range(p1 + 1, pigeons):
            clauses.append([-v(p1, h), -v(p2, h)])
print(f"p cnf 300 {len(clauses)}")
for cl in clauses:
    print(" ".join(map(str, cl)) + " 0")
PY
"$UNOWN" --dimacs --check-drat --stats "$TMP/compact_drat.cnf" | grep -q '^s UNSATISFIABLE$'
echo "  PASS: Level-0 clause arena compaction (>65536 words) + original-clause unit DRAT verified!"
python3 - <<'PY' > "$TMP/php87.cnf"
pigeons, holes = 8, 7
def v(p, h): return p * holes + h + 1
clauses = []
for p in range(pigeons):
    clauses.append([v(p, h) for h in range(holes)])
for h in range(holes):
    for p1 in range(pigeons):
        for p2 in range(p1 + 1, pigeons):
            clauses.append([-v(p1, h), -v(p2, h)])
print(f"p cnf {pigeons * holes} {len(clauses)}")
for cl in clauses:
    print(" ".join(map(str, cl)) + " 0")
PY
PHP_OUT="$("$UNOWN" --dimacs --check-drat --stats "$TMP/php87.cnf")"
printf '%s\n' "$PHP_OUT"
printf '%s\n' "$PHP_OUT" | grep -q '^s UNSATISFIABLE$'
echo "  PASS: PHP(8,7) solved & DRAT-verified!"

echo "=== 4. VAPOR Differential SAT Oracle vs Z3 (1,000 cases with --check-drat) ==="
python3 "$ROOT/tools/vapor_diff.py" --mode sat --unown "$UNOWN" --count 1000 --check-drat
echo "ALL UNOWN M1 TESTS PASSED"
