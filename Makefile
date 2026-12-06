.PHONY: help test run json html terrain web venv install clean

VENV     ?= .venv
PYTHON   ?= $(if $(wildcard $(VENV)/bin/python),$(VENV)/bin/python,python3)
SCENARIO ?= examples/wangen-ulm.json
SOURCE   ?=
REPORT   ?= report.html
HOST     ?= 127.0.0.1
PORT     ?= 8765

export PYTHONPATH := src

help: ## Show this help
	@awk 'BEGIN {FS = "## "} /^[a-zA-Z_-]+:.*## / {split($$1, t, ":"); printf "  \033[36m%-12s\033[0m %s\n", t[1], $$2}' $(MAKEFILE_LIST)

test: ## Run the unit test suite
	$(PYTHON) -m unittest discover -s tests -v

run: ## Run a scenario (SCENARIO=... SOURCE=...)
	$(PYTHON) -m meshtastic_sim $(SCENARIO) $(if $(SOURCE),--source $(SOURCE),)

json: ## Run a scenario and print JSON (SCENARIO=...)
	$(PYTHON) -m meshtastic_sim $(SCENARIO) --json

html: ## Write an HTML report (SCENARIO=... REPORT=report.html)
	$(PYTHON) -m meshtastic_sim $(SCENARIO) --html $(REPORT)
	@echo "Report written to $(REPORT)"

terrain: ## Run a terrain-aware scenario (SCENARIO=... SOURCE=...)
	$(PYTHON) -m meshtastic_sim $(SCENARIO) --terrain $(if $(SOURCE),--source $(SOURCE),)

web: ## Start the interactive map (HOST=127.0.0.1 PORT=8765)
	$(PYTHON) -m meshtastic_sim.webapp --host $(HOST) --port $(PORT)

venv: ## Create the virtualenv in .venv (activate: source .venv/bin/activate)
	python3 -m venv $(VENV)
	@echo "Activate with: source $(VENV)/bin/activate"

install: venv ## Install the package in editable mode into .venv
	$(VENV)/bin/python -m pip install -e .

clean: ## Remove caches and generated reports
	rm -rf .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	rm -f $(REPORT)

.DEFAULT_GOAL := help
