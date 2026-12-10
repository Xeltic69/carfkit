"""0.4.0: unknown keys are errors, input JSON Schema, CSV column checks."""

from __future__ import annotations

import copy
import json
import runpy
from pathlib import Path

import jsonschema
import pytest

from carfkit import input_schema, message_to_dict, parse_xml
from carfkit.cli import main
from carfkit.inputs import CSV_COLUMNS, InputError, message_from_dict, read_transactions_csv
from carfkit.parse import ParseError
from carfkit.schema import ensure_schema

ROOT = Path(__file__).resolve().parent.parent
EX_JSON = ROOT / "examples" / "dac8_de_2026.json"
EX_CSV = ROOT / "examples" / "dac8_de_2026_transactions.csv"
VEC = ROOT / "tests" / "vectors"


@pytest.fixture(scope="module")
def validator():
    s = input_schema()
    jsonschema.Draft202012Validator.check_schema(s)
    return jsonschema.Draft202012Validator(s)


def _example() -> dict:
    data = json.loads(EX_JSON.read_text(encoding="utf-8"))
    data["users"][0]["transactions"] = [
        {k: v for k, v in read_transactions_csv(EX_CSV)[0].items() if v and k != "user_ref"}
    ]
    return data


def _vector_dicts() -> list[tuple[str, dict]]:
    out = []
    for f in sorted(VEC.glob("*.xml")):
        try:
            out.append((f.name, message_to_dict(parse_xml(f))))
        except ParseError:
            continue
    return out


def test_committed_schema_matches_generator_and_xsd():
    """The file is generated from carfkit.inputs keys and the verified XSD code lists."""
    gen = runpy.run_path(str(ROOT / "scripts" / "make_input_schema.py"))
    expected = gen["render"](gen["build_schema"](ensure_schema()))
    committed = (ROOT / "src" / "carfkit" / "input.schema.json").read_text(encoding="utf-8")
    assert committed == expected, "run: python scripts/make_input_schema.py"


def test_example_and_vectors_are_schema_valid(validator):
    assert not list(validator.iter_errors(_example()))
    vectors = _vector_dicts()
    assert len(vectors) > 40
    invalid = set()
    for name, data in vectors:
        if list(validator.iter_errors(data)):
            invalid.add(name)
    # Only the vectors with codes outside the XSD code lists fail the schema.
    assert invalid == {"xsd_bad_country.xml", "xsd_bad_currency.xml"}


def test_to_json_output_carries_schema_url_and_rebuilds(tmp_path, capsys, validator):
    out = tmp_path / "m.json"
    assert main(["to-json", str(VEC / "valid_base_domestic.xml"), "-o", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["$schema"].startswith("https://raw.githubusercontent.com/Xeltic69/carfkit/v")
    assert data["$schema"].endswith("/src/carfkit/input.schema.json")
    assert not list(validator.iter_errors(data))
    xml = tmp_path / "m.xml"
    assert main(["build", str(out), "-o", str(xml), "--no-validate"]) == 0


def test_cli_input_schema(tmp_path, capsys):
    assert main(["input-schema"]) == 0
    assert json.loads(capsys.readouterr().out) == input_schema()
    target = tmp_path / "s.json"
    assert main(["input-schema", "-o", str(target)]) == 0
    assert json.loads(target.read_text(encoding="utf-8"))["$id"].endswith("input.schema.json")


TYPO_CASES = [
    (["message"], "contakt", "contact", r"\$\.message: unknown key\(s\) 'contakt' \(did you"),
    (["message"], "tset", True, r"\$\.message: unknown key"),
    (["rcasp"], "doc_ref_idd", "X", r"\$\.rcasp: unknown key\(s\) 'doc_ref_idd'"),
    (["rcasp", "entity"], "adress", {}, r"\$\.rcasp\.entity: unknown key.*'address'"),
    (["users", 0], "corr_docref_id", "X", r"\$\.users\[0\]: unknown key.*'corr_doc_ref_id'"),
    (["users", 0, "individual"], "birthplace", {}, r"individual: unknown key.*'birth_place'"),
    (["users", 0, "individual", "tin"], "issuedby", "DE", r"tin: unknown key.*'issued_by'"),
    (["users", 0, "transactions", 0], "transfer_typ", "CARF501", r"transactions\[0\]: unknown"),
    ([], "user", [], r"\$: unknown key\(s\) 'user' \(did you mean 'users'\?\)"),
]


@pytest.mark.parametrize(("path", "key", "value", "match"), TYPO_CASES)
def test_misspelt_keys_are_errors_in_reader_and_schema(path, key, value, match, validator):
    """Before 0.4.0 these keys were ignored: e.g. a misspelt corr_doc_ref_id silently
    produced a record without CorrDocRefId."""
    data = _example()
    node = data
    for p in path:
        node = node[p]
    node[key] = value
    with pytest.raises(InputError, match=match):
        message_from_dict(data)
    assert list(validator.iter_errors(data))


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda d: d["rcasp"]["entity"].update(names=["Other"]), "either 'name' or 'names'"),
        (lambda d: d["users"][0]["individual"].update(tins=["1"]), "either 'tin' or 'tins'"),
        (
            lambda d: d["users"][0].update(entity=d["rcasp"]["entity"]),
            "either 'individual' or 'entity'",
        ),
        (
            lambda d: d["users"][0]["individual"].update(first_name="X", last_name="Y"),
            "either 'names' or 'first_name'",
        ),
        (lambda d: d["message"].update(test="yes"), r"test: expected a boolean, got string"),
        (
            lambda d: d["users"][0]["transactions"][0].update(user_ref="u-luc"),
            r"user_ref: 'u-luc' does not match the user's ref 'u-anna'",
        ),
    ],
)
def test_ambiguous_input_is_an_error(mutate, match, validator):
    data = _example()
    mutate(data)
    with pytest.raises(InputError, match=match):
        message_from_dict(data)
    if "user_ref" not in match:  # a cross-field check JSON Schema cannot express
        assert list(validator.iter_errors(data))


def test_inline_user_ref_equal_to_ref_and_schema_key_are_accepted(validator):
    data = _example()
    data["users"][0]["transactions"][0]["user_ref"] = "u-anna"
    data["$schema"] = "https://example.invalid/schema.json"
    assert message_from_dict(data).bodies[0].users[0].transactions
    assert not list(validator.iter_errors(data))


def test_reader_and_schema_list_the_same_keys():
    s = input_schema()
    d = s["$defs"]
    assert set(s["properties"]) == {"$schema", "message", "rcasp", "users", "bodies"}
    assert tuple(d["transaction"]["properties"]) == CSV_COLUMNS
    for name in ("person", "organisation", "rcasp", "user", "address", "person_name", "body"):
        assert d[name]["additionalProperties"] is False


def _csv(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "tx.csv"
    p.write_text(text, encoding="utf-8")
    return p


HEADER = ",".join(CSV_COLUMNS)
ROW = "u-anna,Bitcoin,CryptoFiatOut,2,1000.00,EUR,0.02,CARF402,,"


def test_csv_misspelt_column_is_an_error(tmp_path):
    p = _csv(tmp_path, HEADER.replace("transfer_type", "transfer_typ") + "\n" + ROW + "\n")
    with pytest.raises(InputError, match=r"unknown CSV column\(s\) 'transfer_typ' \(did you"):
        read_transactions_csv(p)


def test_csv_row_with_surplus_fields_is_an_error(tmp_path):
    p = _csv(tmp_path, HEADER + "\n" + ROW + ",extra\n")
    with pytest.raises(InputError, match=r"line 2: more fields than the header"):
        read_transactions_csv(p)


def test_csv_unnamed_trailing_column_only_when_empty(tmp_path):
    assert read_transactions_csv(_csv(tmp_path, HEADER + ",\n" + ROW + ",\n"))[0]["amount"] == (
        "1000.00"
    )
    with pytest.raises(InputError, match=r"line 2: value in a column without a header"):
        read_transactions_csv(_csv(tmp_path, HEADER + ",\n" + ROW + ",x\n"))


def test_schema_rejects_wrong_codes_the_xsd_rejects(validator):
    data = copy.deepcopy(_example())
    data["rcasp"]["nexus"] = "CARF999"
    data["users"][0]["transactions"][0]["currency"] = "EURO"

    def leaves(e):
        yield e
        for c in e.context or ():
            yield from leaves(c)

    paths = {tuple(x.absolute_path) for e in validator.iter_errors(data) for x in leaves(e)}
    assert ("rcasp", "nexus") in paths
    assert ("users", 0, "transactions", 0, "currency") in paths
