PYTHON ?= python
RUNNER := tools/test_runner.py

.PHONY: secret-scan test-unit test-bundle test-integration verify

secret-scan:
	$(PYTHON) $(RUNNER) secret-scan

test-unit:
	$(PYTHON) $(RUNNER) test-unit

test-bundle:
	$(PYTHON) $(RUNNER) test-bundle

test-integration:
	$(PYTHON) $(RUNNER) test-integration

verify:
	$(PYTHON) $(RUNNER) verify
