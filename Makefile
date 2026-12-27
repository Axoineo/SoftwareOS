# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

.DEFAULT_GOAL := help
PYTHON ?= python3
export PYTHONDONTWRITEBYTECODE := 1
CARGO_FLAGS := --workspace --locked --offline

# Replace each entry with a real, tested recipe in its owning ticket.
pending := upgrade-test:R04 recovery-test:R04 release-check:L01
unavailable := $(foreach pair,$(pending),$(firstword $(subst :, ,$(pair))))

.PHONY: help setup prerequisites check check-plan format lint test build clean vm vm-selector vm-graphics vm-hardening vm-blender vm-wireshark smoke graphics-test resolve iso rebuild-check $(unavailable)
.PHONY: bench fixtures fixtures-verify image vm-image installer-preview vm-installer progress
.PHONY: login-image vm-state vm-recovery vm-performance vm-start vm-hardware vm-network vm-software vm-windows hardware-iso

help:
	@echo "Hardware: hardware-iso vm-start vm-hardware vm-network vm-software vm-windows"
	@echo "Installed VM: image vm-image installer-preview vm-installer login-image vm-state vm-recovery vm-performance"
	@echo "Update README: progress"
	@echo "Development: bench setup check check-plan format lint test build clean vm vm-selector vm-graphics vm-hardening vm-blender vm-wireshark smoke graphics-test resolve iso rebuild-check"
	@echo "Application fixtures: fixtures fixtures-verify"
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

progress:
	$(PYTHON) tools/release_progress.py --write

check-plan:
	$(PYTHON) tools/check_licenses.py
	$(PYTHON) SoftwareOS/tools/check.py
	$(PYTHON) tools/release_progress.py
	$(PYTHON) -m unittest discover -s tests/bench
	$(PYTHON) -m unittest discover -s tests/fixtures
	$(PYTHON) -m unittest discover -s tests/build
	$(PYTHON) -m unittest discover -s tests/vm
	cd SoftwareOS && $(PYTHON) -m unittest discover -s tests

bench:
	$(PYTHON) tools/bench.py

fixtures:
	$(PYTHON) tests/fixtures/generate.py

fixtures-verify:
	$(PYTHON) tests/fixtures/generate.py --verify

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

vm-hardening:
	$(PYTHON) tests/vm/hardening.py

smoke:
	$(PYTHON) tests/vm/smoke.py

vm-blender:
	$(PYTHON) tests/vm/blender.py

vm-wireshark:
	$(PYTHON) tests/vm/wireshark.py

vm-graphics:
	$(PYTHON) tests/vm/selector.py --graphics

vm-start:
	$(PYTHON) tests/vm/start.py $(CASES)

vm-hardware:
	$(PYTHON) tests/vm/selector.py --graphics --hardware

vm-network:
	$(PYTHON) tests/vm/network.py

vm-software:
	$(PYTHON) tests/vm/software.py

vm-windows:
	$(PYTHON) tests/vm/windows.py

hardware-iso:
	$(PYTHON) tests/fixtures/hardware_iso.py

resolve:
	$(PYTHON) build/resolve.py

iso:
	$(PYTHON) build/image.py

image:
	unshare --map-auto --map-root-user --net -- $(PYTHON) build/installed.py

vm-image:
	$(PYTHON) tests/vm/installed_boot.py

installer-preview:
	$(PYTHON) tests/vm/installer.py

vm-installer:
	$(PYTHON) tests/vm/installer.py --test

login-image:
	cargo build --locked --offline --release -p softwareos-selector --bin softwareos-selector
	unshare --map-auto --map-root-user --net -- $(PYTHON) build/installed.py --login

vm-state:
	$(PYTHON) tests/vm/state.py

vm-recovery:
	$(PYTHON) tests/vm/recovery.py $(CASES)

vm-performance:
	$(PYTHON) tests/vm/installed_smoke.py

rebuild-check:
	$(PYTHON) build/image.py --compare

$(unavailable):
	@echo "make $@ is unavailable. See ticket $(patsubst $@:%,%,$(filter $@:%,$(pending)))." >&2
	@exit 2

graphics-test:
	mkdir -p out/g01
	$(CC) -Wall -Wextra -Werror tests/graphics/window.c -o out/g01/window $$(pkg-config --cflags --libs gtk+-3.0)
	cargo build --locked --offline -p softwareos-selector --example graphics --target-dir target
	systemd-run --user --scope --collect --quiet --unit=softwareos-g01.scope \
		"$(CURDIR)/target/debug/examples/graphics"
