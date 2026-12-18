// unown/abi/types.asm — Layer 0: Unown Core Constants, Enums & Wire Structs
// Emits 0 bytes on import. Zero dependencies. Portable across all 6 canonical ABIs.

module_version 0, 1, 0

// Solver decision status (strictly fail-closed)
enum Status
	UNSAT
	SAT
	UNKNOWN
	ERR
end
assert Status.COUNT == 4

STATUS_UNSAT   = 0 // advise:ignore enum-opportunity
STATUS_SAT     = 1
STATUS_UNKNOWN = 2
STATUS_ERR     = 3
assert STATUS_ERR == Status.ERR

// SMT-LIB 2.6 logics
enum Logic
	ALL
	QF_BOOL
	QF_UF
	QF_BV
	QF_ABV
	QF_AX
	QF_LRA
	QF_LIA
	QF_IDL
	QF_RDL
	QF_AUFLIA
	QF_AUFLIRA
	QF_NRA
	QF_NIA
	QF_FP
	QF_FPBV
	QF_S
	QF_SLIA
	QF_DT
	AUFLIA
	BV
end
assert Logic.COUNT == 21

// SMT-LIB 2.6 token kinds
enum TokenKind
	EOF
	LPAREN
	RPAREN
	SYMBOL
	KEYWORD
	NUMERAL
	DECIMAL
	HEX
	BIN
	STRING
	ERROR
end
assert TokenKind.COUNT == 11

TOK_EOF     = 0 // advise:ignore enum-opportunity
TOK_LPAREN  = 1
TOK_RPAREN  = 2
TOK_SYMBOL  = 3
TOK_KEYWORD = 4
TOK_NUMERAL = 5
TOK_DECIMAL = 6
TOK_HEX     = 7
TOK_BIN     = 8
TOK_STRING  = 9
TOK_ERROR   = 10
assert TOK_ERROR == TokenKind.ERROR

// Sort kinds for hash-consed DAG (M2+)
enum SortKind
	BOOL
	BITVEC
	ARRAY
	INT
	REAL
	FP
	STRING
	REGLAN
	DATATYPE
	UNINTERP
end
assert SortKind.COUNT == 10

// Caller-owned bump arena header (24 bytes)
struct Arena, layout=c
	base:     u64
	cursor:   u64
	capacity: u64
end
assert Arena.SIZE == 24

// SMT-LIB 2.6 token span (32 bytes)
struct Token, layout=c
	kind:   u64
	offset: u64
	length: u64
	line:   u64
end
assert Token.SIZE == 32

// SMT-LIB 2.6 lexer state (32 bytes)
struct Lexer, layout=c
	source: u64
	length: u64
	pos:    u64
	line:   u64
end
assert Lexer.SIZE == 32

// Solver configuration (40 bytes)
struct SolverConfig, layout=c
	logic:         u64
	timeout_ms:    u64
	check_models:  u64
	check_drat:    u64
	produce_cores: u64
end
assert SolverConfig.SIZE == 40

// Solver telemetry counters (40 bytes)
struct SolverStats, layout=c
	decisions:     u64
	propagations:  u64
	conflicts:     u64
	theory_lemmas: u64
	restarts:      u64
end
assert SolverStats.SIZE == 40

// ============================================================================
// M1: CDCL SAT Solver & DRAT Proof Wire Types
// ============================================================================

// SAT variable truth assignments
VAL_UNDEF = 0 // advise:ignore enum-opportunity
VAL_TRUE  = 1
VAL_FALSE = 2

// Sentinel values for 32-bit SAT indices
LIT_NONE  = 0xffffffff
CREF_NONE = 0xffffffff
HEAP_NONE = 0xffffffff

// Clause arena header metadata bits (bits 0..23 store LBD)
CLAUSE_LBD_MASK = 0x00ffffff
CLAUSE_LEARNED  = 0x01000000
CLAUSE_DELETED  = 0x02000000
CLAUSE_USED     = 0x04000000

// DRAT proof stream step header encoding (bit 31 = delete flag, bits 0..30 = length)
DRAT_ADD      = 0
DRAT_DEL      = 1
DRAT_DEL_BIT  = 0x80000000
DRAT_LEN_MASK = 0x7fffffff

// 2-Watched-Literal entry with blocking literal (8 bytes)
struct SatWatch, layout=c
	blocker: u32
	cref:    u32
end
assert SatWatch.SIZE == 8

// Per-literal dynamic watch list (16 bytes)
struct SatWatchList, layout=c
	data: u64
	len:  u32
	cap:  u32
end
assert SatWatchList.SIZE == 16

// Dynamic u32 vector (16 bytes)
struct VecU32, layout=c
	data: u64
	len:  u32
	cap:  u32
end
assert VecU32.SIZE == 16

// DRAT proof step stream (40 bytes)
struct DratProof, layout=c
	alloc:     u64
	steps:     u64
	steps_len: u64
	steps_cap: u64
	enabled:   u32
	oom:       u32
end
assert DratProof.SIZE == 40

// Independent original CNF clause log for model checking & DRAT verification (40 bytes)
struct ClauseLog, layout=c
	alloc:       u64
	words:       u64
	words_len:   u64
	words_cap:   u64
	num_clauses: u64
end
assert ClauseLog.SIZE == 40

// Freestanding CDCL SAT solver state (464 bytes, zero global mutable state)
struct SatSolver, layout=c
	alloc:                   u64
	proof:                   u64
	num_vars:                u32
	var_cap:                 u32
	val:                     u64
	saved_phase:             u64
	seen:                    u64
	level:                   u64
	reason:                  u64
	activity:                u64
	heap:                    u64
	heap_pos:                u64
	heap_len:                u32
	_pad_heap:               u32
	watches:                 u64
	clauses:                 u64
	clause_len:              u32
	clause_cap:              u32
	deleted_words:           u32
	num_orig:                u32
	learned_data:            u64
	learned_len:             u32
	learned_cap:             u32
	trail:                   u64
	trail_len:               u32
	trail_cap:               u32
	trail_lim:               u64
	decision_level:          u32
	trail_lim_cap:           u32
	qhead:                   u32
	_pad_qhead:              u32
	learnt:                  u64
	learnt_len:              u32
	learnt_cap:              u32
	analyze_stack:           u64
	analyze_stack_cap:       u32
	_pad_as:                 u32
	toclear:                 u64
	toclear_len:             u32
	toclear_cap:             u32
	lbd_stamp:               u64
	lbd_stamp_cap:           u32
	lbd_mark:                u32
	min_stamp:               u64
	min_stamp_cap:           u32
	min_mark:                u32
	scopes:                  u64
	scopes_len:              u32
	scopes_cap:              u32
	assumps:                 u64
	assumps_len:             u32
	assumps_cap:             u32
	unsat_core:              u64
	unsat_core_len:          u32
	unsat_core_cap:          u32
	tmp_clause:              u64
	tmp_clause_cap:          u32
	_pad_tc:                 u32
	var_inc:                 u64
	cla_inc:                 u32
	_pad_ci:                 u32
	fast_lbd_ema:            u64
	slow_lbd_ema:            u64
	slow_trail_ema:          u64
	conflicts_since_restart: u64
	luby_index:              u64
	next_reduce:             u64
	reduce_interval:         u64
	conflict_budget:         u64
	decisions:               u64
	propagations:            u64
	conflicts:               u64
	restarts:                u64
	reductions:              u64
	unsat_permanent:         u32
	oom:                     u32
	assump_active:           u32
	_pad_end:                u32
end
assert SatSolver.SIZE == 464
