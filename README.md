# Unown

**A zero-libc, pure-Sapphire/Hydro SMT & SAT solver — fast, self-checking, and embeddable anywhere.**

**Unown** is a ground-up SMT-LIB 2.6/2.7 and DIMACS SAT solver written 100% in [**Hydro**](https://github.com/sharkkhq/sapphire) and portable [**Sapphire**](https://github.com/sharkkhq/sapphire) assembly. It compiles to a single **~1.5 MiB static native executable** with **zero C/C++ runtime, zero `libc`, zero global mutable state, and 100% machine-proven ABI contracts** across `sysv_x64` and `aapcs64`.

Unown runs both as a **standalone drop-in SMT/SAT solver** (`unown`) and as a **freestanding Layer-1 library** embedded in-process across the Sapphire ecosystem — powering `sapphire prove`, Defogger formal remediation, and capability-sandboxed `EXE1` binaries with zero external dependencies.

---

## Why Unown

- **Faster in steady state, not just cold start:** Beats both **Z3 5.4.1** and **cvc5 1.5.0** across all 7 long-lived progressive & industrial incremental tracks (**19.0× faster than Z3**, **31.4× faster than cvc5** overall across 6,500 queries) and sweeps all 5 incremental `(push 1)/(pop 1)` benchmarks (**4.7× faster than Z3**, **2.9× faster than cvc5**).
- **Tiny, flat memory footprint:** **~19–22 MiB peak RSS** across thousands of incremental `push`/`pop` and `(reset)` cycles (vs. 32–63 MiB for Z3 and 24–136 MiB for cvc5), with zero artificial limits or fixed caps.
- **Mechanically verified soundness:**
  - **Zero unchecked `sat`:** Every `sat` model is checked against the *original unsimplified assertions* by an independent AST evaluator before returning `sat`.
  - **Proof-certified `unsat`:** CDCL `unsat` derivations emit DRAT proofs verified by an independent freestanding checker (`unown/proof/drat.hydro`), alongside Alethe proof certificates (`unown/proof/alethe.hydro`) and deletion-based MUS minimal unsat cores.
  - **Fail-closed:** Unsupported fragments, resource limits, or internal anomalies always return `unknown` — never a guessed `sat` or `unsat`.
- **Zero libc, 100% contract-proven:** Every `.asm` and compiled `.hydro` module passes `sapphire check --target sysv_x64,aapcs64 --check-unemitted --std-pin --pin-safe --contracts --lint --fmt` with **0 findings**.

---

## Benchmarks

All numbers below were measured on Linux x86-64 using `os.wait4` kernel wall/CPU/RSS accounting against **Z3 5.4.1** and **cvc5 1.5.0** with **0 cross-solver soundness disagreements**. Reproduce on your machine with `make bench`.

### 1. Long-Lived Progressive & Industrial Incremental Sessions (`make bench-long`, 6,500 Queries)

Single persistent solver process per track with progressively growing base assertion sets + nested `push`/`pop` queries:

| Benchmark | Queries | Unown 1.0 | Z3 5.4.1 | cvc5 1.5.0 | vs Z3 | vs cvc5 | Peak RSS (U / Z / C) |
|---|---:|---:|---:|---:|---:|---:|---|
| `QF_BV` 1,000q growing | 1,000 | **162.7 ms** | 636.1 ms | 345.3 ms | **3.91×** | **2.12×** | 18.8 / 35.8 / 34.6 MiB |
| `QF_LIA` 2,000q growing | 2,000 | **214.3 ms** | 259.3 ms | 4,046.1 ms | **1.21×** | **18.88×** | 18.8 / 34.6 / 28.3 MiB |
| `QF_UF` 2,000q growing | 2,000 | **45.9 ms** | 100.5 ms | 306.4 ms | **2.19×** | **6.68×** | 18.8 / 30.9 / 24.3 MiB |
| `QF_ABV` 500q growing | 500 | **225.5 ms** | 15,076.5 ms | 21,352.5 ms | **66.84×** | **94.67×** | 18.8 / 63.1 / 136.2 MiB |
| `QF_AUFLIA` 500q growing | 500 | **56.8 ms** | 58.5 ms | 217.0 ms | **1.03×** | **3.82×** | 18.8 / 33.0 / 24.9 MiB |
| Ind. 64-bit BV BMC 200q | 200 | **92.0 ms** | 130.2 ms | 142.9 ms | **1.42×** | **1.55×** | 18.8 / 33.8 / 32.6 MiB |
| Ind. 100-Job LIA Sched 300q | 300 | **62.0 ms** | 66.2 ms | 556.3 ms | **1.07×** | **8.97×** | 18.8 / 34.8 / 28.8 MiB |
| **TOTAL (7/7 sweep)** | **6,500** | **859.2 ms** | **16,327.3 ms** | **26,966.5 ms** | **19.00×** | **31.39×** | **18.8** / 63.1 / 136.2 MiB |

### 2. Multi-Theory Steady-State & One-Shot Suites (`make bench-steady`, 19 Theories)

| Regime | Workload | Soundness Bugs | Unown 1.0 | Z3 5.4.1 | vs Z3 Wall | vs Z3 CPU | Peak RSS (U / Z) |
|---|---|---:|---:|---:|---:|---:|---|
| **Incremental `(push 1)/(pop 1)`** | 500 queries (5 theories × 100) | **0** | **58.4 ms** | 276.1 ms | **4.72×** | **4.87×** | 21.6 / 34.0 MiB |
| **Steady-State `(reset)` Stream** | 950 scripts (**1,282** queries, 19 theories) | **0** | **1,062.8 ms** | 5,053.4 ms | **4.75×** | **4.79×** | 21.6 / 52.0 MiB |
| **One-Shot Cold Start** | 950 independent spawns (19 theories) | **0** | **2,214.1 ms** | 21,288.4 ms | **9.61×** | **10.54×** | 21.9 / 45.1 MiB |

Steady-state `(reset)` highlights vs. Z3 5.4.1: `OMT/MaxSMT` **64.6×**, `QF_NIA` **50.4×**, `Quantifiers` **34.9×**, `QF_BOOL` **25.3×**, `QF_LIA` **22.4×**, `QF_DT` **22.0×**, `QF_AX` **19.5×**, `QF_AUFDTLIA` **18.7×**, `QF_AUFBV` **17.4×**, `QF_UF` **16.5×**, `QF_UFBV` **16.1×**, `QF_ABV` **14.7×**, `QF_LRA` **14.1×**, `QF_FP` **13.2×**, `QF_AUFLIA` **12.1×**, `QF_BV+Ovf` **10.4×**, `CHC/HORN` **5.12×** (vs. Z3 Spacer).

---

## Supported Theories & Features

| Domain | Logics & Capabilities |
|---|---|
| **Propositional & SAT** | 2-WL CDCL, 1-UIP, EVSIDS, LBD/Glucose EMA restarts, CaDiCaL-grade DRAT-certified inprocessing (FLP, vivification, subsumption/SSR, BVE + witness reconstruction), zero-libc multi-threaded portfolio (`-j N`) |
| **Equality & UF** | Incremental level-0 committed EUF congruence closure with minimal proof-forest explanations (`QF_UF`) |
| **BitVectors** | Arbitrary-width bit-blasting, algebraic/commutative canonicalization, sparse multipliers, all 8 SMT-LIB 2.7 overflow predicates (`bvnego`/`bvuaddo`/`bvsaddo`/`bvusubo`/`bvssubo`/`bvumulo`/`bvsmulo`/`bvsdivo`) (`QF_BV`) |
| **Arrays & Combined BV** | Extensional weak-equivalence arrays, `const` arrays, Bool-valued/Bool-keyed arrays, Ackermann + finite-domain uninterpreted sorts (`QF_ABV`, `QF_AX`, `QF_UFBV`, `QF_AUFBV`) |
| **Linear Arithmetic** | Arbitrary-precision `BigInt`/`BigRat` with zero-alloc 64-bit inline fast-paths, Dual Simplex with CSC column lists, Markowitz sparsity pivoting + Bland anti-cycling, exact `DeltaRat` strict inequalities, exact tableau `push`/`pop` rollback, Gomory cuts, Branch-and-Bound, Euclidean `div`/`mod`/`abs`/`divisible` (`QF_LRA`, `QF_LIA`, `QF_IDL`, `QF_RDL`, `QF_LIRA`) |
| **Nonlinear Arithmetic** | Exact multivariate polynomials, Sturm/subresultant real algebraic root isolation, incremental linearization (`QF_NRA`, `QF_NIA`) |
| **Floating-Point** | Exact IEEE-754 SymFPU bit-blasting across all 5 rounding modes, subnormals, canonical NaN, single-rounding FMA, BV/FP conversions (`QF_FP`, `QF_FPBV`, `QF_ABVFP`) |
| **Algebraic Datatypes** | Monomorphic & parametric `par` datatypes (on-demand monomorphization), `(as ctor sort)`, mutually recursive DTs, occurs-check acyclicity, finite-domain cardinality, qualified models (`QF_DT`, `QF_UFDT`) |
| **5-Theory Combination** | Persistent incremental unified DTC + Lazy Array + DT + UF + LIA/LRA engine with independent verified models (`QF_UFLIA`, `QF_UFLRA`, `QF_AUFLIA`, `QF_AUFLIRA`, `QF_DTLIA`, `QF_UFDTLIA`, `QF_AUFDTLIA`, `QF_AUFDTLIRA`) |
| **Strings & Regex** | Word equations, LIA length reduction, Brzozowski regex derivatives (`re.inter`/`re.comp`/`re.diff`/`re.loop`/`re.^`), `str.replace_all`, Unicode escapes, legacy SMT-COMP aliases (`QF_S`, `QF_SLIA`) |
| **Quantifiers** | Capture-free De Bruijn quantifiers, arbitrary-arity `:pattern` E-matching, finite-universe UF MBQI, symbolic LIA/LRA/BV MBQI, ground Ackermannization |
| **Optimization & CHC** | Lexicographic & unbounded `minimize`/`maximize` (`OMT`), weighted `assert-soft` RC2/OLL MaxSMT, `HORN` PDR/IC3 inductive invariant synthesis with unsat-core cube pre-shrinking |
| **Proofs & Cores** | Verified `(get-model)` / `(get-value ...)`, `:named` & deletion-based MUS `(get-unsat-core)`, DRAT (`--check-drat` / `--drat`), Alethe `(get-proof)` |

---

## Quick Start

### Build & Test

Requires the [Sapphire](https://github.com/sharkkhq/sapphire) toolchain (`~/projects/sapphire/{sapphire,hydro}` by default; override via `SAPPHIRE=` / `HYDRO=`):

```bash
make              # Compile all Hydro modules & assemble native ./build/unown
make check        # Hydro type-check + dual-ABI (sysv_x64 & aapcs64) contract/lint/fmt verification
make test         # Build, prove contracts, and run all 22 regression & VAPOR suites
make install      # Install ./build/unown to $(PREFIX)/bin/unown (default /usr/local/bin)
```

### Standalone CLI Usage

```bash
# SMT-LIB 2.6 / 2.7 file or streaming stdin
unown problem.smt2
unown -smt2 -in < stream.smt2

# DIMACS CNF SAT with multi-threaded portfolio & independent DRAT verification
unown --dimacs -j 4 --check-drat formula.cnf
unown --dimacs --drat proof.drat --stats formula.cnf
```

---

## Using Unown in the Sapphire Ecosystem

### 1. As the Default Solver for `sapphire prove` & Defogger

Sapphire discovers `unown` automatically (via `sapphire.toml`, `PATH`, or `../unown/build/unown`). To pin an explicit path in any project's `sapphire.toml` v2 manifest:

```toml
[tools]
unown = "/usr/local/bin/unown"
```

Then run Sapphire verification normally (zero Z3 dependency required):

```bash
sapphire prove src/module.asm
```

### 2. In-Process Layer-1 Embedding (Zero Syscalls, Zero Globals)

Every solver module under `unown/` follows a strict `L0 -> L1 -> L2 -> L3` DAG:

- **`L0` (`unown/abi/types.asm`):** 0-byte wire constants, enums, and C-layout structs with compile-time `SIZE` assertions.
- **`L1` (`unown/{core,sat,proof,smt2,theory,quant,opt}/`):** Strictly freestanding — **zero OS syscalls, zero `std/os/*` imports, zero global mutable state, 0 bytes emitted on import**, caller-owned `std/alloc/seg.asm` allocator. Directly embeddable in Sapphire host binaries, bare-metal targets, and capability-sandboxed `EXE1` executables.
- **`L2` (`unown/host/`):** Thin host OS I/O, VM, and parallel thread portfolio bridge.
- **`L3` (`cli/`):** Standalone zero-libc `unown` CLI executable.

Add Unown as a package in your project's `sapphire.toml`:

```toml
[packages]
unown = "/path/to/unown/unown"
```

Then import `unown/abi/types.asm` and the compiled Layer-1 modules (`build/asm/unown/...`) in Hydro or Sapphire assembly, pass your caller-owned `SegAlloc`, and emit only the regions you use.

---

## Repository Layout

```text
unown/
  abi/      L0 wire types & ABI layout assertions (types.asm)
  core/     hash/OutBuf (std/ds/hashmap + std/hash/fnv), inline-64b bignum/BigRat/DeltaRat, AST DAG
  sat/      2-WL CDCL core, CaDiCaL-grade DRAT inprocessing, DIMACS parser
  proof/    DRAT checker, Alethe emitter, independent model verifiers (model_check/dt/str/fp/auflia)
  smt2/     SMT-LIB 2.6/2.7 lexer, parser, incremental session driver
  theory/   euf, bus, bv_blast, fp_blast, array, simplex, nla/poly, dt, str, auflia, ufbv
  quant/    De Bruijn E-matching, MBQI, Ackermannization
  opt/      OMT / RC2 MaxSMT, CHC/HORN PDR/IC3
  host/     L2 OS bridge & multi-threaded SAT portfolio
cli/        L3 zero-libc native CLI driver (main.hydro, unown.asm)
tests/      22 end-to-end & adversarial regression suites (M0–M10, C2–C12)
tools/      VAPOR differential fuzzer & multi-solver benchmark harnesses
```

See [`PLAN.md`](PLAN.md) for the full architecture and [`AGENTS.md`](AGENTS.md) for engineering and soundness invariants.

## License

MIT — see [`LICENSE`](LICENSE).
