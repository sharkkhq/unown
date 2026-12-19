#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0 2>/dev/null || true

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNOWN="$ROOT/build/unown"
TMP="$(mktemp -d /tmp/opencode/unown_m0.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

echo "=== 1. CLI --version & --help ==="
"$UNOWN" --version | grep -qE "unown [0-9]+\.[0-9]+\.[0-9]+"
"$UNOWN" --help | grep -q "Unown"
echo "  PASS: --version & --help"

echo "=== 2. SMT-LIB 2.6 Lexer & Command Loop (echo, comments, quoted symbols, hex/bin, fail-closed check-sat) ==="
OUT="$(printf '; leading comment\n(set-logic QF_ABV)\n(echo "hello ""unown""!")\n(declare-const |quoted sym| (_ BitVec 64))\n(assert (= |quoted sym| #x000000000000002a))\n(assert (= #b1010 #xA))\n(check-sat)\n(exit)\n' | "$UNOWN" -smt2 -in)"
printf '%s\n' "$OUT"
printf '%s\n' "$OUT" | grep -qF 'hello "unown"!'
printf '%s\n' "$OUT" | grep -qE '^(sat|unknown)$'
echo "  PASS: stdin SMT-LIB 2.6 command loop + string unescaping + fail-closed check-sat"

echo "=== 3. File mode & syntax error handling ==="
cat > "$TMP/sample.smt2" <<'EOF'
(set-logic QF_BV)
(echo "from-file")
(check-sat)
EOF
FOUT="$("$UNOWN" "$TMP/sample.smt2")"
printf '%s\n' "$FOUT" | grep -q '^from-file$'
printf '%s\n' "$FOUT" | grep -qE '^(sat|unknown)$'

if printf '(unterminated\n' | "$UNOWN" -smt2 -in > "$TMP/bad.out" 2>&1; then
	echo "FAIL: unterminated S-expr should exit nonzero"
	exit 1
fi
grep -q '(error ' "$TMP/bad.out"
echo "  PASS: file mode & malformed S-expr rejection"

echo "=== 4. Large >128 KiB stdin dynamic growth (zero fixed cap) ==="
python3 - <<'PY' | "$UNOWN" -smt2 -in > "$TMP/big.out"
print("(set-logic QF_BV)")
for i in range(4000):
    print(f"(declare-const x_{i} (_ BitVec 64))")
print('(echo "big-ok")')
print("(check-sat)")
PY
grep -q '^big-ok$' "$TMP/big.out"
grep -qE '^(sat|unknown)$' "$TMP/big.out"
echo "  PASS: >128 KiB dynamic stdin growth (zero caps)"

echo "=== 5. VAPOR differential oracle smoke vs Z3 ==="
python3 "$ROOT/tools/vapor_diff.py" --unown "$UNOWN"
echo "ALL UNOWN M0 TESTS PASSED"
