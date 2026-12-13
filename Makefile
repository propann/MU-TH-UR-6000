.PHONY: install run run-web test clean

PYTHON ?= python3
VENV ?= .venv
VENV_PYTHON = $(VENV)/bin/python

install:
	$(PYTHON) -m venv $(VENV)
	$(VENV_PYTHON) -m pip install -r requirements.txt
	$(VENV_PYTHON) -m playwright install chromium

run:
	$(VENV_PYTHON) weyland_crypto_agent.py

run-web:
	$(VENV_PYTHON) weyland_jepa.py

test:
	@if [ -x $(VENV_PYTHON) ]; then $(VENV_PYTHON) -m unittest discover -s tests -v; else $(PYTHON) -m unittest discover -s tests -v; fi

clean:
	rm -rf __pycache__ tools/__pycache__ tests/__pycache__ *.log
