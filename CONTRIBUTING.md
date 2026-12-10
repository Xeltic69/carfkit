# Contributing

Thanks for helping. Keep changes small and tested.

1. `python -m venv .venv`, then `pip install -e .[dev]` and `carfkit schema fetch`.
2. Every rule needs: a stable ID, an official source in `reference` (OECD user guide
   section or status-message code), and at least one failing vector in
   `scripts/make_vectors.py`. Run `python scripts/make_vectors.py` and
   `python scripts/make_rules_doc.py` after changing rules.
3. Never invent field names, codes or limits: cite the OECD or national document.
   Checks that are not in an official text must be `lint=True` warnings.
4. Before a pull request: `ruff check .`, `ruff format --check .`, `pytest`.
5. Do not commit the OECD XSD files or other documents without a clear licence.

National rule sets (e.g. a member state's extra checks) are welcome as separate,
opt-in modules with their source documents linked.
