PYTHON ?= python3

.PHONY: test demo

test:
	$(PYTHON) -ISB skills/goal-straight/scripts/selftest.py
	$(PYTHON) -ISB tests/test_hooks.py
	$(PYTHON) -ISB tests/demo.py

demo:
	$(PYTHON) -ISB tests/demo.py
