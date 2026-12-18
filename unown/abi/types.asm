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
