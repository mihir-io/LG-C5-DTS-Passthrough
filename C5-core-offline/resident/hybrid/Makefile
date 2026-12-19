# SPDX-License-Identifier: GPL-2.0-only
# Host-only experiments. No Kbuild, installation, service or TV access.
SHELL := /bin/sh
ROOT := ../../..
KMOD := $(ROOT)/upstream/kmod
HAL := $(KMOD)/target/aud-hal
OUT := out
CROSS ?= aarch64-linux-gnu-
EMU ?= qemu-aarch64
RUSTC ?= rustc
TARGET := aarch64-unknown-none-softfloat
CFLAGS := -std=c11 -Wall -Wextra -Werror -Wno-unused-function -O2 -g -I$(HAL)
RFLAGS := --edition 2024 -D warnings -C panic=abort -C opt-level=2 -C overflow-checks=yes -C no-redzone=yes
HEADERS := ../c5_output.h abi.h $(HAL)/earc_probe.h $(HAL)/earc_hdmi.h $(HAL)/earc_decode.h
MEMCHECK := valgrind --tool=memcheck --error-exitcode=86 --leak-check=full --show-leak-kinds=all --errors-for-leak-kinds=all --track-origins=yes

.PHONY: all check native arm64 memcheck quality format clippy supervisor-memcheck
all: native
check: format clippy native arm64 memcheck quality

$(OUT):
	mkdir -p $@

format:
	rustfmt --edition 2024 --check policy.rs abi.rs

clippy: $(OUT)/host.o
	clippy-driver --edition 2024 -D warnings --crate-name c5_policy --crate-type rlib --emit=metadata -o $(OUT)/check-policy.rmeta policy.rs
	clippy-driver --edition 2024 -D warnings --crate-name c5_abi --crate-type rlib --extern c5_policy=$(OUT)/libhost.rlib --emit=metadata -o $(OUT)/check-abi.rmeta abi.rs

$(OUT)/unit: policy.rs Makefile | $(OUT)
	$(RUSTC) --edition 2024 -D warnings --test $< -o $@

$(OUT)/host.o: policy.rs abi.rs Makefile | $(OUT)
	$(RUSTC) $(RFLAGS) -C debuginfo=1 --crate-name c5_policy --crate-type rlib policy.rs -o $(OUT)/libhost.rlib
	$(RUSTC) $(RFLAGS) -C debuginfo=1 --crate-name c5_abi --crate-type rlib --extern c5_policy=$(OUT)/libhost.rlib --emit=obj abi.rs -o $@

$(OUT)/arm64.o: policy.rs abi.rs Makefile | $(OUT)
	$(RUSTC) $(RFLAGS) --target $(TARGET) --crate-name c5_policy --crate-type rlib policy.rs -o $(OUT)/libarm64.rlib
	$(RUSTC) $(RFLAGS) --target $(TARGET) --crate-name c5_abi --crate-type rlib --extern c5_policy=$(OUT)/libarm64.rlib --emit=obj abi.rs -o $@

$(OUT)/host-ref: ../rules_test.c $(HEADERS) Makefile | $(OUT)
	$(CC) $(CFLAGS) $< -o $@
$(OUT)/host-%: %.c $(HEADERS) ../rules_test.c $(OUT)/host.o Makefile
	$(CC) $(CFLAGS) -pthread $< $(OUT)/host.o -o $@
$(OUT)/arm64-ref: ../rules_test.c $(HEADERS) Makefile | $(OUT)
	$(CROSS)gcc $(CFLAGS) -static -mgeneral-regs-only $< -o $@
$(OUT)/arm64-%: %.c $(HEADERS) ../rules_test.c $(OUT)/arm64.o Makefile
	$(CROSS)gcc $(CFLAGS) -static -mgeneral-regs-only -pthread $< $(OUT)/arm64.o -o $@

native: $(OUT)/unit $(OUT)/host-ref $(OUT)/host-legacy $(OUT)/host-check $(OUT)/host-observed
	$(OUT)/unit
	$(OUT)/host-ref
	$(OUT)/host-legacy
	$(OUT)/host-check > $(OUT)/host.txt
	$(OUT)/host-observed >> $(OUT)/host.txt
	cat $(OUT)/host.txt

arm64: native $(OUT)/arm64-ref $(OUT)/arm64-legacy $(OUT)/arm64-check $(OUT)/arm64-observed
	sh object-check.sh $(CROSS) $(OUT)/arm64.o
	$(EMU) $(OUT)/arm64-ref
	$(EMU) $(OUT)/arm64-legacy
	$(EMU) $(OUT)/arm64-check > $(OUT)/arm64.txt
	$(EMU) $(OUT)/arm64-observed >> $(OUT)/arm64.txt
	cmp $(OUT)/host.txt $(OUT)/arm64.txt

memcheck: native
	$(MEMCHECK) --log-file=$(OUT)/reference.memcheck $(OUT)/host-ref
	$(MEMCHECK) --log-file=$(OUT)/legacy.memcheck $(OUT)/host-legacy
	$(MEMCHECK) --log-file=$(OUT)/compare.memcheck $(OUT)/host-check > $(OUT)/memcheck.txt
	$(MEMCHECK) --log-file=$(OUT)/observed.memcheck $(OUT)/host-observed >> $(OUT)/memcheck.txt
	valgrind -s --tool=helgrind --error-exitcode=86 --log-file=$(OUT)/observed.helgrind $(OUT)/host-observed
	cmp $(OUT)/host.txt $(OUT)/memcheck.txt
	grep 'ERROR SUMMARY' $(OUT)/*.memcheck $(OUT)/observed.helgrind

quality: | $(OUT)
	sh review.sh $(KMOD) $(OUT)

# Optional separate test. Only this Cargo invocation changes the rustix feature.
supervisor-memcheck: | $(OUT)
	sh supervisor-check.sh > $(OUT)/supervisor.log 2>&1 || { tail -60 $(OUT)/supervisor.log; exit 1; }
	grep -E 'test result:|ERROR SUMMARY:| (definitely|indirectly|possibly) lost:| still reachable:' $(OUT)/supervisor.log
