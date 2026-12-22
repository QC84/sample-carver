# `make check` runs the same lint + tests as CI (.github/workflows/ci.yml).
# The first run creates .venv and installs scarve with its [dev] tools.

VENV := .venv

check: $(VENV)/bin/pytest
	$(VENV)/bin/ruff check .
	$(VENV)/bin/pytest -q

# Rebuilt only when pyproject.toml changes (make compares file dates).
$(VENV)/bin/pytest: pyproject.toml
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -e '.[dev]'
	touch $@

# Records the README's GIFs again. Needs ffmpeg.
demo: $(VENV)/bin/pytest
	$(VENV)/bin/python demo/record.py

clean:
	rm -rf $(VENV)

.PHONY: check demo clean
