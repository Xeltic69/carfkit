"""v0.2.0: robustness (mutation fuzzing), output formats, input expansion."""

from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

import pytest
from lxml import etree

from carfkit import History, validate
from carfkit.cli import main
from carfkit.formats import to_github_annotations, to_sarif

VEC = Path(__file__).parent / "vectors"
EX = Path(__file__).parent.parent / "examples"
ROOT = Path(__file__).parent.parent

_TEXTS = [
    "",
    "abc",
    "-1",
    "1e5",
    "NaN",
    "sNaN",
    "Infinity",
    "-Infinity",
    "2026-13-45",
    "0001-01-01",
]
_TEXTS += [" ", "99999999999999999999.999", "-5.123", "\u00df" * 50]


def _mutate(root: etree._Element, rng: random.Random) -> None:
    els = [e for e in root.iter() if isinstance(e.tag, str)]
    e = rng.choice(els)
    parent = e.getparent()
    kind = rng.choice(["del", "dup", "text", "empty", "attr", "delattr", "move", "tag"])
    if kind == "del" and parent is not None:
        parent.remove(e)
    elif kind == "dup" and parent is not None:
        parent.insert(rng.randrange(len(parent) + 1), etree.fromstring(etree.tostring(e)))
    elif kind == "text":
        e.text = rng.choice(_TEXTS)
    elif kind == "empty":
        for child in list(e):
            e.remove(child)
        e.text = None
    elif kind == "attr":
        e.set(
            rng.choice(["unknown", "issuedBy", "type", "currCode"]), rng.choice(["true", "", "zz"])
        )
    elif kind == "delattr" and e.attrib:
        del e.attrib[rng.choice(list(e.attrib))]
    elif kind == "move" and parent is not None:
        target = rng.choice(els)
        if target is not e and target not in e.iterdescendants():
            target.append(e)
    elif kind == "tag":
        e.tag = rng.choice(els).tag


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_mutation_fuzz_never_crashes_a_rule(seed):
    """Mutated documents must never make a rule crash ('rule could not be evaluated')."""
    rng = random.Random(seed)
    files = [*sorted(VEC.glob("*.xml")), EX / "dac8_de_2026.xml"]
    for _ in range(150):
        path = rng.choice(files)
        root = etree.parse(str(path)).getroot()
        for _ in range(rng.randint(1, 4)):
            _mutate(root, rng)
        data = etree.tostring(root)
        for context in ("domestic", "exchange"):
            report = validate(
                data,
                context=context,
                xsd=False,
                history=History.from_files([path]) if rng.random() < 0.3 else None,
                environment=rng.choice([None, "production", "test"]),
            )
            broken = [f for f in report.findings if "could not be evaluated" in f.message]
            assert not broken, (path.name, broken)


@pytest.mark.parametrize("text", ["NaN", "sNaN", "Infinity", "-Infinity"])
def test_non_finite_amounts_do_not_crash_rules(text):
    root = etree.parse(str(EX / "dac8_de_2026.xml")).getroot()
    for el in root.iter("{*}Amount", "{*}NumberofUnits", "{*}NumberofTransactions"):
        el.text = text
    report = validate(etree.tostring(root), xsd=False)
    assert not [f for f in report.findings if "could not be evaluated" in f.message]


@pytest.mark.parametrize(
    "data",
    [
        b"<html><body>x</body></html>",
        b"<a xmlns='urn:oecd:ties:carf:v1'/>",
        b"<CARF_OECD version='1.5'/>",
    ],
)
def test_non_carf_root_is_an_error_even_without_xsd(data):
    report = validate(data, xsd=False)
    assert not report.ok
    assert report.findings[0].rule_id == "XML"
    assert "root element" in report.findings[0].message


def test_github_annotations_format_and_escaping(capsys, schema):
    assert main(["validate", "--format", "github", str(VEC / "TRX-001_negative_amount.xml")]) == 1
    out = capsys.readouterr().out
    first = out.splitlines()[0]
    assert first.startswith("::error file=")
    assert "title=TRX-001 [OECD 60001]" in first.replace("%3A", ":").replace("%2C", ",")
    assert "TRX-001_negative_amount.xml: INVALID" in out
    report = validate(b"<a/>", xsd=False)
    report.source = "dir/we,ird:file.xml"
    report.findings[0].message = "100%\nnext"
    line = to_github_annotations([report])
    assert "file=dir/we%2Cird%3Afile.xml" in line
    assert line.endswith("100%25%0Anext (/a)") or "100%25%0Anext" in line
    assert "\n" not in line


def test_sarif_output(capsys, schema):
    assert main(["validate", "--format", "sarif", str(VEC / "TRX-001_negative_amount.xml")]) == 1
    log = json.loads(capsys.readouterr().out)
    assert log["version"] == "2.1.0"
    run = log["runs"][0]
    assert run["tool"]["driver"]["name"] == "carfkit"
    rule_ids = {r["id"] for r in run["tool"]["driver"]["rules"]}
    assert {"XSD", "XML", "TRX-001"} <= rule_ids
    res = next(r for r in run["results"] if r["ruleId"] == "TRX-001")
    assert res["level"] == "error"
    assert res["locations"][0]["physicalLocation"]["region"]["startLine"] > 0
    assert all(r["ruleId"] in rule_ids for r in run["results"])
    assert json.loads(to_sarif([]))["runs"][0]["results"] == []


def test_directory_and_wildcard_expansion(tmp_path, capsys):
    for name in ("valid_base_domestic.xml", "valid_nil_domestic.xml"):
        shutil.copy(VEC / name, tmp_path / name)
    (tmp_path / "notes.txt").write_text("ignore me", encoding="utf-8")
    assert main(["validate", "--no-xsd", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.count("VALID") == 2 and "notes.txt" not in out
    assert main(["validate", "--no-xsd", str(tmp_path / "valid_*.xml")]) == 0
    assert capsys.readouterr().out.count("VALID") == 2
    assert main(["validate", "--no-xsd", str(tmp_path / "zzz*.xml")]) == 2
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["validate", str(empty)]) == 2
    assert main(["validate", str(tmp_path / "missing.xml")]) == 2


def test_integration_files_present():
    assert "carfkit validate" in (ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
    action = (ROOT / "action.yml").read_text(encoding="utf-8")
    assert "using: composite" in action and "--format github" in action
