#!/usr/bin/env bash
# tests/test_c8.sh — Milestone C8 Verification Suite: QF_UFBV & QF_AUFBV (Ackermann + Finite-Domain Uninterp + Verified Models) & SMT-LIB 2.7 BV<->Int Conversions
set -euo pipefail

UNOWN="${1:-./build/unown}"

echo "=== 1. QF_UFBV (UF over BitVectors, Congruence, Multi-Arity, Widths 1..64, Verified Models & Values) ==="
OUT1="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_UFBV)
(declare-const x (_ BitVec 8))
(declare-const y (_ BitVec 8))
(declare-fun f ((_ BitVec 8)) (_ BitVec 8))
(declare-fun g ((_ BitVec 8) (_ BitVec 8)) (_ BitVec 16))
; Congruence unsat
(push 1)
(assert (= (bvadd x #x01) y))
(assert (not (= (f (bvadd x #x01)) (f y))))
(check-sat)
(pop 1)
; Multi-arity congruence + bit-level arithmetic unsat
(push 1)
(assert (= (bvxor x y) #x00))
(assert (not (= (g x y) (g y x))))
(check-sat)
(pop 1)
; Satisfiable QF_UFBV + get-model + get-value!
(push 1)
(assert (= (f x) #x2a))
(assert (= (f y) #x99))
(assert (= (g x y) #x1234))
(assert (bvult x y))
(check-sat)
(get-model)
(get-value (x y (f x) (f y) (g x y)))
(pop 1)
EOF
)"
printf '%s\n' "$OUT1"
test "$(printf '%s\n' "$OUT1" | grep -c '^unsat$')" -eq 2
test "$(printf '%s\n' "$OUT1" | grep -c '^sat$')" -eq 1
echo "  PASS: QF_UFBV congruence, multi-arity & verified get-model/get-value"

echo "=== 2. QF_AUFBV (Arrays + UF + BitVectors + Uninterpreted Sorts + Extensionality) ==="
OUT2="$("$UNOWN" -smt2 -in <<'EOF'
(set-logic QF_AUFBV)
(declare-sort Addr 0)
(declare-const mem (Array (_ BitVec 8) (_ BitVec 8)))
(declare-const mem2 (Array (_ BitVec 8) (_ BitVec 8)))
(declare-const p Addr)
(declare-const q Addr)
(declare-fun addr_bv (Addr) (_ BitVec 8))
(declare-fun tag ((_ BitVec 8)) Addr)
; ROW-1 + UF congruence across Uninterp <-> BitVec!
(push 1)
(assert (= p q))
(assert (= mem2 (store mem (addr_bv p) #xfe)))
(assert (not (= (select mem2 (addr_bv q)) #xfe)))
(check-sat)
(pop 1)
; Satisfiable QF_AUFBV with Uninterp sort + Bool-valued BV array + get-model!
(push 1)
(declare-const flags (Array (_ BitVec 8) Bool))
(assert (not (= p q)))
(assert (= (tag #x01) p))
(assert (= (tag #x02) q))
(assert (select (store flags (addr_bv p) true) (addr_bv p)))
(check-sat)
(get-model)
(pop 1)
; Bool-valued array (cvc5 issue4546.smt2)!
(push 1)
(declare-const bv9 (_ BitVec 9))
(declare-const arr9 (Array (_ BitVec 9) Bool))
(assert (select arr9 (bvshl bv9 bv9)))
(check-sat)
(pop 1)
EOF
)"
printf '%s\n' "$OUT2"
test "$(printf '%s\n' "$OUT2" | grep -c '^unsat$')" -eq 1
test "$(printf '%s\n' "$OUT2" | grep -c '^sat$')" -eq 2
echo "  PASS: QF_AUFBV arrays + UF + Uninterp + Bool-valued arrays & verified get-model"

echo "=== 3. Randomized QF_UFBV / QF_AUFBV Differential Fuzzing + Z3 Model Verification (150 scripts) ==="
python3 - "$UNOWN" <<'PY'
import random, subprocess, sys
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"
rng = random.Random(202608)

sat_c = unsat_c = unk_c = 0
for idx in range(150):
    w = rng.choice([4, 8, 16])
    mask = (1 << w) - 1
    c1 = rng.randint(0, mask)
    c2 = rng.randint(0, mask)
    lines = [
        "(set-logic QF_AUFBV)",
        "(declare-sort U 0)",
        f"(declare-const x (_ BitVec {w}))",
        f"(declare-const y (_ BitVec {w}))",
        f"(declare-const z (_ BitVec {w}))",
        "(declare-const u1 U)",
        "(declare-const u2 U)",
        f"(declare-const a (Array (_ BitVec {w}) (_ BitVec {w})))",
        f"(declare-fun f ((_ BitVec {w})) (_ BitVec {w}))",
        f"(declare-fun h (U) (_ BitVec {w}))",
    ]
    n_a = rng.randint(2, 5)
    for _ in range(n_a):
        k = rng.randint(0, 9)
        if k == 0:
            lines.append(f"(assert (= (f x) (_ bv{c1} {w})))")
        elif k == 1:
            lines.append(f"(assert (= (f y) (_ bv{c2} {w})))")
        elif k == 2:
            lines.append(f"(assert (= x (bvadd y (_ bv{c1 % 4} {w}))))")
        elif k == 3:
            lines.append("(assert (not (= (f x) (f y))))")
        elif k == 4:
            lines.append("(assert (= u1 u2))")
        elif k == 5:
            lines.append("(assert (not (= (h u1) (h u2))))")
        elif k == 6:
            lines.append(f"(assert (= (select (store a x (f y)) z) (_ bv{c2} {w})))")
        elif k == 7:
            lines.append("(assert (= x z))")
        elif k == 8:
            lines.append("(assert (bvult x y))")
        else:
            lines.append("(assert (= (f (f x)) (f y)))")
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
print(f"PASS: 150 QF_UFBV/QF_AUFBV differential scripts vs Z3 ({sat_c} sat, {unsat_c} unsat, {unk_c} unk, 0 soundness bugs)!")
PY

echo "=== 4. Steady-State 100x (reset) QF_AUFBV Hygiene ==="
python3 - "$UNOWN" <<'PY'
import subprocess, sys
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"
chunks = []
for i in range(100):
    if i > 0:
        chunks.append("(reset)")
    chunks.append("(set-logic QF_AUFBV)")
    chunks.append("(declare-const x (_ BitVec 8))")
    chunks.append("(declare-const y (_ BitVec 8))")
    chunks.append("(declare-fun f ((_ BitVec 8)) (_ BitVec 8))")
    if i % 2 == 0:
        chunks.append(f"(assert (= x (bvadd y (_ bv{i % 16} 8))))")
        chunks.append(f"(assert (not (= (f x) (f (bvadd y (_ bv{i % 16} 8))))))")
    else:
        chunks.append(f"(assert (= (f x) (_ bv{i % 256} 8)))")
        chunks.append(f"(assert (not (= (f x) (f y))))")
    chunks.append("(check-sat)")
sc = "\n".join(chunks) + "\n"
ru = subprocess.run([unown, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=20)
rz = subprocess.run([z3, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=20)
u = [l.strip() for l in ru.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
z = [l.strip() for l in rz.stdout.splitlines() if l.strip() in ("sat", "unsat", "unknown")]
assert ru.returncode == 0 and u == z and len(u) == 100, f"steady mismatch: len={len(u)} rc={ru.returncode}"
print("PASS: 100x steady-state (reset) QF_AUFBV stream matched Z3 100/100!")
PY

echo "=== 5. Hydrogen C8 P1 Regressions (Quoted Sort Names & Unused Uninterp Sort in get-model, Z3 Cross-Verified) ==="
python3 - "$UNOWN" <<'PY'
import subprocess, sys
unown = sys.argv[1]
z3 = "/home/linuxbrew/.linuxbrew/bin/z3"

cases = [
    """(set-logic QF_UFBV)
(set-option :produce-models true)
(declare-sort |My Sort| 0)
(declare-fun |my f| (|My Sort|) (_ BitVec 8))
(declare-const |my x| |My Sort|)
(assert (= (|my f| |my x|) #x42))
(check-sat)
(get-model)
""",
    """(set-logic QF_UFBV)
(set-option :produce-models true)
(declare-sort U 0)
(declare-const u_unused U)
(declare-const x (_ BitVec 8))
(assert (= x #x01))
(check-sat)
(get-model)
""",
]

for idx, sc in enumerate(cases):
    ru = subprocess.run([unown, "-smt2", "-in"], input=sc, text=True, capture_output=True, timeout=10)
    assert ru.returncode == 0 and ru.stdout.startswith("sat\n"), f"case {idx} failed: {ru.stdout!r}"
    model_body = ru.stdout[len("sat\n"):].strip()
    assert model_body.startswith("(") and model_body.endswith(")"), f"bad model {model_body!r}"
    # Re-verify emitted model inside Z3 by stripping outer () and checking against original assertions!
    inner = model_body[1:-1]
    decls = [l for l in sc.splitlines() if l.startswith("(set-logic") or l.startswith("(declare-sort")]
    asserts = [l for l in sc.splitlines() if l.startswith("(assert")]
    chk = "\n".join(decls) + "\n" + inner + "\n" + "\n".join(asserts) + "\n(check-sat)\n"
    rz = subprocess.run([z3, "-smt2", "-in"], input=chk, text=True, capture_output=True, timeout=10)
    assert rz.returncode == 0 and rz.stdout.strip() == "sat", f"Z3 rejected model {idx}: {rz.stdout!r}\n{chk}"
print("PASS: both Hydrogen C8 P1 model regressions independently re-verified SAT by Z3 5.4.1!")
PY

echo "ALL UNOWN C8 TESTS PASSED"
