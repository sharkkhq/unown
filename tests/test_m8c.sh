#!/usr/bin/env bash
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. Brzozowski Symbolic Regex Engine (inter, comp, diff, *, +, opt, range, ^, loop) ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_S)
(declare-const x String)
; Intersection of [a-z]+ and [0-9]+ is empty -> unsat!
(push 1)
(assert (str.in_re x (re.inter (re.+ (re.range "a" "z")) (re.+ (re.range "0" "9")))))
(check-sat)
(pop 1)
; Regex complement + loop: x matches [a-b]{2,3} AND does NOT match "aa" or "ab" -> sat (e.g. "ba"!)
(push 1)
(assert (str.in_re x ((_ re.loop 2 3) (re.range "a" "b"))))
(assert (not (str.in_re x (re.union (str.to_re "aa") (str.to_re "ab")))))
(assert (<= (str.len x) 2))
(check-sat)
(get-model)
(get-value (x (str.len x) (str.in_re x (re.range "a" "b"))))
(pop 1)
; Regex power & diff: x in ("a"^3) \ "aaa" -> unsat!
(assert (str.in_re x (re.diff ((_ re.^ 3) (str.to_re "a")) (str.to_re "aaa"))))
(check-sat)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 1
echo "  PASS: Brzozowski symbolic regex inter/comp/diff/loop/power"

echo "=== 2. Word Equations, Length LIA, Prefix/Suffix/Contains/At/Substr/Indexof/Replace ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_SLIA)
(declare-const x String)
(declare-const y String)
; Length contradiction: x ++ "a" = x -> unsat!
(push 1)
(assert (= (str.++ x "a") x))
(check-sat)
(pop 1)
; Exact word equation + length LIA: x ++ y = "hello", len(x) = 2 -> x = "he", y = "llo"!
(push 1)
(assert (= (str.++ x y) "hello"))
(assert (= (str.len x) 2))
(check-sat)
(get-value (x y (str.substr (str.++ x y) 1 3) (str.indexof (str.++ x y) "ll" 0) (str.replace (str.++ x y) "ll" "LL")))
(pop 1)
; String-Int conversions: to_code, from_code, to_int, from_int, is_digit
(declare-const n Int)
(assert (= (str.to_code x) 65))
(assert (= (str.from_int 42) y))
(assert (= (str.to_int y) n))
(assert (str.is_digit (str.at y 0)))
(check-sat)
(get-value (x y n))
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 1
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 2
printf '%s\n' "$OUT2" | grep -qF '((x "he") (y "llo") ((str.substr (str.++ x y) 1 3) "ell") ((str.indexof (str.++ x y) "ll" 0) 2) ((str.replace (str.++ x y) "ll" "LL") "heLLo"))'
printf '%s\n' "$OUT2" | grep -qF '((x "A") (y "42") (n 42))'
echo "  PASS: word equations, LIA lengths, substr/indexof/replace & string-int conversions"

echo "=== 3. Unicode Escapes, Lexicographic Order & Incremental push/pop ==="
OUT3="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_SLIA)
(declare-const s String)
(assert (= (str.len "a""b") 3))
(assert (= (str.to_code "\u{2ffff}") 196607))
(assert (str.< "a" s))
(assert (str.< s "c"))
(assert (= (str.len s) 1))
(check-sat)
(get-value (s))
(push 1)
(assert (= s "b"))
(check-sat)
(pop 1)
(push 1)
(assert (not (= s "b")))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT3"
printf '%s\n' "$OUT3" | grep -qF '((s "b"))'
test "$(printf '%s\n' "$OUT3" | grep -c '^sat$')" -eq 2
test "$(printf '%s\n' "$OUT3" | grep -c '^unsat$')" -eq 1
echo "  PASS: Unicode escapes, lexicographic order & incremental push/pop"

echo "=== 4. Adversarial P0/P1 Regressions (Hydrogen & DeepSeek Audits) ==="
OUT4="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_SLIA)
; Hydrogen P0: str.from_code exclusions inside str.< interval must NOT be false unsat!
(declare-const x String)
(assert (str.< "a" x))
(assert (str.< x "e"))
(assert (= (str.len x) 1))
(assert (not (= x (str.from_code (+ 97 1)))))
(assert (not (= x (str.from_code (+ 97 2)))))
(check-sat)
(get-value (x))
(reset)
(set-logic QF_SLIA)
; DeepSeek P0-1: symbolic str.to_re, non-literal re.range & huge re.loop fail closed to unknown (NEVER unsat!)
(declare-const y String)
(assert (= y ""))
(assert (str.in_re "" (str.to_re y)))
(check-sat)
(reset)
(set-logic QF_SLIA)
(declare-const z String)
(assert (= z ""))
(assert (str.in_re z ((_ re.loop 0 300) (str.to_re "a"))))
(check-sat)
(reset)
(set-logic QF_SLIA)
; DeepSeek P0-2: str.< with str.from_code & str.contains with str.from_int
(declare-const s String)
(assert (= (str.len s) 1))
(assert (str.< s (str.from_code 97)))
(check-sat)
(reset)
(set-logic QF_SLIA)
(declare-const s2 String)
(assert (= (str.len s2) 1))
(assert (str.contains s2 (str.from_int 0)))
(check-sat)
(reset)
(set-logic QF_SLIA)
; DeepSeek P0-3 & Hydrogen P1-1: near-i64::MAX str.to_int = sat, >i64::MAX fails closed to unknown (zero internal error!)
(assert (= (str.to_int "9223372036854775807") 9223372036854775807))
(check-sat)
(reset)
(set-logic QF_SLIA)
(assert (= (str.to_int "100000000000000000000") (- 1)))
(check-sat)
(reset)
(set-logic QF_SLIA)
; DeepSeek P1-1 & P1-2: str.replace & non-const str.from_int exact length consistency -> unsat!
(assert (= (str.len (str.replace "abc" "a" "XY")) 1))
(check-sat)
(reset)
(set-logic QF_SLIA)
(declare-const n Int)
(assert (= n 123))
(assert (= (str.len (str.from_int n)) 1))
(check-sat)
(reset)
(set-logic QF_SLIA)
; DeepSeek P1-3: div inside str.from_int -> sat!
(declare-const sd String)
(assert (= (str.len sd) 1))
(assert (str.contains sd (str.from_int (div 4 2))))
(check-sat)
(reset)
(set-logic QF_SLIA)
; Hydrogen P1-3: get-value on (str.len x) after pure-Bool sat!
(declare-const sx String)
(declare-const sb Bool)
(assert sb)
(check-sat)
(get-value ((str.len sx) (= sx "")))
EOF
)"
printf '%s\n' "$OUT4"
printf '%s\n' "$OUT4" | grep -qF '((x "d"))'
printf '%s\n' "$OUT4" | grep -qF '(((str.len sx) 0) ((= sx "") true))'
test "$(printf '%s\n' "$OUT4" | grep -c '^sat$')" -eq 6
test "$(printf '%s\n' "$OUT4" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT4" | grep -c '^unknown$')" -eq 3
echo "  PASS: all Hydrogen & DeepSeek adversarial M8C P0/P1 regressions verified"

echo "=== 5. VAPOR Differential QF_S / QF_SLIA Fuzzer vs Z3 (1,000 scripts + Z3 model check) ==="
python3 tools/vapor_diff.py --mode str --unown "$UNOWN" --count 1000 --seed 20261219

echo "ALL UNOWN M8C TESTS PASSED"
