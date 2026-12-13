.PHONY: install run test clean

PYTHON ?= python3
VENV ?= .venv
VENV_PYTHON = $(VENV)/bin/python

install:
	$(PYTHON) -m venv $(VENV)
	$(VENV_PYTHON) -m pip install -r requirements.txt
	$(VENV_PYTHON) -m playwright install chromium

run:
	$(VENV_PYTHON) weyland_jepa.py

test:
	$(PYTHON) -m unittest discover -s tests -v

clean:
	rm -rf __pycache__ tests/__pycache__ *.log
