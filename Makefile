PYTHON ?= python
RUNNER := tools/test_runner.py

.PHONY: test-unit test-bundle test-integration verify

test-unit:
	$(PYTHON) $(RUNNER) test-unit

test-bundle:
	$(PYTHON) $(RUNNER) test-bundle

test-integration:
	$(PYTHON) $(RUNNER) test-integration

verify:
	$(PYTHON) $(RUNNER) verify
