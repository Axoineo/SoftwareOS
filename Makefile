# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

.DEFAULT_GOAL := help
PYTHON ?= python3
export PYTHONDONTWRITEBYTECODE := 1
CARGO_FLAGS := --workspace --locked --offline

# Replace each entry with a real, tested recipe in its owning ticket.
pending := smoke:I01 bench:Q01 image:D01 \
           upgrade-test:R04 recovery-test:R04 release-check:L01
unavailable := $(foreach pair,$(pending),$(firstword $(subst :, ,$(pair))))

.PHONY: help setup prerequisites check check-plan format lint test build clean vm vm-selector resolve iso rebuild-check $(unavailable)

help:
	@echo "Development: setup check check-plan format lint test build clean vm vm-selector resolve iso rebuild-check"
	@echo "Unavailable (target:ticket): $(pending)"

setup: prerequisites
	cargo fetch --locked
	cargo metadata --locked --offline --format-version 1 >/dev/null

prerequisites:
	@$(PYTHON) tools/check_toolchain.py
	@git --version
	@cargo fmt --version
	@cargo clippy --version

check: prerequisites check-plan lint test

check-plan:
	$(PYTHON) tools/check_licenses.py
	$(PYTHON) SoftwareOS/tools/check.py
	$(PYTHON) -m unittest discover -s tests/build
	$(PYTHON) -m unittest discover -s tests/vm
	cd SoftwareOS && $(PYTHON) -m unittest discover -s tests

format:
	cargo fmt --all

lint:
	cargo fmt --all -- --check
	cargo clippy $(CARGO_FLAGS) --all-targets -- -D warnings

test:
	cargo test $(CARGO_FLAGS)

build:
	cargo build $(CARGO_FLAGS) --all-targets

clean:
	cargo clean --target-dir target

vm:
	$(PYTHON) tests/vm/boot.py

vm-selector:
	$(PYTHON) tests/vm/selector.py

resolve:
	$(PYTHON) build/resolve.py

iso:
	$(PYTHON) build/image.py

rebuild-check:
	$(PYTHON) build/image.py --compare

$(unavailable):
	@echo "make $@ is unavailable. See ticket $(patsubst $@:%,%,$(filter $@:%,$(pending)))." >&2
	@exit 2
