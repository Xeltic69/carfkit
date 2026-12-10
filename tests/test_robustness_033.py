"""v0.3.3: property-based tests (Hypothesis) and hostile input for schema install / --prior.

Every command must end with a documented exit code and a message that names the
file; exit 4 ("internal error") or a traceback fails these tests.
"""

from __future__ import annotations

import copy
import io
import random
import zipfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from lxml import etree

from carfkit import History, HistoryError
from carfkit.builder import to_xml
from carfkit.cli import main
from carfkit.export import message_to_dict
from carfkit.inputs import InputError, load_input, message_from_dict
from carfkit.parse import ParseError, parse_xml
from carfkit.schema import FILE_SHA256, MAX_XSD_BYTES, SchemaError, install_from_path
from carfkit.validate import validate

VEC = Path(__file__).parent / "vectors"
EX = Path(__file__).parent.parent / "examples"
BASE_XML = VEC / "valid_base_domestic.xml"

PROPERTY = settings(
    max_examples=150, deadline=None, derandomize=True, suppress_health_check=list(HealthCheck)
)


def _run(capsys, argv: list[str]) -> tuple[int, str]:
    rc = main(argv)
    err = capsys.readouterr().err
    assert rc != 4, (argv, err)
    assert "Traceback" not in err
    return rc, err


# -- schema install: hostile ZIP files ----------------------------------------------------


def _zip(members: dict[str, bytes], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_schema_install_of_a_non_zip_file_is_exit_3_not_a_crash(tmp_path, capsys):
    src = tmp_path / "carf.zip"
    src.write_bytes(b"<html>403 Forbidden</html>")  # what a refused browser download looks like
    rc, err = _run(capsys, ["schema", "install", str(src), "--schema-dir", str(tmp_path / "s")])
    assert rc == 3
    assert str(src) in err and "not a readable ZIP file" in err


def test_schema_install_rejects_oversized_member_without_decompressing(tmp_path, capsys):
    src = tmp_path / "bomb.zip"
    src.write_bytes(_zip({"xsd/CARFXML_v1.5.xsd": b"\0" * (MAX_XSD_BYTES + 1)}))
    rc, err = _run(capsys, ["schema", "install", str(src), "--schema-dir", str(tmp_path / "s")])
    assert rc == 3 and "larger than any official CARF XSD file" in err
    assert not (tmp_path / "s").exists()


def test_schema_install_hash_mismatch_and_missing_files_are_exit_3(tmp_path, capsys):
    fake = tmp_path / "fake.zip"
    fake.write_bytes(_zip({name: b"<xs:schema/>" for name in FILE_SHA256}))
    rc, err = _run(capsys, ["schema", "install", str(fake), "--schema-dir", str(tmp_path / "s")])
    assert rc == 3 and "SHA-256 mismatch" in err and str(fake) in err
    empty = tmp_path / "empty"
    empty.mkdir()
    rc, err = _run(capsys, ["schema", "install", str(empty), "--schema-dir", str(tmp_path / "s")])
    assert rc == 3 and "not found" in err


def test_schema_info_without_files_is_exit_3(tmp_path, capsys):
    rc = main(["schema", "info", "--schema-dir", str(tmp_path / "none")])
    assert rc == 3
    assert "missing CARFXML_v1.5.xsd" in capsys.readouterr().out


@pytest.mark.parametrize("seed", [31, 32])
def test_fuzz_damaged_zip_only_raises_schema_error(seed, tmp_path):
    """Byte damage anywhere in a ZIP (headers, deflate stream, CRC) is a SchemaError."""
    rng = random.Random(seed)
    good = _zip({name: (name * 400).encode() for name in FILE_SHA256})
    for i in range(150):
        raw = bytearray(good)
        for _ in range(rng.randint(1, 6)):
            raw[rng.randrange(len(raw))] = rng.randrange(256)
        if rng.random() < 0.2:
            raw = raw[: rng.randrange(len(raw))]  # truncated download
        src = tmp_path / f"z{i}.zip"
        src.write_bytes(bytes(raw))
        with pytest.raises(SchemaError):
            install_from_path(src, tmp_path / "s")


# -- --prior: files that cannot serve as history -----------------------------------------


def _prior(tmp_path: Path, data: bytes) -> Path:
    path = tmp_path / "prior.xml"
    path.write_bytes(data)
    return path


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"<CRS_OECD xmlns='urn:oecd:ties:crs:v2'/>", "root element is {urn:oecd:ties:crs:v2}"),
        (b"<a/>", "root element is a, expected {urn:oecd:ties:carf:v1}CARF_OECD"),
        (b"\x00\x01binary", "not well-formed XML"),
        (b"", "not well-formed XML"),
        (
            b"\n<CARF_OECD xmlns='urn:oecd:ties:carf:v1'><MessageSpec/></CARF_OECD>",
            "MessageSpec/MessageRefId is missing or empty",
        ),
        (
            b"<!DOCTYPE CARF_OECD [<!ENTITY e 'x'>]>"
            b"<CARF_OECD xmlns='urn:oecd:ties:carf:v1'><MessageSpec>"
            b"<MessageRefId>&e;</MessageRefId></MessageSpec></CARF_OECD>",
            "entity reference &e;",
        ),
    ],
)
def test_unusable_prior_is_exit_2_naming_the_file(tmp_path, capsys, data, message):
    """A wrong history file used to give an empty history and a silent 'VALID'."""
    prior = _prior(tmp_path, data)
    rc, err = _run(capsys, ["validate", "--no-xsd", "--prior", str(prior), str(BASE_XML)])
    assert rc == 2
    assert f"prior message {prior}" in err and message in err
    with pytest.raises(HistoryError, match="prior message"):
        History.from_files([prior])


def test_directory_given_as_file_is_named_as_such(tmp_path, capsys):
    rc, err = _run(capsys, ["build", str(tmp_path), "-o", str(tmp_path / "o.xml")])
    assert rc == 2 and "expected a file, got a directory" in err


def test_excessive_nesting_explains_the_libxml2_limit(tmp_path, capsys):
    src = tmp_path / "deep.xml"
    src.write_bytes(b"<a>" * 300 + b"</a>" * 300)
    rc, err = _run(capsys, ["to-json", str(src), "-o", str(tmp_path / "o.json")])
    assert rc == 2 and "nested more than 256 levels deep" in err


# -- properties --------------------------------------------------------------------------

_BASE_DICT = message_to_dict(
    load_input(EX / "dac8_de_2026.json", transactions_csv=EX / "dac8_de_2026_transactions.csv")
)


def _leaves(obj, path=()):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from _leaves(value, (*path, key))
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            yield from _leaves(value, (*path, index))
    elif not isinstance(obj, bool):
        yield path


_LEAVES = list(_leaves(_BASE_DICT))
_VALUES = st.one_of(
    st.text(max_size=12),
    st.text(alphabet=" \t\n\r" + chr(0xA0) + chr(0x2028) + chr(0x85) + "x<&>\"'", max_size=8),
    st.decimals(allow_nan=False, allow_infinity=False).map(str),
    st.integers().map(str),
    st.dates().map(str),
    st.none(),
    st.sampled_from(["CARF401", "CARF501", "OECD202", "CARF901", "EUR", "DE", "2026-12-31Z"]),
)


@PROPERTY
@given(st.lists(st.tuples(st.sampled_from(_LEAVES), _VALUES), min_size=1, max_size=3))
def test_property_build_parse_export_is_a_fixed_point(edits):
    """Whatever JSON input builds, to-json + build of the result gives the same XML.

    Edited input either raises InputError (exit 2) or builds; the built XML parses back
    without notes and rebuilds byte for byte, so no field is lost or changed.
    """
    data = copy.deepcopy(_BASE_DICT)
    for path, value in edits:
        node = data
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
    try:
        message = message_from_dict(data)
    except InputError:
        return
    built = to_xml(message)
    notes: list[str] = []
    again = to_xml(message_from_dict(message_to_dict(parse_xml(built, notes))))
    assert notes == []
    assert again == built


@PROPERTY
@given(st.binary(max_size=300))
def test_property_arbitrary_bytes_never_crash_validate_or_parse(data):
    report = validate(data, xsd=False)
    assert report.findings and not report.ok
    try:
        parse_xml(data)
    except (etree.XMLSyntaxError, ParseError):
        pass


_ELEMENT_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
    max_size=20,
)


@PROPERTY
@given(st.integers(min_value=0, max_value=10_000), _ELEMENT_TEXT)
def test_property_any_leaf_text_gives_a_finding_or_parse_error_never_a_crash(index, text):
    """Replace the text of one element of a valid message with arbitrary characters."""
    root = etree.parse(str(BASE_XML)).getroot()
    elements = [e for e in root.iter() if isinstance(e.tag, str)]
    element = elements[index % len(elements)]
    try:
        element.text = text
    except ValueError:  # characters XML 1.0 cannot carry; lxml refuses them
        return
    data = etree.tostring(root)
    validate(data, xsd=False)
    try:
        message = parse_xml(data)
    except ParseError:
        return
    to_xml(message)
