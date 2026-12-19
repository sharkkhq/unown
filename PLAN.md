# Unown — Master Architecture & Implementation Plan

**Unown** is a total, ground-up, zero-libc **Satisfiability Modulo Theories (SMT)** solver written 100% in Hydro (`.hydro`) and portable Sapphire assembly (`.asm`). Every library module is strictly freestanding (`L0`/`L1`, 0 bytes emitted on import, caller-owned storage, zero artificial limits/caps, 100% contract-verified across `sysv_x64` and `aapcs64`), powering both a standalone SMT-LIB 2.6 CLI (`unown`) and an in-process zero-dependency proof backend for Sapphire (`sapphire prove --solver builtin`, including capability-sandboxed `EXE1` binaries).

---

## 1. Architectural Overview & Layer DAG

```text
L0 (0-byte wire types & constants)
  unown/abi/types.asm            Status, Logic, SortKind, ExprKind, TokenKind, Arena, SolverConfig

L1 (Strictly freestanding solver core — zero OS calls, zero global mutable state)
  unown/core/
    arena.hydro                  Uncapped growable bump arena + dynamic u8/u32/u64/i32 vectors
    hash.hydro                   Open-addressed hash-consing tables (FNV-1a/BLAKE3, dynamic 2x grow)
    bignum.hydro                 Arbitrary-precision BigInt & exact BigRat (uncapped u64 limbs)
    ast.hydro                    Hash-consed Sort & Term DAG, structural sharing, incremental scopes
  unown/sat/
    cdcl.hydro                   2-WL CDCL SAT solver (1-UIP, EVSIDS, LBD, restarts, assumptions)
    inproc.hydro                 Inprocessing (BVE, subsumption, vivification, probing, chrono-BT)
  unown/proof/
    drat.hydro                   DRAT/LRAT proof recorder & independent freestanding checker
    model_check.hydro            Direct unsimplified AST model evaluator (zero false `sat`!)
    alethe.hydro                 Alethe/SMT-LIB proof certificate emitter
  unown/smt2/
    lexer.hydro                  SMT-LIB 2.6 lexer (symbols, |quoted|, "strings", #x/#b, :kw, ;)
    parser.hydro                 S-expr + SMT-LIB 2.6 command/sort/term parser + type checker
    session.hydro                Incremental session (push/pop, define-fun/sort, get-model/value/core)
  unown/theory/
    bus.hydro                    CDCL(T) + Nelson-Oppen shared-equality theory combination engine
    euf.hydro                    Congruence closure + proof-producing E-graph explanations (QF_UF)
    bv.hydro                     Arbitrary-width BitVectors: rewriter + bit-blaster + propagator (QF_BV)
    array.hydro                  Lazy read-over-write + extensionality + word-coalesced RAM (QF_ABV/AX)
    arith/
      simplex.hydro              Dutertre-de Moura exact Dual Simplex + infinitesimals (QF_LRA)
      lia.hydro                  Branch-and-Bound, Gomory/MIR cuts, GCD/Omega tightening (QF_LIA)
      diff.hydro                 Difference Logic Bellman-Ford/SPFA with undo trail (QF_IDL/RDL)
    nla/
      poly.hydro                 Multivariate exact polynomials + Sturm/subresultant root isolation
      nlsat.hydro                Incremental linearization + MCSAT/NLSAT (QF_NRA / QF_NIA)
    fp.hydro                     Exact IEEE-754 floating-point via SymFPU bitvector lowering (QF_FP)
    str.hydro                    Word equations, length reduction (SLIA), Brzozowski regex derivatives
    dt.hydro                     Algebraic datatypes: constructors, selectors, testers, occurs-check
  unown/quant/
    ematch.hydro                 E-matching trigger compiler & ground instantiation engine
    mbqi.hydro                   Model-Based Quantifier Instantiation + Skolemization/NNF
  unown/opt/
    maxsmt.hydro                 MaxSMT / OMT (maximize/minimize, assert-soft, OLL/RC2)
    chc.hydro                    Constrained Horn Clauses (PDR / IC3 invariant synthesis)

L2 (Host OS seam)
  unown/host/os_bridge.asm       Thin std/os/{io,fs,vm,time,thread} bridge (zero logic)

L3 (Standalone CLI & portfolio)
  cli/main.hydro                 CLI flags, -smt2 -in, file mode, parallel portfolio driver
  cli/unown.asm                  std/host_exe.asm native ELF64 / Mach-O / PE32+ entrypoint
```

---

## 2. Core Soundness & Engineering Invariants

1. **Self-Checking `sat`:** Before `check-sat` ever emits `sat`, `unown/proof/model_check.hydro` evaluates every original unsimplified assertion under the candidate model. Any discrepancy triggers an immediate fail-closed `unknown` (and a hard test failure in VAPOR/debug builds).
2. **Proof-Certified `unsat`:** CDCL `unsat` derivations emit DRAT/LRAT steps checkable by an independent ~300-line freestanding checker (`unown/proof/drat.hydro`). Theory lemmas carry explicit minimal conflict explanations.
3. **Fail-Closed Everywhere:** Unrecognized logics, unsupported operators, timeouts (`--timeout`), or memory limits return `unknown` — never silently dropping constraints or guessing.
4. **Zero Artificial Limits or Caps:** All dynamic buffers (arena slabs, clauses, watch lists, DAG nodes, variable tables, bignum limbs, parser stacks, solver trails) grow geometrically (2×) without hard-coded ceilings.
5. **Dual-ABI Contract Proof:** Every `.asm` and compiled `.hydro` unit passes `sapphire check --target sysv_x64,aapcs64 --check-unemitted --std-pin --pin-safe --contracts --lint --fmt` with `0` findings.
6. **VAPOR Differential Oracle:** Every milestone expands `tools/vapor_diff.py` to differentially verify Unown against **Z3** (and **Bitwuzla** / **cvc5** when installed) on randomized AST generators + SMT-COMP known-good corpora. **A single `sat` vs `unsat` disagreement is a stop-the-world P0 bug.**

---

## 3. Milestone Roadmap (M0 – M10)

### M0 — Foundation, Scaffold, Lexer, CLI & VAPOR Harness *(Complete)*
- Repository layout, `sapphire.toml`, `Makefile`, `AGENTS.md`, `README.md`, `PLAN.md`.
- `unown/abi/types.asm` (L0 enums & C-layout structs with `assert *.SIZE`).
- `unown/core/arena.hydro` (L1 freestanding growable byte/u64 allocator & buffers).
- `unown/smt2/lexer.hydro` (L1 full SMT-LIB 2.6 tokenizer: parens, symbols, `|quoted|`, `"strings"`, `:keywords`, `#x`/`#b` bitvectors, numerals/decimals, `;` comments).
- `cli/main.hydro` + `cli/unown.asm` (zero-libc native `./build/unown` supporting `--version`, `--help`, `-smt2 -in`, `(echo ...)`, `(set-logic ...)`, `(set-option ...)`, `(exit)`, fail-closed `unknown` on `(check-sat)`).
- `tools/vapor_diff.py` (differential oracle harness vs `z3`) & `tests/test_m0.sh`.

### M1 — High-Performance CDCL SAT Core + DRAT Proof Verifier *(Complete)*
- **Modules:** `unown/sat/cdcl.hydro`, `unown/proof/drat.hydro`.
- **Features:**
  - Clause arena (32-bit literal indices, inline header `{len, lbd, flags}`, zero per-clause malloc).
  - 2-Watched Literals with blocking literal optimization (cache-friendly propagation).
  - 1-UIP conflict analysis + recursive self-subsuming clause minimization + LBD computation.
  - EVSIDS binary max-heap activity queue + phase saving + Luby / Glucose EMA restarts + periodic learned-clause DB reduction (keeping glue clauses LBD ≤ 2).
  - Incremental `solve_with_assumptions` & `push`/`pop` activation literals (needed by SMT `push`/`pop` and unsat cores!).
  - Independent DRAT proof emitter + freestanding DRAT verifier (`--check-drat`).
  - DIMACS `.cnf` CLI mode (`--dimacs`) for direct SAT benchmarking.
- **VAPOR Gate:** 10,000+ randomized 3-SAT / k-SAT / pigeonhole / Tseitin-circuit instances verified 100% against Z3 + DRAT checker (`0` disagreements, `0` failed DRAT proofs).

### M2 — Complete SMT-LIB 2.6 Frontend, Hash-Consed DAG & Propositional SMT (`QF_BOOL`) *(Complete)*
- **Modules:** `unown/core/hash.hydro`, `unown/core/ast.hydro`, `unown/smt2/parser.hydro`, `unown/smt2/session.hydro`, `unown/proof/model_check.hydro`.
- **Features:**
  - Hash-consed `Sort` & `Term` DAG with structural equality in $O(1)$ (`TermId: u32`).
  - Complete SMT-LIB 2.6 parser & strict sort checker (`declare-const`, `declare-fun`, `define-fun`, `define-sort`, `let`, `assert`, `push`/`pop`, `check-sat`, `check-sat-assuming`, `get-model`, `get-value`, `get-unsat-core`, `reset`, `reset-assertions`, `set-logic`, `set-option`, `echo`, `exit`).
  - Tseitin Boolean encoder + incremental `QF_BOOL` solving + full `model_check` self-verification.
- **VAPOR Gate:** Randomized Boolean + `let`/`define-fun`/`push`/`pop`/`get-value` scripts differentially checked against Z3 (`0` disagreements).

### M3 — Uninterpreted Functions & Equality (`QF_UF`) + CDCL(T) / Nelson-Oppen Bus *(Complete)*
- **Modules:** `unown/theory/bus.hydro`, `unown/theory/euf.hydro`.
- **Features:**
  - CDCL(T) theory interface (`assert_lit`, `propagate`, `check_full`, `explain`, `push`, `pop`, `new_eq` shared-equality queue for Nelson-Oppen convex/polite theory combination).
  - Proof-producing congruence closure: union-find with explanation forest (LCA path extraction for minimal conflict clauses!), signature hash table, eager/lazy disequality watching, undo trail.
- **VAPOR Gate:** 5,000+ random `QF_UF` equality/congruence/transitivity/diamond formulas + SMT-COMP `QF_UF` subset vs Z3 (`0` disagreements).

### M4 — Arbitrary-Width BitVectors (`QF_BV`) *(Complete)*
- **Modules:** `unown/theory/bv.hydro`, `unown/theory/bv_rewrite.hydro`, `unown/theory/bv_blast.hydro`.
- **Features:**
  - Arbitrary widths `1..∞` (fast single-`u64` constant path for `w <= 64`, multi-limb for `w > 64`).
  - Full SMT-LIB `QF_BV` operator set: `concat`, `extract`, `zero_extend`, `sign_extend`, `repeat`, `rotate_left/right`, `bvnot`, `bvand`, `bvor`, `bvxor`, `bvnand`, `bvnor`, `bvxnor`, `bvneg`, `bvadd`, `bvsub`, `bvmul`, `bvudiv`, `bvurem`, `bvsdiv`, `bvsrem`, `bvsmod`, `bvshl`, `bvlshr`, `bvashr`, `bvult/ule/ugt/uge`, `bvslt/sle/sgt/sge`, `bvcomp`.
  - Word-level rewriter (algebraic identities, constant folding, bit-slicing, ITE lifting, strength reduction, structural AIG hashing).
  - Clean bit-blasting into M1 CDCL core + exact model reconstruction & `model_check` verification (including SMT-LIB total division-by-zero semantics: `bvudiv(x, 0) = ~0`, `bvurem(x, 0) = x`).
- **VAPOR Gate:** 20,000+ randomized 1/8/16/32/64/128-bit `QF_BV` formulas + SMT-COMP `QF_BV` subset + Sapphire's non-memory `test_prove_*` `.smt2` corpus vs Z3 (`0` disagreements).

### M5 — Arrays (`QF_ABV`, `QF_AX`) + Sapphire In-Process Integration *(Complete)*
- **Modules:** `unown/theory/array.hydro`.
- **Features:**
  - Lazy read-over-write (`select (store A i v) j`), congruence (`i == j => select A i == select A j`), weak/strong extensionality (`A != B => select A k != select B k`), constant arrays `((as const (Array K V)) v)`.
  - **Word-level coalesced memory optimization:** recognizes contiguous 2/4/8-byte little-endian `store`/`select` patterns over `(Array (_ BitVec 64) (_ BitVec 8))` and emits direct word-level non-overlap lemmas (targeting sub-10 ms on Sapphire's `copy8_disjoint` / `swap_pair` / loop memory-bounds VCs!).
  - **Sapphire Integration:** Mount `sharkkhq/unown` as a submodule (or package) in Sapphire, wire `--solver builtin` directly in-process in `src/verify.asm` (unlocking `sapphire prove` inside zero-syscall Ruby `EXE1` sandboxes!).
- **VAPOR Gate:** 10,000+ random `QF_ABV`/`QF_AX` formulas + **100% of Sapphire's `tests/test_prove_*.sh` suites** (`frontend`, `core`, `loops_calls`, `adversarial`, `equiv`, and real `std/math_f64_bits.asm` proofs) passing with `--solver ./build/unown` and matching Z3 100%!

### M6 — Linear Arithmetic (`QF_LRA`, `QF_LIA`, `QF_IDL`, `QF_RDL`, `QF_AUFLIA`, `QF_AUFLIRA`) *(Complete)*
- **Modules:** `unown/core/bignum.hydro`, `unown/theory/arith/{simplex,lia,diff}.hydro`.
- **Features:**
  - Uncapped arbitrary-precision `BigInt` & exact reduced `BigRat` (Karatsuba/limb ops, Stein/Euclidean GCD).
  - Dutertre-de Moura Dual Simplex with Bland's rule, strict bounds via $(v + \epsilon \cdot \delta)$, tableau pivoting, bound propagation, and minimal infeasible explanation rows.
  - Integer arithmetic (`LIA`): Branch-and-Bound, Gomory & mixed-integer rounding cuts, GCD divisibility checks, equality substitution, and `div`/`mod`/`abs`.
  - Fast Difference Logic (`IDL`/`RDL`) Bellman-Ford/SPFA with negative-cycle conflict extraction.
  - Nelson-Oppen combination with `EUF`, `Array`, and `BV` (`bv2nat`/`int2bv`).
- **VAPOR Gate:** 10,000+ random `QF_LRA`/`QF_LIA`/`QF_IDL`/`QF_AUFLIA` formulas + SMT-COMP subsets vs Z3 (`0` disagreements).

### M7 — Nonlinear Arithmetic (`QF_NRA`, `QF_NIA`) *(Complete)*
- **Modules:** `unown/theory/nla/{poly,nlsat}.hydro`.
- **Features:**
  - Exact sparse multivariate polynomials over `BigInt`/`BigRat`, pseudo-division, subresultant PRS, Sturm real root isolation.
  - Incremental linearization (secant/tangent planes, sign & monotonicity lemmas) integrated into Simplex for fast wins on easy nonlinear formulas.
  - Full **NLSAT / MCSAT** model-constructing calculus with Cylindrical Algebraic Decomposition (CAD) projection for complete `QF_NRA` decision + bounded branching/bit-blasting for `QF_NIA`.
- **VAPOR Gate:** Randomized polynomial systems + SMT-COMP `QF_NRA`/`QF_NIA` subsets vs Z3 (`0` disagreements).

### M8 — Floating-Point (`QF_FP`), Datatypes (`QF_DT`) & Strings/Regex (`QF_S`, `QF_SLIA`) *(Complete)*
- **Modules:** `unown/theory/fp_blast.hydro` + `unown/proof/fp_eval.hydro` *(M8A)*, `unown/theory/dt.hydro` + `unown/proof/dt_eval.hydro` *(M8B)*, `unown/theory/str.hydro` + `unown/proof/str_eval.hydro` *(M8C)*.
- **Features:**
  - *(M8A Complete)* Full IEEE-754 `QF_FP` / `QF_FPBV` / `QF_ABVFP` (all 5 rounding modes `RNE`/`RNA`/`RTP`/`RTN`/`RTZ`, arbitrary `(_ FloatingPoint eb sb)` with `eb <= 60`, subnormals, signed zeros, canonical NaNs, Inf, exact single-rounding `fp.fma`, restoring `fp.div`/`fp.sqrt`, `fp.roundToIntegral`, `to_fp`, Ackermann-congruent `fp.to_ubv/sbv`, `fp.to_ieee_bv`, scope-0 DRAT & independent `BigInt` dyadic `fp_eval.hydro` model verifier).
  - *(M8B Complete)* Algebraic datatypes (`QF_DT` / `QF_UFDT`): `declare-datatype`, mutually recursive `declare-datatypes`, constructors, testers (`(_ is C)` & `is-C`), selectors (matching + wrong-constructor UF congruence), clash/injectivity/occurs-check acyclicity, finite cardinality/pigeonhole, canonical bottom-up ground-tree model builder & independent `dt_eval.hydro` verifier.
  - *(M8C Complete)* Strings & regular expressions (`QF_S`, `QF_SLIA`): all 32 SMT-LIB 2.6 String & RegLan operators, canonical Brzozowski symbolic minterm regex engine (emptiness, shortest witness, exact min/max length bounds, `inter`/`comp`/`diff`/`*`/`+`/`opt`/`range`/`^`/`loop`), scope-exact CDCL(T) over Dual Simplex LIA + character-slot Union-Find pinning & backtracking + independent `str_eval.hydro` verifier.
- **VAPOR Gate:** Differential fuzzing + SMT-COMP `QF_FP`/`QF_S`/`QF_DT` subsets vs Z3 (`0` disagreements).

### M9 — Optimization (`MaxSMT` / `OMT`), Quantifiers, Unsat Cores, Proofs & CHC *(Complete)*
- **Modules:** `unown/opt/omt.hydro`, `unown/quant/quant.hydro`, `unown/proof/alethe.hydro`, `unown/opt/chc.hydro`.
- **Features:**
  - *(M9A Complete)* Optimization Modulo Theories (`maximize`/`minimize`, `get-objectives`, lexicographic multi-objective over `QF_LIA`/`QF_LRA`/`QF_BV`/`QF_ABV` via Primal Simplex `optimize_tableau` with exact `DeltaRat` `v ± epsilon` & `±oo`, LP-guided exponential/binary integer search, O(w) MSB-to-LSB arbitrary-width BV search) + Weighted MaxSMT (`assert-soft :weight :id` via core-guided RC2/OLL + balanced iterative Totalizer across Bool/UF/DT/BV/ABV/LIA/LRA).
  - *(M9B Complete)* First-Order Quantifiers (`forall`/`exists` with De Bruijn AST & capture-free `let` shifting, `:pattern` arbitrary-arity multi-patterns & automatic E-matching, iterative NNF/Skolemization & two-sided proxy elimination, closed finite-universe UF/EPR MBQI, Symbolic MBQI with LRA extreme-vertex snapping for `LIA`/`LRA`/`LIRA`/`BV`/`ABV`, and sound ground Ackermannization for `UFLIA`/`AUFLIA`/`UFLRA`/`UFBV`).
  - *(M9C Complete)* Deletion-based MUS Minimal Unsat Cores (`get-unsat-core`, `:minimal-unsat-cores`), DRAT-backed Alethe Proof Certificates (`get-proof`, `:produce-proofs`, freestanding structural self-checker `alethe.verify_syntax`), and Constrained Horn Clauses (`set-logic HORN`, PDR/IC3 inductive invariant synthesizer with half-space & relational MIC generalization, certified `(get-model)` invariants, and BMC counterexample traces).
- **VAPOR Gate:** Quantified, MaxSMT, unsat-core, and CHC benchmark suites vs Z3 (`0` disagreements).

### M10 — Performance Engineering, Inprocessing & Parallel Portfolio *(Complete)*
- **Modules:** `unown/sat/inproc.hydro`, `unown/host/portfolio.hydro`, `tools/dashboard_vs_z3.py`.
- **Features:**
  - CaDiCaL-grade DRAT RUP-certified SAT inprocessing: failed-literal probing + double-lookahead common consequents, clause vivification (`skip_cref`), forward subsumption + self-subsuming resolution (with learned promotion), and bounded variable elimination (`BVE`) with exact reverse-LIFO witness model reconstruction.
  - Zero-libc multi-threaded parallel SAT portfolio (`-j` / `--threads <N>`, `0` = auto `cpu_count`) via `std/os/thread.asm` + `std/atomic.asm` acquire/release cooperative cancellation, isolated per-worker `SegAlloc`/`SatSolver`/`DratProof`, diversified worker seeds & BVE parity, and mandatory winning model/DRAT verification.
  - Full 14-theory Unown-vs-Z3 Wall/CPU/RSS & soundness benchmark dashboard (`tools/dashboard_vs_z3.py`) + Sapphire default-solver integration.

---

## 4. VAPOR Differential Verification Strategy

`tools/vapor_diff.py` is Unown's continuous soundness shield:
- **Differential oracle:** Runs the exact same `.smt2` query on `./build/unown` and `z3` (and `bitwuzla`/`cvc5` if installed).
- **Hard failure conditions (P0):**
  1. `unown == sat` and `z3 == unsat` (or vice versa) -> **CRITICAL SOUNDNESS BUG!**
  2. `unown` returns `sat` and `z3` rejects Unown's extracted model when substituted back -> **MODEL BUG!**
  3. `unown` crashes, hangs past timeout without clean `unknown`, or leaks memory/fds.
- **Auto-minimization:** Any disagreement is saved under `tests/regressions/` as a permanent regression vector.
