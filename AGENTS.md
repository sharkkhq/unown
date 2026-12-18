# Unown — Agent Engineering Guide

Inherits toolchain conventions from `~/projects/sapphire/AGENTS.md`, `~/projects/sapphire/std/AGENTS.md`, and `~/projects/sapphire/tools/hydro/AGENTS.md`. Read `PLAN.md` before designing or modifying any subsystem.

## Core Rules

1. **Zero libc / Pure Sapphire & Hydro:** Every Unown module is portable Sapphire `.asm` or Hydro `.hydro` compiled by `~/projects/sapphire/{sapphire,hydro}`. Reuse `~/projects/sapphire/std/` first (`~/projects/sapphire/sapphire api --search <sym>`); never duplicate `std/` data structures, hashes, parsers, or OS facades.
2. **Strict Layer DAG (`L0 -> L1 -> L2 -> L3`):**
   - `L0` (`unown/abi/`): 0-byte constants, enums, C-layout structs, and `assert Struct.SIZE == ...`.
   - `L1` (`unown/{core,sat,proof,smt2,theory,quant,opt}/`): strictly freestanding — **zero OS syscalls, zero `std/os/*` imports, zero global mutable state**, caller-owned arena/memory, 0 bytes emitted on `import`, embeddable in-process inside `./sapphire` and capability-sandboxed Ruby `EXE1` binaries.
   - `L2` (`unown/host/`): host OS I/O, timing, memory mapping, and multi-threaded portfolio workers (`std/os/*`).
   - `L3` (`cli/`): standalone zero-libc `unown` SMT-LIB 2.6 CLI executable via `std/host_exe.asm`.
3. **No Artificial Limits or Caps:** Dynamic grow-by-2x buffers for arenas, AST nodes, clauses, watch lists, trails, variable tables, bignum limbs, and SMT-LIB2 token/output streams.
4. **Pin, Style & Contract Discipline:**
   - Single literal tab (`\t`) per block level in `.asm` and `.hydro`; plain English, prefix-free exports; no C-isms (`ctx`, `buf`, `sz`, `foo_t`, `NULL`).
   - Never clobber `abi.s5` (`r15` / `x28`) or `x18` on `darwin_a64`/`win64_a64`.
   - Keep `// hydro: function ...` annotations above every public `.asm` contract consumed by Hydro.
   - Every `.asm` and compiled `.hydro` module must pass `sapphire check --target sysv_x64,aapcs64 --check-unemitted --std-pin --pin-safe --contracts --lint --fmt` with `0` findings.

## Ruthless Soundness Invariants (NEVER Violate)

An SMT solver is the Trusted Computing Base of formal verification. A single false `unsat` destroys trust.

1. **Zero Unchecked `sat`:** Every `sat` model MUST pass an independent, direct AST evaluator (`unown/proof/model_check.hydro`) against the original unsimplified assertions before returning `sat`. Any mismatch is an immediate internal soundness bug (`unknown` + loud diagnostic in debug/VAPOR).
2. **Proof-Certified `unsat`:** The CDCL SAT core emits DRAT/LRAT proof steps verified by an independent freestanding checker (`unown/proof/drat.hydro`). Every theory solver produces minimal, checkable conflict explanations.
3. **Fail-Closed Discipline:** Unsupported theories, timeouts, resource limits, or internal anomalies MUST return `unknown` — NEVER guess `sat` or `unsat`.
4. **VAPOR Differential Verification:** Every milestone MUST run `tools/vapor_diff.py` against `z3` (and `cvc5`/`bitwuzla` when installed) over randomized formulas + known-good SMT-COMP corpora. **Any `sat` vs `unsat` disagreement is a stop-the-world P0 defect.**

## Review & Workflow Protocol

- **Design before editing:** Outline invariants, tradeoffs, and data layouts before implementing each milestone.
- **Swarm & cross-review:** Pair **Gemini 4 Neon** and **DeepSeek V4.1 Flash 1214 (`deepseek/deepseek-flash`)** for parallel implementation & cross-review; use **Gemini 4 Hydrogen** as primary adversarial reviewer (Gemini 4 Carbon only in exceptional cases).
- **Commit small & push every milestone** after proving every change with real tests, contract verification, and VAPOR differential runs.
