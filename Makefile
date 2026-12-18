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
	unown/smt2/lexer.hydro \
	unown/proof/drat.hydro \
	unown/sat/cdcl.hydro \
	unown/sat/dimacs.hydro \
	cli/main.hydro

HYDRO_ASM := $(patsubst %.hydro,$(BUILD_DIR)/asm/%.asm,$(HYDRO_SRCS))

.PHONY: all build check test vapor vapor-sat clean

all: build

$(BUILD_DIR)/asm/unown/sat/dimacs.asm: unown/sat/dimacs.hydro $(BUILD_DIR)/asm/unown/proof/drat.asm $(HYDRO)
	@mkdir -p $(dir $@)
	$(HYDRO) compile --reproducible $< -o $@

$(BUILD_DIR)/asm/cli/main.asm: cli/main.hydro \
		$(BUILD_DIR)/asm/unown/core/arena.asm \
		$(BUILD_DIR)/asm/unown/smt2/lexer.asm \
		$(BUILD_DIR)/asm/unown/proof/drat.asm \
		$(BUILD_DIR)/asm/unown/sat/cdcl.asm \
		$(BUILD_DIR)/asm/unown/sat/dimacs.asm \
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

vapor: build
	python3 tools/vapor_diff.py --unown $(BUILD_DIR)/unown
	python3 tools/vapor_diff.py --mode sat --unown $(BUILD_DIR)/unown --count 500

vapor-sat: build
	python3 tools/vapor_diff.py --mode sat --unown $(BUILD_DIR)/unown --count 10000

clean:
	rm -rf $(BUILD_DIR)