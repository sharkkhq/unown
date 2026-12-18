# Unown — Pure-Sapphire / Hydro Total SMT Solver

**Unown** is a ground-up, zero-libc, full-featured **SMT (Satisfiability Modulo Theories) solver** written 100% in [**Hydro**](https://github.com/sharkkhq/sapphire) and portable [**Sapphire**](https://github.com/sharkkhq/sapphire) assembly.

It serves both as:
1. A **standalone SMT-LIB 2.6 command-line solver** (`./build/unown -smt2 -in` / `./build/unown <file.smt2>`), and
2. A **freestanding, 0-byte-importable Layer-1 library** linkable directly in-process into Sapphire (`sapphire prove --solver builtin`, including capability-sandboxed Ruby `EXE1` binaries with zero `fork`/`exec` dependencies).

## Design Goals

- **Total SMT Coverage:** CDCL SAT + DRAT/LRAT proofs, `QF_UF` (congruence closure), `QF_BV` (arbitrary-width bitvectors), `QF_ABV` / `QF_AX` (arrays + word-aware memory), `QF_LRA` / `QF_LIA` / `QF_IDL` (exact bignum Dual Simplex + Branch-and-Bound + cuts), `QF_NRA` / `QF_NIA` (NLSAT/MCSAT + incremental linearization), `QF_FP` (exact IEEE-754), `QF_S` / `QF_SLIA` (strings & regex), `QF_DT` (algebraic datatypes), quantifiers (E-matching + MBQI), unsat cores, optimization (`MaxSMT` / `OMT`), and CHC (`PDR`/invariant synthesis).
- **Mechanically Verified Soundness:**
  - Independent AST model evaluation on every `sat` result.
  - Independent DRAT/LRAT proof checking for `unsat` derivations.
  - Continuous **VAPOR** differential fuzzing & SMT-COMP corpus validation against `z3` (and `cvc5`/`bitwuzla`).
- **6-ABI Portable & Zero libc:** Runs natively on `sysv_x64`, `aapcs64`, `darwin_a64`, `darwin_x64`, `win64_x64`, `win64_a64`, and bare-metal `EXE1`, with 100% machine-proven Sapphire contracts and zero artificial limits or caps.

## Quick Start

```bash
make            # Compile Hydro modules & assemble native ./build/unown
make check      # Dual-ABI (sysv_x64 + aapcs64) strict contract/lint/fmt verification
make test       # Run M0 unit + CLI + VAPOR differential smoke suite
make vapor      # Run VAPOR differential verification against z3
```

## Roadmap

See [`PLAN.md`](PLAN.md) for the full M0–M10 architecture, theory roadmap, invariants, and VAPOR verification strategy.

## License

MIT
