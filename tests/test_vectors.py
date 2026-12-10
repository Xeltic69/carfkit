"""Golden test vectors: every file in tests/vectors/manifest.json must produce exactly
the expected set of rule IDs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from carfkit import History, validate

VEC = Path(__file__).parent / "vectors"
MANIFEST = json.loads((VEC / "manifest.json").read_text(encoding="utf-8"))["vectors"]


@pytest.mark.parametrize("vector", MANIFEST, ids=[v["file"] for v in MANIFEST])
def test_vector(vector, schema):
    prior = [VEC / p for p in vector.get("prior", [])]
    report = validate(
        VEC / vector["file"],
        context=vector.get("context", "domestic"),
        environment=vector.get("environment"),
        history=History.from_files(prior) if prior else None,
        schema=schema,
    )
    found = sorted({f.rule_id for f in report.findings})
    assert found == vector["expected"], [f.to_dict() for f in report.findings]


def test_every_rule_has_an_invalid_vector():
    from carfkit.rules import RULES

    covered = {rid for v in MANIFEST for rid in v["expected"]}
    missing = [r.id for r, _ in RULES if r.id not in covered]
    assert not missing, f"rules without a test vector: {missing}"
