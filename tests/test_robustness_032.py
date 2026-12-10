"""v0.3.2: hostile and malformed input for every command must give a clear error, never a crash.

The fuzz tests are seeded (reproducible) and drive the CLI entry point, so any
exception that escapes the documented error types shows up as exit code 4
("internal error") and fails the test.
"""

from __future__ import annotations

import copy
import json
import random
import re
from decimal import Decimal
from pathlib import Path

import pytest
from lxml import etree
from test_robustness_and_formats import _mutate

from carfkit import new_correction
from carfkit.builder import format_amount, format_units, to_xml
from carfkit.cli import main
from carfkit.correction import CorrectionError
from carfkit.inputs import InputError, load_input, message_from_dict, read_transactions_csv
from carfkit.parse import ParseError, parse_xml

VEC = Path(__file__).parent / "vectors"
EX = Path(__file__).parent.parent / "examples"
EX_JSON = EX / "dac8_de_2026.json"
EX_CSV = EX / "dac8_de_2026_transactions.csv"
XML_FILES = [*sorted(VEC.glob("*.xml")), EX / "dac8_de_2026.xml"]


def _run(capsys, argv: list[str]) -> tuple[int, str]:
    rc = main(argv)
    err = capsys.readouterr().err
    assert rc != 4, (argv, err)
    assert "Traceback" not in err
    return rc, err


# -- seeded fuzzing ------------------------------------------------------------------


@pytest.mark.parametrize("seed", [11, 12])
def test_fuzz_xml_commands_never_crash(seed, tmp_path, capsys):
    """to-json, build of its output, new-correction (XML and --json) on mutated messages."""
    rng = random.Random(seed)
    for i in range(60):
        path = rng.choice(XML_FILES)
        root = etree.parse(str(path)).getroot()
        for _ in range(rng.randint(1, 4)):
            _mutate(root, rng)
        data = etree.tostring(root)
        if rng.random() < 0.2:  # byte-level damage
            raw = bytearray(data)
            for _ in range(rng.randint(1, 4)):
                raw[rng.randrange(len(raw))] = rng.randrange(256)
            data = bytes(raw)
        src = tmp_path / f"m{i}.xml"
        src.write_bytes(data)
        out_json = tmp_path / "o.json"
        out_json.unlink(missing_ok=True)
        rc, _ = _run(capsys, ["to-json", str(src), "-o", str(out_json)])
        if rc == 0:
            _run(capsys, ["build", str(out_json), "-o", str(tmp_path / "o.xml"), "--no-validate"])
        ids = re.findall(rb"DocRefId>([^<]+)<", data) or [b"none"]
        doc_ref_id = rng.choice(ids).decode("utf-8", "replace")
        argv = ["new-correction", str(src), "--doc-ref-id", doc_ref_id, "-o", str(tmp_path / "c")]
        argv += ["--json"] if rng.random() < 0.5 else []
        argv += ["--delete"] if rng.random() < 0.3 else []
        _run(capsys, argv)


_VALUES = [None, 0, -1, 1.5, 10**30, True, "", " ", "x", "\x00", "\ud800", "￾", [], {}]


def _json_nodes(obj, path=()):
    yield path, obj
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _json_nodes(v, (*path, k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _json_nodes(v, (*path, i))


@pytest.mark.parametrize("seed", [21, 22])
def test_fuzz_json_input_only_raises_input_error(seed):
    """Mutated JSON input either builds or raises InputError (exit 2), nothing else."""
    rng = random.Random(seed)
    base = json.loads(EX_JSON.read_text(encoding="utf-8"))
    for _ in range(300):
        data = copy.deepcopy(base)
        for _ in range(rng.randint(1, 4)):
            path, _value = rng.choice(list(_json_nodes(data)))
            if not path:
                continue
            parent = data
            for key in path[:-1]:
                parent = parent[key]
            if rng.random() < 0.7:
                parent[path[-1]] = copy.deepcopy(rng.choice(_VALUES))
            elif isinstance(parent, dict):
                del parent[path[-1]]
            else:
                parent.pop(path[-1])
        try:
            to_xml(message_from_dict(data))
        except InputError:
            pass


# -- new-correction on broken prior messages ------------------------------------------


def _base_root() -> etree._Element:
    return etree.parse(str(VEC / "valid_base_domestic.xml")).getroot()


def _user_ids(root: etree._Element) -> list[str]:
    return [e.text for e in root.iterfind("{*}CARFBody/{*}CryptoUsers/{*}DocSpec/{*}DocRefId")]


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (lambda r: r.remove(r.find("{*}MessageSpec")), "MessageSpec is missing"),
        (
            lambda r: r.find("{*}MessageSpec").remove(r.find("{*}MessageSpec/{*}Timestamp")),
            "MessageSpec/Timestamp is missing",
        ),
        (
            lambda r: r.find("{*}MessageSpec").remove(r.find("{*}MessageSpec/{*}MessageTypeIndic")),
            "MessageSpec/MessageTypeIndic is missing",
        ),
        (
            lambda r: r.find("{*}CARFBody/{*}RCASP").remove(
                r.find("{*}CARFBody/{*}RCASP/{*}DocSpec")
            ),
            "RCASP in CARFBody 1 has no DocSpec/DocRefId",
        ),
    ],
)
def test_correction_of_broken_prior_is_a_clear_error(damage, message):
    root = _base_root()
    target = _user_ids(root)[0]
    damage(root)
    with pytest.raises(CorrectionError, match=re.escape(message)) as info:
        new_correction(etree.tostring(root), [target])
    assert "carfkit validate" in str(info.value)


def test_correction_rejects_non_carf_root_entities_and_empty_ids(tmp_path, capsys):
    with pytest.raises(CorrectionError, match="expected CARF_OECD"):
        new_correction(b"<html><DocRefId>x</DocRefId></html>", ["x"])
    root = _base_root()
    with pytest.raises(CorrectionError, match="DocRefId to correct is empty"):
        new_correction(etree.tostring(root), [" "])
    with pytest.raises(CorrectionError, match="no DocRefId given"):
        new_correction(etree.tostring(root), [])
    text = (VEC / "valid_base_domestic.xml").read_text(encoding="utf-8")
    text = re.sub(r"^<\?xml[^>]*\?>\s*", "", text)
    text = '<!DOCTYPE CARF_OECD [<!ENTITY city "Berlin">]>\n' + re.sub(
        r"(<City>)[^<]*", r"\1&city;", text
    )
    src = tmp_path / "entity.xml"
    src.write_text(text, encoding="utf-8")
    with pytest.raises(CorrectionError, match="entity reference &city;"):
        new_correction(src, _user_ids(root)[:1])
    rc, err = _run(capsys, ["new-correction", str(src), "--doc-ref-id", "x", "-o", "-"])
    assert rc == 2 and "entity reference" in err


# -- JSON / CSV encodings and characters ----------------------------------------------


def test_json_in_utf16_or_with_bom_is_accepted(tmp_path):
    text = EX_JSON.read_text(encoding="utf-8")
    expected = load_input(EX_JSON)
    for name, raw in (
        ("u16.json", text.encode("utf-16")),
        ("bom.json", b"\xef\xbb\xbf" + text.encode()),
    ):
        (tmp_path / name).write_bytes(raw)
        assert load_input(tmp_path / name).bodies[0].rcasp == expected.bodies[0].rcasp


def test_json_not_utf8_names_the_byte(tmp_path, capsys):
    data = json.loads(EX_JSON.read_text(encoding="utf-8"))
    data["rcasp"]["entity"]["name"] = "Müller GmbH"
    src = tmp_path / "cp.json"
    src.write_bytes(json.dumps(data, ensure_ascii=False).encode("cp1252"))
    rc, err = _run(capsys, ["build", str(src), "-o", str(tmp_path / "o.xml")])
    assert rc == 2
    assert "byte 0xFC" in err and "save the file as UTF-8" in err


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("[" * 100_000 + "]" * 100_000, "nested too deeply"),
        ('{"message": ' + "9" * 5000 + "}", "invalid JSON"),
        ("{", "invalid JSON"),
    ],
)
def test_hostile_json_documents(tmp_path, capsys, content, message):
    src = tmp_path / "in.json"
    src.write_text(content, encoding="utf-8")
    rc, err = _run(capsys, ["build", str(src), "-o", str(tmp_path / "o.xml")])
    assert rc == 2 and message in err


@pytest.mark.parametrize(
    ("value", "code"), [("A\x00B", "U+0000"), ("A\x1bB", "U+001B"), ("\ud800", "U+D800")]
)
def test_characters_xml_cannot_carry_are_input_errors(value, code):
    data = json.loads(EX_JSON.read_text(encoding="utf-8"))
    data["users"][0]["individual"]["address"]["city"] = value
    with pytest.raises(
        InputError, match=re.escape(f"$.users[0].individual.address.city: character {code}")
    ):
        message_from_dict(data)


def test_tab_newline_and_astral_characters_are_kept():
    data = json.loads(EX_JSON.read_text(encoding="utf-8"))
    data["users"][0]["individual"]["address"]["city"] = "A\tB\nC \U0001f600"
    xml = to_xml(message_from_dict(data))
    assert "A\tB\nC \U0001f600".encode() in xml


def test_csv_errors_have_file_and_line(tmp_path):
    lines = EX_CSV.read_text(encoding="utf-8").splitlines()
    bad_row = "u1,BTC é,CARF501,1,1,EUR,1,,,"
    cases = {
        "cp.csv": (
            "\n".join([*lines, bad_row]).encode("cp1252"),
            f"line {len(lines) + 1}: byte 0xE9",
        ),
        "nul.csv": ("\n".join([*lines, "u1,B\x00,CARF501,1,1,EUR,1,,,"]).encode(), "NUL"),
        "long.csv": (
            "\n".join([*lines, 'u1,"' + "x" * 200_000 + '",CARF501,1,1,EUR,1,,,']).encode(),
            "field larger than field limit",
        ),
    }
    for name, (raw, message) in cases.items():
        (tmp_path / name).write_bytes(raw)
        with pytest.raises(InputError, match=re.escape(message)):
            read_transactions_csv(tmp_path / name)


def test_csv_control_character_is_reported_with_row(tmp_path):
    lines = EX_CSV.read_text(encoding="utf-8").splitlines()
    src = tmp_path / "ctl.csv"
    src.write_text("\n".join([*lines, "u1,BT\x07C,CARF501,1,1,EUR,1,,,"]), encoding="utf-8")
    with pytest.raises(
        InputError, match=re.escape(f":{len(lines) + 1}.crypto_asset: character U+0007")
    ):
        load_input(EX_JSON, transactions_csv=src)


# -- numbers --------------------------------------------------------------------------


def _with_inline_transaction() -> dict:
    data = json.loads(EX_JSON.read_text(encoding="utf-8"))
    data["users"][0]["transactions"] = [read_transactions_csv(EX_CSV)[0]]
    return data


def test_large_amounts_build_instead_of_crashing():
    assert format_amount(10**30) == "1" + "0" * 30 + ".00"
    assert format_amount(Decimal("9" * 60 + ".995")) == "1" + "0" * 60 + ".00"
    assert format_units(Decimal("1" * 40 + ".1234567")) == "1" * 40 + ".123457"
    data = _with_inline_transaction()
    data["users"][0]["transactions"][0]["amount"] = 10**30
    assert b">1000000000000000000000000000000.00<" in to_xml(message_from_dict(data))


def test_implausibly_large_numbers_are_rejected():
    data = _with_inline_transaction()
    data["users"][0]["transactions"][0]["amount"] = "1e999999999"
    with pytest.raises(InputError, match=r"transactions\[0\]\.amount: .*100 integer digits"):
        message_from_dict(data)
    text = (EX / "dac8_de_2026.xml").read_text(encoding="utf-8")
    big = re.sub(r"(<Amount[^>]*>)[^<]*", r"\g<1>" + "1" * 101, text, count=1)
    with pytest.raises(ParseError, match=r"Amount: number has more than 100 integer digits"):
        parse_xml(big.encode())
    # an exponent is not xsd:decimal at all (0.3.2)
    text = re.sub(r"(<Amount[^>]*>)[^<]*", r"\g<1>1e999999999", text, count=1)
    with pytest.raises(ParseError, match=r"Amount: '1e999999999' is not an xsd:decimal"):
        parse_xml(text.encode())


# -- exit codes -----------------------------------------------------------------------


def test_unexpected_exception_is_exit_4_with_report_hint(monkeypatch, capsys):
    def boom(*_args, **_kwargs):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr("carfkit.cli.load_input", boom)
    monkeypatch.delenv("CARFKIT_DEBUG", raising=False)
    assert main(["build", str(EX_JSON), "-o", "-"]) == 4
    err = capsys.readouterr().err
    assert "internal error: RuntimeError: synthetic failure" in err
    assert "github.com/Xeltic69/carfkit/issues" in err
    monkeypatch.setenv("CARFKIT_DEBUG", "1")
    with pytest.raises(RuntimeError):
        main(["build", str(EX_JSON), "-o", "-"])


def test_help_lists_exit_code_4(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    assert "4 = internal" in capsys.readouterr().out
