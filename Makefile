# Unown — Pure-Sapphire / Hydro Total SMT Solver
# Built 100% on the Sapphire toolchain (zero libc).

SAPPHIRE  ?= $(HOME)/projects/sapphire/sapphire
HYDRO     ?= $(HOME)/projects/sapphire/hydro
BUILD_DIR ?= build

UNAME_S := $(shell uname -s)
UNAME_M := $(shell uname -m)
ifeq ($(UNAME_S),Darwin)
  ifeq ($(UNAME_M),arm64)
    HOST_ABI := darwin_a64
  else
    HOST_ABI := darwin_x64
  endif
else ifeq ($(UNAME_M),aarch64)
  HOST_ABI := aapcs64
else ifeq ($(UNAME_M),arm64)
  HOST_ABI := aapcs64
else
  HOST_ABI := sysv_x64
endif

CHECK_ABIS ?= sysv_x64,aapcs64

L0_ASM := \
	unown/abi/types.asm

L2_ASM := \
	unown/host/os_bridge.asm

HYDRO_SRCS := \
	unown/core/arena.hydro \
	unown/core/hash.hydro \
	unown/core/bignum.hydro \
	unown/core/ast.hydro \
	unown/smt2/lexer.hydro \
	unown/proof/drat.hydro \
	unown/proof/alethe.hydro \
	unown/proof/fp_eval.hydro \
	unown/proof/dt_eval.hydro \
	unown/proof/str_eval.hydro \
	unown/proof/auflia_eval.hydro \
	unown/proof/model_check.hydro \
	unown/sat/cdcl.hydro \
	unown/sat/inproc.hydro \
	unown/sat/dimacs.hydro \
	unown/host/portfolio.hydro \
	unown/theory/euf.hydro \
	unown/theory/bus.hydro \
	unown/theory/dt.hydro \
	unown/theory/bv_blast.hydro \
	unown/theory/fp_blast.hydro \
	unown/theory/array.hydro \
	unown/theory/simplex.hydro \
	unown/theory/nla/poly.hydro \
	unown/theory/str.hydro \
	unown/theory/auflia.hydro \
	unown/theory/ufbv.hydro \
	unown/opt/omt.hydro \
	unown/opt/chc.hydro \
	unown/quant/quant.hydro \
	unown/smt2/session.hydro \
	unown/smt2/parser.hydro \
	cli/main.hydro

HYDRO_ASM := $(patsubst %.hydro,$(BUILD_DIR)/asm/%.asm,$(HYDRO_SRCS))

$(HYDRO_ASM): $(L0_ASM)

.PHONY: all build check test install bench bench-steady bench-long vapor vapor-sat vapor-bool vapor-uf vapor-bv vapor-abv vapor-lra vapor-lia vapor-nra vapor-nia vapor-fp clean

all: build

$(BUILD_DIR)/asm/unown/core/bignum.asm: unown/core/bignum.hydro $(BUILD_DIR)/asm/unown/core/hash.asm $(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/core/ast.asm: unown/core/ast.hydro $(BUILD_DIR)/asm/unown/core/hash.asm $(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/sat/dimacs.asm: unown/sat/dimacs.hydro $(BUILD_DIR)/asm/unown/proof/drat.asm $(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/euf.asm: unown/theory/euf.hydro $(BUILD_DIR)/asm/unown/core/hash.asm $(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/bus.asm: unown/theory/bus.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/theory/euf.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/dt.asm: unown/theory/dt.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/theory/euf.asm \
		$(BUILD_DIR)/asm/unown/theory/bus.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/proof/dt_eval.asm: unown/proof/dt_eval.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/proof/str_eval.asm: unown/proof/str_eval.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/bignum.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/str.asm: unown/theory/str.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/bignum.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/theory/simplex.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/bv_blast.asm: unown/theory/bv_blast.hydro \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/proof/drat.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/fp_blast.asm: unown/theory/fp_blast.hydro \
		$(BUILD_DIR)/asm/unown/theory/bv_blast.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/array.asm: unown/theory/array.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/proof/drat.asm \
		$(BUILD_DIR)/asm/unown/theory/bv_blast.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/proof/fp_eval.asm: unown/proof/fp_eval.hydro $(BUILD_DIR)/asm/unown/core/bignum.asm $(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/proof/model_check.asm: unown/proof/model_check.hydro $(BUILD_DIR)/asm/unown/core/bignum.asm $(BUILD_DIR)/asm/unown/proof/fp_eval.asm $(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/simplex.asm: unown/theory/simplex.hydro \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/core/bignum.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/proof/drat.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/nla/poly.asm: unown/theory/nla/poly.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/core/bignum.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/opt/omt.asm: unown/opt/omt.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/bignum.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/proof/alethe.asm: unown/proof/alethe.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/opt/chc.asm: unown/opt/chc.hydro \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/quant/quant.asm: unown/quant/quant.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/theory/bus.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/proof/auflia_eval.asm: unown/proof/auflia_eval.hydro \
		$(BUILD_DIR)/asm/unown/core/bignum.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/auflia.asm: unown/theory/auflia.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/bignum.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/theory/euf.asm \
		$(BUILD_DIR)/asm/unown/theory/bus.asm \
		$(BUILD_DIR)/asm/unown/theory/simplex.asm \
		$(BUILD_DIR)/asm/unown/proof/model_check.asm \
		$(BUILD_DIR)/asm/unown/proof/auflia_eval.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/theory/ufbv.asm: unown/theory/ufbv.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/theory/bv_blast.asm \
		$(BUILD_DIR)/asm/unown/theory/array.asm \
		$(BUILD_DIR)/asm/unown/proof/model_check.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/smt2/session.asm: unown/smt2/session.hydro \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/bignum.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/proof/drat.asm \
		$(BUILD_DIR)/asm/unown/proof/alethe.asm \
		$(BUILD_DIR)/asm/unown/proof/dt_eval.asm \
		$(BUILD_DIR)/asm/unown/proof/str_eval.asm \
		$(BUILD_DIR)/asm/unown/proof/auflia_eval.asm \
		$(BUILD_DIR)/asm/unown/proof/model_check.asm \
		$(BUILD_DIR)/asm/unown/theory/bus.asm \
		$(BUILD_DIR)/asm/unown/theory/dt.asm \
		$(BUILD_DIR)/asm/unown/theory/bv_blast.asm \
		$(BUILD_DIR)/asm/unown/theory/fp_blast.asm \
		$(BUILD_DIR)/asm/unown/theory/array.asm \
		$(BUILD_DIR)/asm/unown/theory/simplex.asm \
		$(BUILD_DIR)/asm/unown/theory/nla/poly.asm \
		$(BUILD_DIR)/asm/unown/theory/str.asm \
		$(BUILD_DIR)/asm/unown/theory/auflia.asm \
		$(BUILD_DIR)/asm/unown/theory/ufbv.asm \
		$(BUILD_DIR)/asm/unown/opt/omt.asm \
		$(BUILD_DIR)/asm/unown/opt/chc.asm \
		$(BUILD_DIR)/asm/unown/quant/quant.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/smt2/parser.asm: unown/smt2/parser.hydro \
		$(BUILD_DIR)/asm/unown/smt2/lexer.asm \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/smt2/session.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/sat/inproc.asm: unown/sat/inproc.hydro \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/unown/host/portfolio.asm: unown/host/portfolio.hydro \
		unown/host/os_bridge.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/sat/inproc.asm \
		$(BUILD_DIR)/asm/unown/proof/drat.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/cli/main.asm: cli/main.hydro \
		$(BUILD_DIR)/asm/unown/core/arena.asm \
		$(BUILD_DIR)/asm/unown/core/hash.asm \
		$(BUILD_DIR)/asm/unown/core/ast.asm \
		$(BUILD_DIR)/asm/unown/smt2/lexer.asm \
		$(BUILD_DIR)/asm/unown/proof/drat.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/sat/inproc.asm \
		$(BUILD_DIR)/asm/unown/sat/dimacs.asm \
		$(BUILD_DIR)/asm/unown/host/portfolio.asm \
		$(BUILD_DIR)/asm/unown/smt2/session.asm \
		$(BUILD_DIR)/asm/unown/smt2/parser.asm \
		$(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/%.asm: %.hydro $(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/unown: $(HYDRO_ASM) $(L0_ASM) $(L2_ASM) cli/unown.asm $(SAPPHIRE)
	@mkdir -p $(BUILD_DIR)
	$(SAPPHIRE) build --target $(HOST_ABI) cli/unown.asm -o $@
	chmod +x $@

build: $(BUILD_DIR)/unown

check: $(HYDRO_ASM)
	@for f in $(HYDRO_SRCS); do \
		$(HYDRO) check "$$f" || exit 1; \
	done
	@for f in $(L0_ASM) $(L2_ASM) $(HYDRO_ASM); do \
		$(SAPPHIRE) check --target $(CHECK_ABIS) --check-unemitted --std-pin --pin-safe --contracts --lint --fmt "$$f" || exit 1; \
	done
	@echo "ALL DUAL-ABI CONTRACTS, LINT & FMT CHECKS PASSED"

test: build check
	bash tests/test_m0.sh
	bash tests/test_m1.sh
	bash tests/test_m2.sh
	bash tests/test_m3.sh
	bash tests/test_m4.sh
	bash tests/test_m5.sh
	bash tests/test_m6.sh
	bash tests/test_m7.sh
	bash tests/test_m8a.sh
	bash tests/test_m8b.sh
	bash tests/test_m8c.sh
	bash tests/test_m9a.sh
	bash tests/test_m9b.sh
	bash tests/test_m9c.sh
	bash tests/test_m10.sh
	bash tests/test_c2.sh
	bash tests/test_c5.sh
	bash tests/test_c6.sh
	bash tests/test_c7.sh
	bash tests/test_c8.sh
	bash tests/test_c9.sh
	bash tests/test_c12.sh

vapor: build
	python3 tools/vapor_diff.py --unown $(BUILD_DIR)/unown
	python3 tools/vapor_diff.py --mode sat --unown $(BUILD_DIR)/unown --count 500
	python3 tools/vapor_diff.py --mode bool --unown $(BUILD_DIR)/unown --count 500
	python3 tools/vapor_diff.py --mode uf --unown $(BUILD_DIR)/unown --count 500
	python3 tools/vapor_diff.py --mode bv --unown $(BUILD_DIR)/unown --count 500
	python3 tools/vapor_diff.py --mode abv --unown $(BUILD_DIR)/unown --count 500
	python3 tools/vapor_diff.py --mode lra --unown $(BUILD_DIR)/unown --count 500 --strict
	python3 tools/vapor_diff.py --mode lia --unown $(BUILD_DIR)/unown --count 500
	python3 tools/vapor_diff.py --mode nra --unown $(BUILD_DIR)/unown --count 500
	python3 tools/vapor_diff.py --mode nia --unown $(BUILD_DIR)/unown --count 500
	python3 tools/vapor_diff.py --mode fp --unown $(BUILD_DIR)/unown --count 500 --strict
	python3 tools/vapor_diff.py --mode dt --unown $(BUILD_DIR)/unown --count 500 --strict
	python3 tools/vapor_diff.py --mode str --unown $(BUILD_DIR)/unown --count 500
	python3 tools/vapor_diff.py --mode omt --unown $(BUILD_DIR)/unown --count 500 --strict
	python3 tools/vapor_diff.py --mode quant --unown $(BUILD_DIR)/unown --count 500
	python3 tools/vapor_diff.py --mode chc --unown $(BUILD_DIR)/unown --count 200

vapor-sat: build
	python3 tools/vapor_diff.py --mode sat --unown $(BUILD_DIR)/unown --count 10000

vapor-bool: build
	python3 tools/vapor_diff.py --mode bool --unown $(BUILD_DIR)/unown --count 2000

vapor-uf: build
	python3 tools/vapor_diff.py --mode uf --unown $(BUILD_DIR)/unown --count 5000

vapor-bv: build
	python3 tools/vapor_diff.py --mode bv --unown $(BUILD_DIR)/unown --count 20000

vapor-abv: build
	python3 tools/vapor_diff.py --mode abv --unown $(BUILD_DIR)/unown --count 10000

vapor-lra: build
	python3 tools/vapor_diff.py --mode lra --unown $(BUILD_DIR)/unown --count 5000 --strict

vapor-lia: build
	python3 tools/vapor_diff.py --mode lia --unown $(BUILD_DIR)/unown --count 5000

vapor-nra: build
	python3 tools/vapor_diff.py --mode nra --unown $(BUILD_DIR)/unown --count 2000

vapor-nia: build
	python3 tools/vapor_diff.py --mode nia --unown $(BUILD_DIR)/unown --count 2000

PREFIX ?= /usr/local

install: build
	install -d "$(DESTDIR)$(PREFIX)/bin"
	install -m 755 $(BUILD_DIR)/unown "$(DESTDIR)$(PREFIX)/bin/unown"

bench: build
	python3 tools/bench_long_lived.py
	python3 tools/bench_steady.py --count 50 --repeats 3 --mode both

bench-steady: build
	python3 tools/bench_steady.py --count 50 --repeats 3 --mode steady

bench-long: build
	python3 tools/bench_long_lived.py

clean:
	rm -rf $(BUILD_DIR) tools/__pycache__