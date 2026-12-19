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
	HORN
end
assert Logic.COUNT == 22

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
	PARAM
	RM
end
assert SortKind.COUNT == 12

SORT_BOOL     = 0 // advise:ignore enum-opportunity
SORT_BITVEC   = 1
SORT_ARRAY    = 2
SORT_INT      = 3
SORT_REAL     = 4
SORT_FP       = 5
SORT_STRING   = 6
SORT_REGLAN   = 7
SORT_DATATYPE = 8
SORT_UNINTERP = 9
SORT_PARAM    = 10
SORT_RM       = 11
assert SORT_RM == SortKind.RM

// Term DAG node kinds (M2+)
enum ExprKind
	TRUE
	FALSE
	CONST
	PARAM
	NOT
	AND
	OR
	XOR
	IMPLIES
	EQ
	DISTINCT
	ITE
	APPLY
	NUMERAL
	DECIMAL
	BV_LIT
	STRING_LIT
	FORALL
	EXISTS
	BVAR
end
assert ExprKind.COUNT == 20

EXPR_TRUE       = 0 // advise:ignore enum-opportunity
EXPR_FALSE      = 1
EXPR_CONST      = 2
EXPR_PARAM      = 3
EXPR_NOT        = 4
EXPR_AND        = 5
EXPR_OR         = 6
EXPR_XOR        = 7
EXPR_IMPLIES    = 8
EXPR_EQ         = 9
EXPR_DISTINCT   = 10
EXPR_ITE        = 11
EXPR_APPLY      = 12
EXPR_NUMERAL    = 13
EXPR_DECIMAL    = 14
EXPR_BV_LIT     = 15
EXPR_STRING_LIT = 16
EXPR_FORALL     = 17
EXPR_EXISTS     = 18
EXPR_BVAR       = 19
assert EXPR_BVAR == ExprKind.BVAR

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
	inproc_disabled:         u32
	skip_cref:               u32
	_pad_end:                u32
	cancel_ptr:              u64
	seed:                    u64
	next_inproc:             u64
	inproc_rounds:           u64
end
assert SatSolver.SIZE == 504

// ============================================================================
// M2: Hash-Consed AST DAG, Model Checker & SMT-LIB 2.6 Session Wire Types
// ============================================================================

ID_NONE        = 0xffffffff
TERM_PURE_BOOL  = 1
TERM_PURE_UF    = 2
TERM_PURE_BV    = 4
TERM_PURE_ABV   = 8
TERM_PURE_ARITH = 16
TERM_PURE_FP    = 32
TERM_PURE_DT    = 64
TERM_PURE_STR   = 128
TERM_HAS_QUANT  = 256

// Interned symbol span in AstContext.str_bytes (16 bytes)
struct SymSpan, layout=c
	off:  u64
	len:  u32
	hash: u32
end
assert SymSpan.SIZE == 16

// Hash-consed Sort DAG node (32 bytes)
struct SortNode, layout=c
	kind:     u32
	name:     u32
	param0:   u32
	param1:   u32
	args_off: u32
	args_len: u32
	hash:     u64
end
assert SortNode.SIZE == 32

// Hash-consed Term DAG node (40 bytes)
struct TermNode, layout=c
	kind:     u32
	sort:     u32
	sym:      u32
	aux:      u32
	args_off: u32
	args_len: u32
	hash:     u64
	flags:    u32
	aux2:     u32
end
assert TermNode.SIZE == 40

// Dynamic grow-by-2x byte output buffer (32 bytes)
struct OutBuf, layout=c
	alloc: u64
	data:  u64
	len:   u64
	cap:   u64
end
assert OutBuf.SIZE == 32

// Caller-owned hash-consed Symbol / Sort / Term DAG context (168 bytes)
struct AstContext, layout=c
	alloc:         u64
	str_bytes:     u64
	str_len:       u64
	str_cap:       u64
	syms:          u64
	syms_len:      u32
	syms_cap:      u32
	sym_ht:        u64
	sym_ht_cap:    u32
	_pad0:         u32
	sorts:         u64
	sorts_len:     u32
	sorts_cap:     u32
	sort_args:     u64
	sort_args_len: u32
	sort_args_cap: u32
	sort_ht:       u64
	sort_ht_cap:   u32
	bool_sort:     u32
	terms:         u64
	terms_len:     u32
	terms_cap:     u32
	term_args:     u64
	term_args_len: u32
	term_args_cap: u32
	term_ht:       u64
	term_ht_cap:   u32
	true_term:     u32
	false_term:    u32
	oom:           u32
	dt_sorts:      u64
	dt_sorts_len:  u32
	dt_sorts_cap:  u32
	dt_ctors:      u64
	dt_ctors_len:  u32
	dt_ctors_cap:  u32
	dt_sels:             u64
	dt_sels_len:         u32
	dt_sels_cap:         u32
	quants:              u64
	quants_len:          u32
	quants_cap:          u32
	quant_var_sorts:     u64
	quant_var_sorts_len: u32
	quant_var_sorts_cap: u32
	quant_pats:          u64
	quant_pats_len:      u32
	quant_pats_cap:      u32
	quant_pat_terms:     u64
	quant_pat_terms_len: u32
	quant_pat_terms_cap: u32
end
assert AstContext.SIZE == 280

// Read-only candidate model view for independent AST model_check (24 bytes)
struct ModelView, layout=c
	term_to_lit:  u64
	sat_vals:     u64
	map_len:      u32
	num_sat_vars: u32
end
assert ModelView.SIZE == 24

// Sort declaration or define-sort macro record (24 bytes)
struct SortDecl, layout=c
	sym:       u32
	arity:     u32
	is_alias:  u32
	body_sort: u32
	scope_lvl: u32
	_pad:      u32
end
assert SortDecl.SIZE == 24

// Function / constant declaration or define-fun record (32 bytes)
struct FunDecl, layout=c
	sym:        u32
	ret_sort:   u32
	params_off: u32
	arity:      u32
	is_defined: u32
	body_term:  u32
	const_term: u32
	scope_lvl:  u32
end
assert FunDecl.SIZE == 32

// Named assertion tracking for get-unsat-core (16 bytes)
struct NamedAssert, layout=c
	sym:     u32
	term:    u32
	act_lit: u32
	encoded: u32
end
assert NamedAssert.SIZE == 16

// Incremental push/pop scope watermark (48 bytes)
struct ScopeFrame, layout=c
	sort_decls_len:      u32
	fun_decls_len:       u32
	fun_param_sorts_len: u32
	asserts_len:         u32
	named_len:           u32
	non_bool_cnt:        u32
	encoded_trail_len:   u32
	non_uf_cnt:          u32
	non_bv_cnt:          u32
	non_abv_cnt:         u32
	non_arith_cnt:       u32
	non_fp_cnt:          u32
	non_dt_cnt:          u32
	dt_sorts_len:        u32
	dt_ctors_len:        u32
	dt_sels_len:         u32
	non_str_cnt:         u32
	_pad_sf3:            u32
	objs_len:            u32
	softs_len:           u32
end
assert ScopeFrame.SIZE == 80

// Freestanding incremental SMT-LIB 2.6 session (288 bytes)
struct SmtSession, layout=c
	alloc:               u64
	ast:                 u64
	sat:                 u64
	out:                 u64
	logic:               u64
	last_status:         u64
	produce_models:      u32
	produce_cores:       u32
	print_success:       u32
	has_logic:           u32
	should_exit:         u32
	oom:                 u32
	sort_decls:          u64
	sort_decls_len:      u32
	sort_decls_cap:      u32
	fun_decls:           u64
	fun_decls_len:       u32
	fun_decls_cap:       u32
	fun_param_sorts:     u64
	fun_param_sorts_len: u32
	fun_param_sorts_cap: u32
	asserts:             u64
	asserts_len:         u32
	asserts_cap:         u32
	non_bool_cnt:        u32
	non_uf_cnt:          u32
	named:               u64
	named_len:           u32
	named_cap:           u32
	scopes:              u64
	scopes_len:          u32
	scopes_cap:          u32
	term_to_lit:         u64
	term_to_lit_cap:     u32
	non_bv_cnt:          u32
	encoded_trail:       u64
	encoded_trail_len:   u32
	encoded_trail_cap:   u32
	last_assumps:        u64
	last_assumps_len:    u32
	last_assumps_cap:    u32
	check_drat:          u32
	non_abv_cnt:         u32
	drat_log:            u64
	drat_proof:          u64
	bus:                 u64
	bv:                  u64
	arr:                 u64
	arith:               u64
	non_arith_cnt:       u32
	non_fp_cnt:          u32
	fp:                  u64
	dt:                  u64
	non_dt_cnt:          u32
	non_str_cnt:         u32
	str_st:              u64
	objs:                u64
	objs_len:            u32
	objs_cap:            u32
	softs:               u64
	softs_len:           u32
	softs_cap:           u32
	produce_proofs:      u32
	minimal_cores:       u32
	chc_preds:           u64
	chc_preds_len:       u32
	chc_preds_cap:       u32
	auflia_model:        u64 // *abi.AufliaModelView (owned when non-zero)
	ufbv_model:          u64 // opaque *UfbvModel handle (owned when non-zero)
	auflia_inc:          u64 // opaque *LocalSolver persistent incremental AUFLIA handle (owned when non-zero)
end
assert SmtSession.SIZE == 400

// ============================================================================
// M3: Proof-Producing EUF Congruence Closure & CDCL(T) / Nelson-Oppen Bus
// ============================================================================

EUF_REASON_NONE = 0 // advise:ignore enum-opportunity
EUF_REASON_LIT  = 1
EUF_REASON_CONG = 2

ATOM_EQ      = 1 // advise:ignore enum-opportunity
ATOM_BOOL_UF = 2

// Watched disequality record in EUF (16 bytes)
struct EufDiseq, layout=c
	u:       u32
	v:       u32
	sat_lit: u32
	_pad:    u32
end
assert EufDiseq.SIZE == 16

// Per-node dynamic use-list header in EUF (16 bytes)
struct EufUseList, layout=c
	ptr: u64
	len: u32
	cap: u32
end
assert EufUseList.SIZE == 16

// Undo record for a single EUF union-find + proof-forest merge (24 bytes)
struct EufMergeRec, layout=c
	r1:              u32
	r2:              u32
	old_u2_len:      u32
	edge_a:          u32
	old_root:        u32
	old_dropped_len: u32
end
assert EufMergeRec.SIZE == 24

// EUF incremental push/pop scope watermark (16 bytes)
struct EufScope, layout=c
	merge_len:  u32
	diseq_len:  u32
	shared_len: u32
	_pad:       u32
end
assert EufScope.SIZE == 16

// Nelson-Oppen shared equality queue entry (16 bytes)
struct SharedEq, layout=c
	u:    u32
	v:    u32
	lit:  u32
	_pad: u32
end
assert SharedEq.SIZE == 16

// Proof-producing EUF congruence closure state (272 bytes, zero global state)
struct EufSolver, layout=c
	alloc:           u64
	ast:             u64
	num_nodes:       u32
	node_cap:        u32
	term_to_euf:     u64
	term_to_euf_cap: u32
	true_node:       u32
	euf_to_term:     u64
	false_node:      u32
	oom:             u32
	uf_parent:       u64
	uf_size:         u64
	uf_next:         u64
	use_lists:       u64
	proof_parent:    u64
	proof_src:       u64
	proof_dst:       u64
	proof_kind:      u64
	proof_lit:       u64
	sig_buckets:     u64
	sig_next:        u64
	in_sig:          u64
	sig_ht_cap:      u32
	sig_ht_live:     u32
	merges:          u64
	merges_len:      u32
	merges_cap:      u32
	diseqs:          u64
	diseqs_len:      u32
	diseqs_cap:      u32
	scopes:          u64
	scopes_len:      u32
	scopes_cap:      u32
	shared_eqs:      u64
	shared_eqs_len:  u32
	shared_eqs_cap:  u32
	visit_stamp:     u64
	edge_stamp:      u64
	visit_mark:      u32
	edge_mark:       u32
	conflict_flag:   u32
	conflict_u:      u32
	conflict_v:      u32
	conflict_lit:    u32
	sig_dropped:     u64
	sig_dropped_len: u32
	sig_dropped_cap: u32
end
assert EufSolver.SIZE == 280

// CDCL(T) theory atom linking a SAT literal to EUF/theory semantics (24 bytes)
struct TheoryAtom, layout=c
	kind:      u32
	sat_lit:   u32
	term_id:   u32
	u_node:    u32
	v_node:    u32
	scope_lvl: u32
end
assert TheoryAtom.SIZE == 24

// Concrete function-table entry for independent QF_UF model verification (24 bytes)
struct UfAppEntry, layout=c
	sym:         u32
	ret_is_bool: u32
	args_off:    u32
	args_len:    u32
	val:         u64
end
assert UfAppEntry.SIZE == 24

// Read-only candidate QF_UF model view for independent AST model_check (56 bytes)
struct UfModelView, layout=c
	term_to_lit:  u64
	sat_vals:     u64
	term_to_val:  u64
	apps:         u64
	app_args:     u64
	map_len:      u32
	num_sat_vars: u32
	apps_len:     u32
	app_args_len: u32
end
assert UfModelView.SIZE == 56

BUS_SAT      = 0 // advise:ignore enum-opportunity
BUS_CONFLICT = 1
BUS_ERR      = 2

// CDCL(T) & Nelson-Oppen theory combination bus (240 bytes)
struct TheoryBus, layout=c
	alloc:             u64
	ast:               u64
	euf:               u64
	atoms:             u64
	atom_next:         u64
	atom_ht:           u64
	atoms_len:         u32
	atoms_cap:         u32
	atom_ht_cap:       u32
	atom_scopes_len:   u32
	atom_scopes:       u64
	atom_scopes_cap:   u32
	lemma_len:         u32
	lemma:             u64
	lemma_cap:         u32
	model_valid:       u32
	theory_lemmas:     u64
	theory_checks:     u64
	model_term_val:    u64
	model_term_cap:    u32
	model_apps_len:    u32
	model_apps:        u64
	model_apps_cap:    u32
	model_args_len:    u32
	model_args:        u64
	model_args_cap:    u32
	model_sort_card_c: u32
	model_sort_card:   u64
	lowered_flag:      u64
	lowered_cap:       u32
	lowered_trail_len: u32
	lowered_trail:     u64
	lowered_trail_cap: u32
	oom:               u32
	lowered_scopes:    u64
end
assert TheoryBus.SIZE == 208

// ============================================================================
// M4: Arbitrary-Width BitVectors (QF_BV) Opcodes, Bit-Blaster & Model View
// ============================================================================

BV_OP_MIN     = 100
BV_OP_NOT     = 100 // advise:ignore enum-opportunity
BV_OP_NEG     = 101
BV_OP_AND     = 102
BV_OP_OR      = 103
BV_OP_XOR     = 104
BV_OP_NAND    = 105
BV_OP_NOR     = 106
BV_OP_XNOR    = 107
BV_OP_ADD     = 108
BV_OP_SUB     = 109
BV_OP_MUL     = 110
BV_OP_UDIV    = 111
BV_OP_UREM    = 112
BV_OP_SDIV    = 113
BV_OP_SREM    = 114
BV_OP_SMOD    = 115
BV_OP_SHL     = 116
BV_OP_LSHR    = 117
BV_OP_ASHR    = 118
BV_OP_CONCAT  = 119
BV_OP_COMP    = 120
BV_OP_ULT     = 121
BV_OP_ULE     = 122
BV_OP_UGT     = 123
BV_OP_UGE     = 124
BV_OP_SLT     = 125
BV_OP_SLE     = 126
BV_OP_SGT     = 127
BV_OP_SGE     = 128
BV_OP_EXTRACT = 129
BV_OP_ZEXT    = 130
BV_OP_SEXT    = 131
BV_OP_REPEAT  = 132
BV_OP_ROTL    = 133
BV_OP_ROTR    = 134
BV_OP_MAX     = 134

// Bit-blaster incremental scope watermark (8 bytes)
struct BvScope, layout=c
	trail_len: u32
	pool_len:  u32
end
assert BvScope.SIZE == 8

// Arbitrary-width BitVector bit-blaster state (96 bytes, zero global state)
struct BvState, layout=c
	alloc:         u64
	ast:           u64
	sat:           u64
	drat_log:      u64
	term_bits_off: u64
	term_bits_cap: u32
	oom:           u32
	bits_pool:     u64
	bits_pool_len: u32
	bits_pool_cap: u32
	trail:         u64
	trail_len:     u32
	trail_cap:     u32
	scopes:        u64
	scopes_len:    u32
	scopes_cap:    u32
end
assert BvState.SIZE == 96

// Read-only candidate QF_BV model view for independent AST model_check (48 bytes)
struct BvModelView, layout=c
	term_to_lit:   u64
	term_bits_off: u64
	bits_pool:     u64
	sat_vals:      u64
	lit_map_len:   u32
	bv_map_len:    u32
	bits_pool_len: u32
	num_sat_vars:  u32
end
assert BvModelView.SIZE == 48

// ============================================================================
// M5: Extensional Arrays (QF_ABV) Opcodes, CEGAR Solver State & Model View
// ============================================================================

ARR_OP_MIN    = 200
ARR_OP_SELECT = 200 // advise:ignore enum-opportunity
ARR_OP_STORE  = 201
ARR_OP_CONST  = 202
ARR_OP_MAX    = 202

ARR_SAT     = 0 // advise:ignore enum-opportunity
ARR_REFINED = 1
ARR_ERR     = 2

ARR_NODE_BASE  = 0 // advise:ignore enum-opportunity
ARR_NODE_STORE = 1
ARR_NODE_ITE   = 2
ARR_NODE_CONST = 3

// Registered array equality atom: (= lhs rhs) <-> sat_lit (32 bytes)
struct ArrEqAtom, layout=c
	term_id: u32
	lhs:     u32
	rhs:     u32
	sat_lit: u32
	witness: u32
	sel_lhs: u32
	sel_rhs: u32
	_pad:    u32
end
assert ArrEqAtom.SIZE == 32

// Registered array select atom: select(arr, idx) (24 bytes)
struct ArrSelectAtom, layout=c
	term_id:  u32
	arr_tid:  u32
	idx_tid:  u32
	val_is_b: u32
	idx_is_b: u32
	_pad:     u32
end
assert ArrSelectAtom.SIZE == 24

// Registered array-sorted term node for active graph G_M (24 bytes)
struct ArrNodeRec, layout=c
	term_id:  u32
	kind:     u32
	child0:   u32
	child1:   u32
	child2:   u32
	arr_sort: u32
end
assert ArrNodeRec.SIZE == 24

// Memoized (t1, t2) -> sat_lit equality cache entry (16 bytes)
struct ArrEqCacheEnt, layout=c
	t1:   u32
	t2:   u32
	lit:  u32
	_pad: u32
end
assert ArrEqCacheEnt.SIZE == 16

// Incremental push/pop scope watermark for ArrState (24 bytes)
struct ArrScope, layout=c
	nodes_len:         u32
	selects_len:       u32
	eqs_len:           u32
	eq_cache_len:      u32
	witness_trail_len: u32
	_pad:              u32
end
assert ArrScope.SIZE == 24

// Explicit finite model for one base EXPR_CONST array term (32 bytes)
struct ArrModelEntry, layout=c
	term_id:  u32
	arr_sort: u32
	idx_w:    u32
	val_w:    u32
	def_off:  u32
	exc_off:  u32
	exc_len:  u32
	_pad:     u32
end
assert ArrModelEntry.SIZE == 32

// Single concrete (index -> value) override in an ArrModelEntry (16 bytes)
struct ArrModelExc, layout=c
	idx_off: u32
	val_off: u32
	idx_w:   u32
	val_w:   u32
end
assert ArrModelExc.SIZE == 16

// Read-only candidate QF_ABV array model view for independent AST model_check (40 bytes)
struct ArrModelView, layout=c
	entries:     u64
	excs:        u64
	limbs:       u64
	entries_len: u32
	excs_len:    u32
	limbs_len:   u32
	valid:       u32
end
assert ArrModelView.SIZE == 40

// Freestanding QF_ABV extensional array CEGAR solver state (272 bytes)
struct ArrState, layout=c
	alloc:             u64
	ast:               u64
	sat:               u64
	bv:                u64
	drat_log:          u64
	term_to_lit:       u64
	term_to_lit_c:     u32
	oom:               u32
	nodes:             u64
	nodes_len:         u32
	nodes_cap:         u32
	term_to_node:      u64
	term_to_node_c:    u32
	selects_len:       u32
	selects:           u64
	selects_cap:       u32
	sel_seen_c:        u32
	sel_seen:          u64
	eqs:               u64
	eqs_len:           u32
	eqs_cap:           u32
	eq_seen:           u64
	eq_seen_c:         u32
	eq_cache_len:      u32
	eq_cache:          u64
	eq_cache_cap:      u32
	eq_ht_cap:         u32
	eq_ht:             u64
	witness_trail:     u64
	witness_trail_len: u32
	witness_trail_cap: u32
	scopes:            u64
	scopes_len:        u32
	scopes_cap:        u32
	witness_seq:       u32
	model_valid:       u32
	lemmas_added:      u64
	checks_run:        u64
	model_entries:     u64
	model_ent_len:     u32
	model_ent_cap:     u32
	model_excs:        u64
	model_exc_len:     u32
	model_exc_cap:     u32
	model_limbs:       u64
	model_lmb_len:     u32
	model_lmb_cap:     u32
end
assert ArrState.SIZE == 272

// ============================================================================
// M6: Arbitrary-Precision BigInt/BigRat & Linear Arithmetic (QF_LRA/QF_LIA/QF_LIRA)
// ============================================================================

ARITH_OP_MIN       = 300
ARITH_OP_ADD       = 300 // advise:ignore enum-opportunity
ARITH_OP_SUB       = 301
ARITH_OP_NEG       = 302
ARITH_OP_MUL       = 303
ARITH_OP_RDIV      = 304
ARITH_OP_IDIV      = 305
ARITH_OP_MOD       = 306
ARITH_OP_ABS       = 307
ARITH_OP_TO_REAL   = 308
ARITH_OP_TO_INT    = 309
ARITH_OP_IS_INT    = 310
ARITH_OP_DIVISIBLE = 311
ARITH_OP_LT        = 312
ARITH_OP_LE        = 313
ARITH_OP_GT        = 314
ARITH_OP_GE        = 315
ARITH_OP_MAX       = 315

ARITH_SAT     = 0 // advise:ignore enum-opportunity
ARITH_REFINED = 1
ARITH_UNSAT   = 2
ARITH_UNKNOWN = 3
ARITH_ERR     = 4

// Arbitrary-precision signed integer with zero-alloc 64-bit inline fast path (32 bytes)
// Invariant:
//   - If sign == 0: val == 0, len == 0 (limbs may remain cached if cap > 0, or 0).
//   - If sign in {-1, +1} and len == 0: magnitude is inline `val` (val > 0).
//   - If sign in {-1, +1} and len > 0: magnitude is base-2^32 little-endian limbs[0..len-1], limbs[len-1] != 0.
struct BigInt, layout=c
	limbs: u64
	val:   u64
	len:   u32
	cap:   u32
	sign:  i32
	_pad:  u32
end
assert BigInt.SIZE == 32

// Exact reduced rational num / den (64 bytes = two contiguous BigInt layouts)
// Invariant: den > 0, gcd(|num|, den) == 1, and if num == 0 then den == 1.
struct BigRat, layout=c
	n_limbs: u64
	n_val:   u64
	n_len:   u32
	n_cap:   u32
	n_sign:  i32
	_npad:   u32
	d_limbs: u64
	d_val:   u64
	d_len:   u32
	d_cap:   u32
	d_sign:  i32
	_dpad:   u32
end
assert BigRat.SIZE == 64

// Infinitesimal Delta-Rational v + delta * d for exact strict Simplex bounds (128 bytes)
struct DeltaRat, layout=c
	v_raw: u8[64]
	d_raw: u8[64]
end
assert DeltaRat.SIZE == 128

// Concrete exact rational assignment for one Int/Real EXPR_CONST term (72 bytes)
struct ArithModelEntry, layout=c
	term_id: u32
	is_int:  u32
	val_raw: u8[64]
end
assert ArithModelEntry.SIZE == 72

// Read-only candidate QF_LRA/QF_LIA/QF_LIRA model view for independent AST model_check (40 bytes)
struct ArithModelView, layout=c
	term_to_lit:  u64
	sat_vals:     u64
	entries:      u64
	entries_len:  u32
	lit_map_len:  u32
	num_sat_vars: u32
	valid:        u32
end
assert ArithModelView.SIZE == 40

// Opaque freestanding Linear Arithmetic solver state header (264 bytes)
struct ArithState, layout=c
	alloc:           u64
	ast:             u64
	sat:             u64
	drat_log:        u64
	term_to_lit:     u64
	term_to_lit_c:   u32
	oom:             u32
	vars:            u64
	vars_len:        u32
	vars_cap:        u32
	term_to_var:     u64
	term_to_var_c:   u32
	rows_len:        u32
	rows:            u64
	rows_cap:        u32
	atoms_len:       u32
	atoms:           u64
	atoms_cap:       u32
	eq_atoms_len:    u32
	eq_atoms:        u64
	eq_atoms_cap:    u32
	trail_len:       u32
	trail:           u64
	trail_cap:       u32
	scopes_len:      u32
	scopes:          u64
	scopes_cap:      u32
	split_count:     u32
	splits:          u64
	splits_len:      u32
	splits_cap:      u32
	model_entries:   u64
	model_ent_len:   u32
	model_ent_cap:   u32
	term_lowered:    u64
	term_lowered_c:  u32
	non_linear_seen: u32
	lowered_trail:   u64
	lowered_tr_len:  u32
	lowered_tr_cap:  u32
	split_budget:    u32
	model_valid:     u32
	lemmas_added:    u64
	checks_run:      u64
	pivots_run:      u64
	gomory_cuts:     u64
	muls:            u64
	muls_len:        u32
	muls_cap:        u32
	nla_rounds:      u32
	nla_alg_valid:   u32
	nla_alg_entries: u64
	nla_alg_len:     u32
	nla_alg_cap:     u32
	pos_map:         u64
	pos_map_cap:     u32
	_pad_pm:         u32
end
assert ArithState.SIZE == 320

// ============================================================================
// M7: Nonlinear Arithmetic (QF_NRA / QF_NIA / QF_NIRA) — Poly, RealAlg & NLA
// ============================================================================

// Exact univariate polynomial over BigRat: sum_{i=0..len-1} coeffs[i] * x^i (16 bytes)
// Invariant: if len > 0 then coeffs[len - 1] != 0; len == 0 is the zero polynomial.
struct UPoly, layout=c
	coeffs: u64
	len:    u32
	cap:    u32
end
assert UPoly.SIZE == 16

// Exact Real Algebraic Number (152 bytes):
//   - is_rat == 1: exact rational value stored in `lo`
//   - is_rat == 0: unique real root of square-free `poly` in open interval (lo, hi), poly(lo)*poly(hi) < 0
struct RealAlg, layout=c
	is_rat: u32
	_pad:   u32
	poly:   u8[16]
	lo:     u8[64]
	hi:     u8[64]
end
assert RealAlg.SIZE == 152

// Concrete RealAlg assignment for one Real EXPR_CONST term (160 bytes)
struct RealAlgEntry, layout=c
	term_id: u32
	_pad:    u32
	val:     u8[152]
end
assert RealAlgEntry.SIZE == 160

// Nonlinear multiplication monomial record: m_var == x_var * y_var (24 bytes)
struct MulMonomial, layout=c
	m_var:  u32
	x_var:  u32
	y_var:  u32
	is_int: u32
	m_tid:  u32
	_pad:   u32
end
assert MulMonomial.SIZE == 24

// ============================================================================
// M8A: IEEE-754 Floating-Point (QF_FP / QF_FPBV / QF_ABVFP)
// ============================================================================

RM_RNE = 0 // advise:ignore enum-opportunity
RM_RNA = 1
RM_RTP = 2
RM_RTN = 3
RM_RTZ = 4

FP_OP_MIN          = 400
FP_OP_RM_LIT       = 400 // advise:ignore enum-opportunity
FP_OP_POS_INF      = 401
FP_OP_NEG_INF      = 402
FP_OP_POS_ZERO     = 403
FP_OP_NEG_ZERO     = 404
FP_OP_NAN          = 405
FP_OP_FP           = 406
FP_OP_ABS          = 407
FP_OP_NEG          = 408
FP_OP_ADD          = 409
FP_OP_SUB          = 410
FP_OP_MUL          = 411
FP_OP_DIV          = 412
FP_OP_FMA          = 413
FP_OP_SQRT         = 414
FP_OP_RTI          = 415
FP_OP_REM          = 416
FP_OP_MIN_OP       = 417
FP_OP_MAX_OP       = 418
FP_OP_LEQ          = 419
FP_OP_LT           = 420
FP_OP_GEQ          = 421
FP_OP_GT           = 422
FP_OP_EQ           = 423
FP_OP_IS_NORMAL    = 424
FP_OP_IS_SUBNORMAL = 425
FP_OP_IS_ZERO      = 426
FP_OP_IS_INF       = 427
FP_OP_IS_NAN       = 428
FP_OP_IS_NEG       = 429
FP_OP_IS_POS       = 430
FP_OP_TO_FP_BV     = 431
FP_OP_TO_FP_FP     = 432
FP_OP_TO_FP_SBV    = 433
FP_OP_TO_FP_UBV    = 434
FP_OP_TO_UBV       = 435
FP_OP_TO_SBV       = 436
FP_OP_TO_IEEE_BV   = 437
FP_OP_MAX          = 437

// Per-FP-sort unspecified SMT-LIB choice literals (32 bytes):
//   - min_pn_lit: choice of +0 (1) vs -0 (0) for fp.min(+0, -0)
//   - min_np_lit: choice of +0 (1) vs -0 (0) for fp.min(-0, +0)
//   - max_pn_lit: choice of +0 (1) vs -0 (0) for fp.max(+0, -0)
//   - max_np_lit: choice of +0 (1) vs -0 (0) for fp.max(-0, +0)
//   - nan_bv_off: offset in BvState.bits_pool for fp.to_ieee_bv(NaN) unconstrained bits (or ID_NONE)
struct FpSortChoice, layout=c
	sort_id:    u32
	eb:         u32
	sb:         u32
	min_pn_lit: u32
	min_np_lit: u32
	max_pn_lit: u32
	max_np_lit: u32
	nan_bv_off: u32
end
assert FpSortChoice.SIZE == 32

// Per-term unspecified fallback bits for out-of-range fp.to_ubv / fp.to_sbv (32 bytes)
struct FpConvFallback, layout=c
	term_id:  u32
	bits_off: u32
	width:    u32
	op:       u32
	src_sort: u32
	rm_tid:   u32
	src_tid:  u32
	_pad:     u32
end
assert FpConvFallback.SIZE == 32

// Incremental push/pop scope watermark for FpState (12 bytes)
struct FpScope, layout=c
	choices_len:   u32
	fallbacks_len: u32
	unsupported:   u32
end
assert FpScope.SIZE == 12

// Freestanding IEEE-754 FP bit-blaster auxiliary state (88 bytes)
struct FpState, layout=c
	alloc:         u64
	ast:           u64
	sat:           u64
	bv:            u64
	choices:       u64
	choices_len:   u32
	choices_cap:   u32
	fallbacks:     u64
	fallbacks_len: u32
	fallbacks_cap: u32
	scopes:        u64
	scopes_len:    u32
	scopes_cap:    u32
	oom:           u32
	unsupported:   u32
end
assert FpState.SIZE == 88

// Read-only FP model view for independent BigInt/BigRat FP model_check (40 bytes)
struct FpModelView, layout=c
	bmv:            u64
	choices:        u64
	fallbacks:      u64
	choices_len:    u32
	fallbacks_len:  u32
	allow_defaults: u32
	_pad1:          u32
end
assert FpModelView.SIZE == 40

// ============================================================================
// M8B: Algebraic Datatypes (QF_DT / QF_UFDT)
// ============================================================================

DT_OP_MIN    = 500
DT_OP_CTOR   = 500 // advise:ignore enum-opportunity
DT_OP_SEL    = 501
DT_OP_TESTER = 502
DT_OP_MAX    = 502

DT_SAT      = 0 // advise:ignore enum-opportunity
DT_CONFLICT = 1
DT_SPLIT    = 2
DT_ERR      = 3

// Datatype sort descriptor in AstContext (24 bytes)
struct DtSortDesc, layout=c
	sort_id:   u32
	sym:       u32
	ctors_off: u32
	ctors_len: u32
	is_finite: u32
	base_ctor: u32
end
assert DtSortDesc.SIZE == 24

// Datatype constructor descriptor in AstContext (24 bytes)
struct DtCtorDesc, layout=c
	sym:        u32
	dt_id:      u32
	sels_off:   u32
	sels_len:   u32
	tester_sym: u32
	rank:       u32
end
assert DtCtorDesc.SIZE == 24

// Datatype selector descriptor in AstContext (16 bytes)
struct DtSelDesc, layout=c
	sym:        u32
	ctor_id:    u32
	field_idx:  u32
	field_sort: u32
end
assert DtSelDesc.SIZE == 16

// Ground constructor value node in DtModelView (16 bytes)
struct DtValNode, layout=c
	ctor_id:  u32
	args_off: u32
	args_len: u32
	sort_id:  u32
end
assert DtValNode.SIZE == 16

// Incremental scope watermark for DtState (16 bytes)
struct DtScope, layout=c
	terms_len:   u32
	splits_len:  u32
	testers_len: u32
	ctors_len:   u32
end
assert DtScope.SIZE == 16

// Registered tester atom record in DtState (16 bytes)
struct DtTesterRec, layout=c
	term_id:   u32
	arg_tid:   u32
	ctor_id:   u32
	sat_lit:   u32
end
assert DtTesterRec.SIZE == 16

// Registered selector application record in DtState (16 bytes)
struct DtSelRec, layout=c
	term_id: u32
	arg_tid: u32
	sel_id:  u32
	_pad:    u32
end
assert DtSelRec.SIZE == 16

// Freestanding Algebraic Datatypes (QF_DT / QF_UFDT) solver state (256 bytes)
struct DtState, layout=c
	alloc:           u64
	ast:             u64
	sat:             u64
	bus:             u64
	dt_terms:        u64
	dt_terms_len:    u32
	dt_terms_cap:    u32
	ctor_terms:      u64
	ctor_terms_len:  u32
	ctor_terms_cap:  u32
	sel_recs:        u64
	sel_recs_len:    u32
	sel_recs_cap:    u32
	tester_recs:     u64
	tester_recs_len: u32
	tester_recs_cap: u32
	split_flags:     u64
	split_flags_cap: u32
	split_trail_len: u32
	split_trail:     u64
	split_trail_cap: u32
	scopes_len:      u32
	scopes:          u64
	scopes_cap:      u32
	sels_scopes_len: u32
	sels_scopes:     u64
	lemma:           u64
	lemma_len:       u32
	lemma_cap:       u32
	model_valid:     u32
	oom:             u32
	val_nodes:       u64
	val_nodes_len:   u32
	val_nodes_cap:   u32
	val_args:        u64
	val_args_len:    u32
	val_args_cap:    u32
	term_val:        u64
	term_val_cap:    u32
	extra_apps_len:  u32
	extra_apps:      u64
	extra_apps_cap:  u32
	extra_args_len:  u32
	extra_args:      u64
	extra_args_cap:  u32
	_pad_end:        u32
end
assert DtState.SIZE == 256

// Read-only QF_UFDT model view for independent AST model_check (80 bytes)
struct DtModelView, layout=c
	term_to_lit:  u64
	sat_vals:     u64
	term_val:     u64
	val_nodes:    u64
	val_args:     u64
	apps:         u64
	app_args:     u64
	lit_map_len:  u32
	term_val_len: u32
	num_sat_vars: u32
	val_nodes_len: u32
	val_args_len: u32
	apps_len:     u32
	app_args_len: u32
	_pad:         u32
end
assert DtModelView.SIZE == 88

// ============================================================================
// M8C: Strings & Regular Expressions (QF_S / QF_SLIA)
// ============================================================================

STR_MAX_CHAR = 196607 // 0x2ffff — SMT-LIB 2.6 Unicode scalar upper bound

STR_OP_MIN        = 600
STR_OP_CONCAT     = 600 // advise:ignore enum-opportunity
STR_OP_LEN        = 601
STR_OP_AT         = 602
STR_OP_SUBSTR     = 603
STR_OP_PREFIXOF   = 604
STR_OP_SUFFIXOF   = 605
STR_OP_CONTAINS   = 606
STR_OP_INDEXOF    = 607
STR_OP_REPLACE    = 608
STR_OP_LT         = 609
STR_OP_LE         = 610
STR_OP_TO_INT     = 611
STR_OP_FROM_INT   = 612
STR_OP_TO_CODE    = 613
STR_OP_FROM_CODE  = 614
STR_OP_IS_DIGIT   = 615
STR_OP_IN_RE      = 616
STR_OP_TO_RE      = 617
STR_OP_RE_NONE    = 618
STR_OP_RE_ALL     = 619
STR_OP_RE_ALLCHAR = 620
STR_OP_RE_CONCAT  = 621
STR_OP_RE_UNION   = 622
STR_OP_RE_INTER   = 623
STR_OP_RE_COMP    = 624
STR_OP_RE_DIFF    = 625
STR_OP_RE_STAR    = 626
STR_OP_RE_PLUS    = 627
STR_OP_RE_OPT     = 628
STR_OP_RE_RANGE   = 629
STR_OP_RE_POWER   = 630
STR_OP_RE_LOOP    = 631
STR_OP_REPLACE_ALL = 632
STR_OP_MAX        = 632

// Concrete String model entry (16 bytes): codepoints in StrState.model_chars[off..off+len-1]
struct StrModelEntry, layout=c
	term_id:   u32
	chars_off: u32
	chars_len: u32
	_pad:      u32
end
assert StrModelEntry.SIZE == 16

// Concrete Bool model entry for QF_SLIA (8 bytes)
struct StrBoolEntry, layout=c
	term_id: u32
	val:     u32
end
assert StrBoolEntry.SIZE == 8

// Concrete Int model entry for QF_SLIA (40 bytes: term_id + BigInt)
struct StrIntEntry, layout=c
	term_id: u32
	_pad:    u32
	val:     u8[32]
end
assert StrIntEntry.SIZE == 40

// Read-only QF_S / QF_SLIA model view for independent AST str_eval (64 bytes)
struct StrModelView, layout=c
	str_entries:     u64 // *const StrModelEntry
	chars:           u64 // *const u32
	int_entries:     u64 // *const StrIntEntry
	bool_entries:    u64 // *const StrBoolEntry
	str_entries_len: u32
	chars_len:       u32
	int_entries_len: u32
	bool_entries_len: u32
	valid:           u32
	_pad:            u32
end
assert StrModelView.SIZE == 56

// Freestanding Strings & Regular Expressions (QF_S / QF_SLIA) state (104 bytes)
struct StrState, layout=c
	alloc:            u64
	ast:              u64
	str_entries:      u64
	str_entries_len:  u32
	str_entries_cap:  u32
	chars:            u64
	chars_len:        u32
	chars_cap:        u32
	int_entries:      u64
	int_entries_len:  u32
	int_entries_cap:  u32
	bool_entries:     u64
	bool_entries_len: u32
	bool_entries_cap: u32
	model_valid:      u32
	oom:              u32
end
assert StrState.SIZE == 88

// ============================================================================
// M9A: Optimization Modulo Theories (OMT) & Weighted MaxSMT
// ============================================================================

OPT_MAX = 0 // advise:ignore enum-opportunity
OPT_MIN = 1

OPT_RES_NONE      = 0 // advise:ignore enum-opportunity
OPT_RES_FINITE    = 1
OPT_RES_POS_INF   = 2
OPT_RES_NEG_INF   = 3
OPT_RES_EPS_MINUS = 4 // v - epsilon (strict supremum on Real)
OPT_RES_EPS_PLUS  = 5 // v + epsilon (strict infimum on Real)

// Tableau Primal Simplex optimization status
TAB_OPT_FINITE    = 0 // advise:ignore enum-opportunity
TAB_OPT_UNBOUNDED = 1
TAB_OPT_ERR       = 2

// Registered maximize / minimize / soft-group objective (112 bytes)
struct OptObjective, layout=c
	term_id:       u32
	kind:          u32 // OPT_MAX or OPT_MIN
	sort_kind:     u32 // SORT_INT, SORT_REAL, or SORT_BITVEC
	bv_width:      u32
	res_kind:      u32 // OPT_RES_*
	is_soft_group: u32
	group_sym:     u32
	_pad0:         u32
	val_rat:       u8[64] // abi.BigRat exact optimum
	val_bv_limbs:  u64    // *u64 for wide BV optimum (freed on clear/destroy)
	val_bv_nlimbs: u32
	_pad1:         u32
end
assert OptObjective.SIZE == 112

// Registered weighted soft assertion (80 bytes)
struct SoftAssert, layout=c
	term_id:   u32
	group_sym: u32
	weight:    u8[64] // abi.BigRat positive weight
	_pad0:     u32
	_pad1:     u32
end
assert SoftAssert.SIZE == 80

// ============================================================================
// M9B: First-Order Quantifiers (forall / exists, :pattern E-matching & MBQI)
// ============================================================================

// Quantifier multi-pattern trigger descriptor (8 bytes)
struct QuantPat, layout=c
	terms_off: u32
	terms_len: u32
end
assert QuantPat.SIZE == 8

// Quantifier binder descriptor in AstContext (32 bytes)
struct QuantDesc, layout=c
	vars_off:  u32 // offset into AstContext.quant_var_sorts
	vars_len:  u32 // number of bound variables (>= 1)
	pats_off:  u32 // offset into AstContext.quant_pats
	pats_len:  u32 // number of :pattern multi-patterns
	body_tid:  u32
	is_forall: u32 // 1 = forall, 0 = exists
	_pad0:     u32
	_pad1:     u32
end
assert QuantDesc.SIZE == 32

// ============================================================================
// M9C: Alethe Proofs, Minimal Unsat Cores & CHC (HORN / PDR-IC3)
// ============================================================================

// Synthesized inductive invariant model entry for a HORN predicate (16 bytes)
struct ChcModelEntry, layout=c
	sym:      u32
	arity:    u32
	body_tid: u32 // Bool AST term over EXPR_PARAM(0..arity-1)
	_pad:     u32
end
assert ChcModelEntry.SIZE == 16

// ============================================================================
// C2: Unified QF_AX / QF_UFLIA / QF_AUFLIA / QF_AUFLIRA Model View
// ============================================================================

AVAL_BOOL     = 0 // advise:ignore enum-opportunity
AVAL_RAT      = 1
AVAL_UNINTERP = 2
AVAL_ARR      = 3
AVAL_DT       = 4

struct AufliaVal, layout=c
	kind:    u32 // AVAL_*
	sort_id: u32
	data:    u64 // 0/1 (Bool), idx into rats[] (Rat), elem ID (Uninterp), idx into arrs[] (Arr), idx into dts[] (Dt)
end
assert AufliaVal.SIZE == 16

struct AufliaDtEntry, layout=c
	ctor_id:  u32 // index into AstContext.dt_ctors
	args_off: u32 // offset into AufliaModelView.dt_args[] (indices into vals[])
	args_len: u32 // arity (number of constructor arguments)
	sort_id:  u32 // concrete DT sort_id
end
assert AufliaDtEntry.SIZE == 16

struct AufliaArrPair, layout=c
	key_val:  u32 // idx into vals[]
	elem_val: u32 // idx into vals[]
end
assert AufliaArrPair.SIZE == 8

struct AufliaArrEntry, layout=c
	default_val: u32 // idx into vals[]
	pairs_off:   u32
	pairs_len:   u32
	key_sort:    u32
	val_sort:    u32
	_pad:        u32
end
assert AufliaArrEntry.SIZE == 24

struct AufliaUfEntry, layout=c
	sym:      u32
	args_off: u32
	args_len: u32
	ret_val:  u32 // idx into vals[]
end
assert AufliaUfEntry.SIZE == 16

struct AufliaConstEntry, layout=c
	tid:     u32
	val_idx: u32
end
assert AufliaConstEntry.SIZE == 8

struct AufliaModelView, layout=c
	vals:          u64 // *const AufliaVal
	vals_len:      u32
	rats_len:      u32
	rats:          u64 // *const BigRat
	arrs:          u64 // *const AufliaArrEntry
	arrs_len:      u32
	arr_pairs_len: u32
	arr_pairs:     u64 // *const AufliaArrPair
	uf_entries:    u64 // *const AufliaUfEntry
	uf_len:        u32
	uf_args_len:   u32
	uf_args:       u64 // *const u32 (indices into vals[])
	consts:        u64 // *const AufliaConstEntry
	consts_len:    u32
	dts_len:       u32
	dts:           u64 // *const AufliaDtEntry
	dt_args:       u64 // *const u32 (indices into vals[])
	dt_args_len:   u32
	_pad:          u32
end
assert AufliaModelView.SIZE == 112
