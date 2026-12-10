"""v0.2.1 regressions: SARIF/github paths, wrong-root duplicates, input expansion,
--json conflict, non-UTF-8 consoles."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from carfkit import validate
from carfkit.cli import _expand_inputs, main
from carfkit.formats import _artifact_uri, to_github_annotations, to_sarif

VEC = Path(__file__).parent / "vectors"
EX = Path(__file__).parent.parent / "examples"


def test_artifact_uri_is_percent_encoded_and_relative(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert _artifact_uri("sp ace\\x b#c.xml") == "sp%20ace/x%20b%23c.xml"
    # absolute path inside the cwd becomes repo-relative
    assert _artifact_uri(str(tmp_path / "sub" / "a b.xml")) == "sub/a%20b.xml"
    assert _artifact_uri("<bytes>") == "%3Cbytes%3E"


def test_artifact_uri_outside_cwd_is_a_file_uri(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    uri = _artifact_uri(str(tmp_path / "other dir" / "a#b.xml"))
    assert uri.startswith("file:///")
    assert "%20" in uri and "%23" in uri and "\\" not in uri


def test_sarif_and_github_use_workspace_relative_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    xml = tmp_path / "a b#c.xml"
    xml.write_bytes(b"<a xmlns='urn:oecd:ties:carf:v1'/>")
    report = validate(xml, xsd=False)
    report.source = str(xml)  # absolute, as when the CI passes $GITHUB_WORKSPACE paths
    log = json.loads(to_sarif([report]))
    uri = log["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"][
        "uri"
    ]
    assert uri == "a%20b%23c.xml"
    assert "file=a b#c.xml," in to_github_annotations([report])


def test_wrong_root_with_xsd_is_a_single_finding(schema):
    report = validate(b"<a xmlns='x'/>", schema=schema)
    assert [f.rule_id for f in report.findings] == ["XML"]
    assert "root element" in report.findings[0].message


def test_overlapping_inputs_are_deduplicated(tmp_path, capsys):
    shutil.copy(VEC / "valid_base_domestic.xml", tmp_path / "a.xml")
    f = str(tmp_path / "a.xml")
    assert _expand_inputs([str(tmp_path), f, str(tmp_path / "*.xml")]) == [str(tmp_path / "a.xml")]
    assert main(["validate", "--no-xsd", "--format", "sarif", str(tmp_path), f]) == 0
    assert capsys.readouterr().out.count('"artifactLocation"') == 0  # valid: no results
    assert main(["validate", "--no-xsd", str(tmp_path), f]) == 0
    assert capsys.readouterr().out.count("VALID") == 1


def test_directory_walk_finds_uppercase_and_skips_tool_dirs(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "B.XML").write_text("<a/>", encoding="utf-8")
    (tmp_path / "a.xml").write_text("<a/>", encoding="utf-8")
    for skipped in (".venv/lib", "node_modules/pkg", ".git/x", "venv", "__pycache__"):
        d = tmp_path / skipped
        d.mkdir(parents=True)
        (d / "bad.xml").write_text("<a/>", encoding="utf-8")
    got = [Path(p).relative_to(tmp_path).as_posix() for p in _expand_inputs([str(tmp_path)])]
    assert got == ["a.xml", "x/B.XML"]
    # an explicitly named hidden directory is still searched
    assert len(_expand_inputs([str(tmp_path / ".venv")])) == 1


def test_prior_accepts_wildcards(tmp_path, capsys):
    shutil.copy(VEC / "valid_base_domestic.xml", tmp_path / "p1.xml")
    shutil.copy(VEC / "valid_nil_domestic.xml", tmp_path / "p2.xml")
    target = str(VEC / "valid_base_domestic.xml")
    assert main(["validate", "--no-xsd", "--prior", str(tmp_path / "p*.xml"), target]) in (0, 1)
    assert "no files match" not in capsys.readouterr().err
    assert main(["validate", "--no-xsd", "--prior", str(tmp_path / "zz*.xml"), target]) == 2


@pytest.mark.parametrize("fmt", ["github", "sarif", "text"])
def test_json_flag_conflicts_with_format(fmt, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["validate", "--json", "--format", fmt, str(VEC / "valid_base_domestic.xml")])
    assert exc.value.code == 2
    assert "not allowed with" in capsys.readouterr().err


def test_json_alone_still_works(capsys):
    assert main(["validate", "--no-xsd", "--json", str(VEC / "valid_base_domestic.xml")]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True


@pytest.mark.parametrize("fmt", ["text", "github", "sarif"])
def test_non_ascii_output_on_cp1252_stdout_does_not_crash(tmp_path, fmt):
    src = (EX / "dac8_de_2026.xml").read_text(encoding="utf-8")
    assert "<Amount" in src
    i = src.index("<Amount")
    j = src.index(">", i) + 1
    k = src.index("</Amount>", j)
    bad = tmp_path / "arabic.xml"
    bad.write_text(src[:j] + "\u0661\u0662\u0663" + src[k:], encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    proc = subprocess.run(
        [sys.executable, "-m", "carfkit", "validate", "--no-xsd", "--format", fmt, str(bad)],
        capture_output=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 1, proc.stderr.decode("ascii", "replace")
    assert b"Traceback" not in proc.stderr
    assert proc.stdout
