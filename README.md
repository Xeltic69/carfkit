# carfkit

[![CI](https://github.com/Xeltic69/carfkit/actions/workflows/ci.yml/badge.svg)](https://github.com/Xeltic69/carfkit/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xeltic69/carfkit?sort=semver)](https://github.com/Xeltic69/carfkit/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Language](https://img.shields.io/github/languages/top/Xeltic69/carfkit)
[![Last commit](https://img.shields.io/github/last-commit/Xeltic69/carfkit)](https://github.com/Xeltic69/carfkit/commits/main)

**Status: alpha (v0.4.0).** Python library and CLI to **build and validate OECD
Crypto-Asset Reporting Framework (CARF) XML files**, schema version 1.5. CARF is
the format that Reporting Crypto-Asset Service Providers (RCASPs: exchanges,
brokers, custodial wallet providers) use to report users and their crypto
transactions. In the EU the same rules apply as **DAC8** (Council Directive (EU)
2023/2226): reporting applies from 1 January 2026, first reports are due in 2027.
carfkit checks a file against the official OECD XSD *and* against 42 business rules
from the OECD user guides that the XSD cannot express, with stable rule IDs, the
matching OECD status-message error code and an XPath for every finding.

> **Not tax or legal advice.** carfkit is a technical helper. Whether, what and
> how you must report is decided by the law of your jurisdiction. National tax
> administrations can (and do) add their own rules, stricter schemas and
> transmission formats on top of the OECD schema. A file that passes carfkit can
> still be rejected by an authority.

## Why this exists / what exists already

CARF/DAC8 reporting starts now and every RCASP needs to produce this XML. When
this project started (December 2026) the open-source options were few and young:

- [zettacore-labs/carf-xml](https://github.com/zettacore-labs/carf-xml) - TypeScript
  builder + XSD validation + business rules (closest to this project).
- [kaushal-dabhi/carf-validator](https://github.com/kaushal-dabhi/carf-validator) - TypeScript validator.
- [hmrc/carf-reporting](https://github.com/hmrc/carf-reporting) - HMRC's own Scala
  service for the UK CARF upload (not a reusable library).
- [nav-gov-hu/DCC-API](https://github.com/nav-gov-hu/DCC-API) - Hungarian tax
  authority Java DTOs for the schema.
- Commercial tools (e.g. Regnology, Sovos) and the generic EU ITB validator.

There was no Python package. carfkit fills that gap for Python back offices,
data pipelines and tax tooling.

## Install

Python 3.10 or newer. Only dependency: `lxml`.

```bash
pip install git+https://github.com/Xeltic69/carfkit
carfkit schema fetch      # downloads + SHA-256-verifies the OECD XSD (once)
```

### About the XSD files

The OECD publishes the XSD as a ZIP on the
[CARF XML Schema (July 2025) support-materials page](https://www.oecd.org/en/publications/crypto-asset-reporting-framework-xml-schema-july-2025_6e60235b-en/support-materials.html).
The user guide is CC BY 4.0, but the XSD ZIP carries no licence statement, so
carfkit does **not** bundle it. `carfkit schema fetch` downloads it on first use:

1. from the official OECD ZIP URL (pinned SHA-256 of the ZIP and of each file);
2. if oecd.org refuses the request (it often answers HTTP 403 to non-browser
   clients), from byte-identical copies published by tax administrations
   (HMRC and Hungarian NAV on GitHub). These are accepted **only** if every file
   matches the pinned SHA-256 of the official ZIP content.

Offline or behind a proxy: download the ZIP in a browser and run
`carfkit schema install xml-schema-carf-v1.5.zip`. Files are stored in
`%LOCALAPPDATA%\carfkit\schemas\carf-v1.5` (Windows) or
`~/.cache/carfkit/schemas/carf-v1.5`; override with `CARFKIT_SCHEMA_DIR` or
`--schema-dir`.

| File | SHA-256 |
|---|---|
| `xml-schema-carf-v1.5.zip` | `e55d533f88551d41ceec4f4b84258c6ff45116603c37cff3c11581097aa1898b` |
| `CARFXML_v1.5.xsd` | `26d78b9dab464a8ceb80cf08359cfa180456e36f53c2f2cd2e32a6c86a2cc775` |
| `oecdcarftypes_v5.0.xsd` | `f7ca31e2128c935e1658bb76ddb609734485f778cc9dd16901b713cbe718b8ed` |
| `isocarftypes_v1.1.xsd` | `1651976fcbb237085ed4a78305ae8609e708de4db5cc5c219e39f6b31ec511d7` |

## Quickstart (CLI)

```bash
# build a report from the JSON + CSV input layout (validates the result)
carfkit build examples/dac8_de_2026.json \
    --transactions examples/dac8_de_2026_transactions.csv -o report.xml

# validate (human output; exit code 1 if there are errors, see "Exit codes")
carfkit validate report.xml
carfkit validate --json report.xml            # machine-readable
carfkit validate --strict report.xml          # warnings fail too
carfkit validate --context exchange file.xml  # CA-to-CA exchange rules
carfkit validate --env production file.xml    # reject OECD10-13 test codes

# existing XML -> editable JSON (+CSV) input layout, and back
carfkit to-json report.xml -o report.json [--transactions tx.csv]
carfkit build report.json -o same-report.xml

# correct or delete records of an earlier message
carfkit new-correction report.xml --doc-ref-id DE2026USER-0002 -o correction.xml
carfkit new-correction report.xml --doc-ref-id DE2026USER-0002 --json -o correction.json
#   ... edit the corrected values in correction.json, then:
carfkit build correction.json -o correction.xml
carfkit new-correction report.xml --doc-ref-id DE2026RCASP-0001 --delete -o delete.xml

# cross-message checks (DocRefId reuse, unknown/stale CorrDocRefId, resend, ...)
carfkit validate --prior report.xml correction.xml

carfkit rules            # list all rules with IDs and references
carfkit input-schema -o carfkit-input.schema.json   # JSON Schema of the build input

# whole folders and wildcards; output for CI
carfkit validate reports/                        # every *.xml below reports/
carfkit validate --format github reports/        # GitHub Actions annotations
carfkit validate --format sarif reports/ > carfkit.sarif   # SARIF 2.1.0 (code scanning)
```

CI and pre-commit: there is a GitHub Action (`uses: Xeltic69/carfkit@v0.4.0`) and a
pre-commit hook, see [docs/integrations.md](docs/integrations.md).

Editing the JSON input: `to-json` and `new-correction --json` write a `"$schema"`
key that points to carfkit's [JSON Schema](src/carfkit/input.schema.json) (draft
2020-12) for that release, so VS Code and JetBrains IDEs complete keys and flag wrong
codes while you type. The code lists in it (countries, currencies, `CARF...` and
`OECD...` codes) are the enumerations of the official XSD. A misspelt key is an error
in `carfkit build` too (`$.users[0]: unknown key(s) 'corr_docref_id' (did you mean
'corr_doc_ref_id'?)`), and so is an unknown CSV column.

Example output for HMRC's `valid-carf.xml` test file (GB -> US, schema-valid) in
the exchange context. In the default domestic context the same file is `VALID`
with the two identifier rules reported as 3 warnings, and PTY-009 does not run:

```
valid-carf.xml: INVALID (4 errors, 0 warnings)
  ERROR   MSG-001 [OECD 50008] /CARF_OECD/MessageSpec/MessageRefId (line 12)
          MessageRefId 'MSG-2024-0001' should start with 'GB2024US' followed by a unique identifier
  ERROR   DOC-003 [OECD 80001] /CARF_OECD/CARFBody/RCASP/DocSpec (line 35)
          DocRefId 'DOC-RCASP-001' should start with 'GB2024' followed by a unique id
  ERROR   DOC-003 [OECD 80001] /CARF_OECD/CARFBody/CryptoUsers/DocSpec (line 77)
          DocRefId 'DOC-USER-001' should start with 'GB2024' followed by a unique id
  ERROR   PTY-009 [OECD 60003] /CARF_OECD/CARFBody/CryptoUsers/UserID/Individual (line 43)
          no ResCountryCode equals ReceivingCountry 'US'
```

### Exit codes

| code | meaning |
|---|---|
| 0 | OK: file(s) valid (warnings allowed unless `--strict`); command succeeded |
| 1 | validation errors (or warnings with `--strict`); for `build`: the built file is invalid |
| 2 | usage, input or file errors: missing/unreadable file, malformed JSON/CSV, a `--prior` file that is not well-formed or not a CARF message (message names the file), wrong input types (message names the field path) |
| 3 | the CARF XSD is not available and could not be downloaded; also `schema fetch` / `install` / `info` failures (unreadable or oversized ZIP, SHA-256 mismatch, missing files) |
| 4 | internal error: a bug in carfkit (please report it; `CARFKIT_DEBUG=1` shows the traceback) |

## Library usage

```python
from datetime import date, datetime
from decimal import Decimal
import carfkit as ck

msg = ck.CARFMessage(
    ck.MessageSpec(
        "DE",
        "DE",
        ck.new_message_ref_id("DE", 2026, "DE"),
        "CARF701",
        date(2026, 12, 31),
        datetime.now(),
    ),
    [
        ck.CARFBody(
            ck.RCASP(
                ck.Organisation(
                    ["DE"], [ck.TIN("123", "DE")], ["Example GmbH"], [ck.Address("DE", "Berlin")]
                ),
                ck.DocSpec("OECD1", ck.new_doc_ref_id("DE", 2026)),
                nexus="CARF906",
            ),
            [
                ck.CryptoUser(
                    ck.Person(
                        ["DE"],
                        [ck.TIN("11111111111", "DE")],
                        [ck.PersonName("Anna", "Beispiel")],
                        [ck.Address("DE", "Bonn")],
                        date(1985, 4, 12),
                    ),
                    ck.DocSpec("OECD1", ck.new_doc_ref_id("DE", 2026)),
                    [
                        ck.Transaction(
                            "Bitcoin", "CryptoFiatIn", Decimal("1000"), "EUR", Decimal("0.02"), 3
                        )
                    ],
                )
            ],
        )
    ],
)
xml = ck.to_xml(msg)
report = ck.validate(xml)  # or ck.validate("file.xml", history=ck.History.from_files([...]))
print(report.ok, [f.to_dict() for f in report.findings])
```

Reading existing files: `ck.parse_xml("file.xml", notes)` returns the same
`CARFMessage` model (content outside the model, such as `Nationality`, is listed in
`notes`), and `ck.message_to_dict(msg)` gives the JSON input layout. The other
direction is `ck.message_from_dict(data)` / `ck.load_input("file.json",
transactions_csv=...)` (raises `ck.InputError` with the JSON path), and
`ck.input_schema()` returns the JSON Schema of that layout as a dict.

See [`examples/library_usage.py`](examples/library_usage.py) and the input layout in
[`docs/input-format.md`](docs/input-format.md).

## What is validated

1. **XSD** (`CARFXML_v1.5.xsd` + `oecdcarftypes_v5.0.xsd` + `isocarftypes_v1.1.xsd`)
   via lxml/libxml2. This covers structure, mandatory elements, enumerations and
   the ISO 3166 country and ISO 4217 currency code lists. Reported as rule `XSD`
   (OECD file error 50007).
2. **42 business rules** ([full list](docs/rules.md), or `carfkit rules`):
   - message: MessageRefId structure (50008) and reuse (50009), CARFBody/nil rules
     (80015), test vs production codes (50010/50011), CARF701 without users (60011);
   - corrections: DocRefId structure and uniqueness (80000/80001), CorrDocRefId
     present/absent (80004/80005), CorrMessageRefId (80006), resend OECD0
     (80008/80013/80014), MessageTypeIndic vs DocTypeIndic (80010), the permitted
     RCASP/CryptoUsers DocTypeIndic combinations table, RCASP deletion (80009),
     double correction (80011), unknown/stale CorrDocRefId (80002/80003),
     reporting period of corrected records (80012);
   - parties: NOTIN/unknown TIN rules (60008 and user guide II), TIN issuedBy,
     Nationality not allowed, birth date range (60007), individual RCASP birth
     date 1900-01-01 (60009), controlling persons only for entities (60002),
     residence vs Receiving/Transmitting country (60003-60005);
   - RCASP: Nexus present, OtherNexus country and strength (60006/60010);
   - amounts: non-negative (60001), exactly two decimals, units up to six
     decimals, plus three clearly marked `lint` warnings for aggregate sanity.

Rules that need earlier messages (marked "needs --prior") run only when you pass
`--prior` / `history=`. Data-sorting rules 60003/60004/60006 compare residence with
the ReceivingCountry and only make sense for competent-authority exchanges; they
run only with `--context exchange`. The MessageRefId/DocRefId composition rules
(MSG-001, DOC-003) are stated in the user guide for exchanges between tax
administrations; carfkit reports them as **errors** with `--context exchange` and as
**warnings** in the default domestic context.

### Identifier examples

For a message sent from `DE` to `FR` with reporting period `2026-12-31`,
carfkit expects `DE2026FR` followed by a suffix for `MessageRefId`, and
`DE2026` followed by a suffix for each `DocRefId`.

| Field | Passes the composition check | Fails the composition check | Rule |
| --- | --- | --- | --- |
| `MessageRefId` | `DE2026FRMSG1` | `DE2026DEMSG1` uses the wrong receiving country | `MSG-001` (50008) |
| `DocRefId` | `DE2026U1` | `FR2026U1` uses the receiving country in place of the sending country | `DOC-003` (80001) |

A prefix alone fails the same rule. A correctly formed ID must still be
unique where required. See the [rule catalogue](docs/rules.md) for the
separate reuse checks.

## Supported specifications

- OECD, *Crypto-Asset Reporting Framework XML Schema: User Guide for Tax
  Administrations*, July 2025, schema **v1.5**
  ([publication](https://www.oecd.org/en/publications/crypto-asset-reporting-framework-xml-schema-july-2025_6e60235b-en.html)).
- OECD, *CARF Status Message XML Schema: User Guide for Tax Administrations*,
  June 2025 - error codes used as `oecd_code`
  ([publication](https://www.oecd.org/en/publications/crypto-asset-reporting-framework-status-message-xml-schema_e528d7f5-en.html)).
- EU DAC8: see [docs/dac8.md](docs/dac8.md) for whether DAC8 uses this schema
  (short answer: yes, the OECD CARF XML v1.5 with EU-specific elements built into
  it; member states may add stricter national checks).

## Limitations and documented assumptions

- XML -> model parsing (`parse_xml`, `to-json`) covers every element and attribute
  of `CARFXML_v1.5.xsd` except `Nationality` and `CorrMessageRefId` (the user guide
  says not to provide them; they are dropped with a note) and `RelevantTransactions`
  without a category. In schema-invalid input, undeclared attributes, elements in the
  wrong namespace and child elements inside text-only elements are dropped with a
  note; numbers and dates outside the `xsd:decimal`/`xsd:integer`/`xsd:date` lexical
  forms (e.g. `1.5E2`) are an error. Processing instructions are ignored and the text
  around them is kept. Rebuilding writes amounts with two decimals, units with at
  most six, and merges `RelevantTransactions` of the same asset and category; it
  needs `MessageRefId`, `City` etc. present (schema-invalid files may not convert).
- National add-ons (e.g. France DGFiP's stricter XSD, Liechtenstein's
  additional specification, German BZSt transmission rules) are not implemented.
- TIN format/checksum validation (OECD 90000-90002, "reserved for future use") is
  not implemented.
- Domestic reporting: the user guide does not say which ReceivingCountry to use
  for RCASP -> own tax administration reports. carfkit's examples use the
  reporting jurisdiction for both Transmitting and ReceivingCountry; check your
  national guidance.
- `MessageRefId`/`DocRefId` structure (country + year [+ country] + unique id):
  error in the exchange context, warning in the domestic context, because the user
  guide states it for competent-authority exchanges and national authorities may
  define their own formats for RCASP reports.
- OtherNexus "equal or inferior" (60010) is implemented by comparing code numbers
  (CARF901 strongest ... CARF905); CARF906 is always allowed.
- In XSD v1.5 one `RelevantTransactions` element holds one CryptoAsset and **one**
  transaction category (an `xsd:choice`); the builder therefore emits one element
  per (asset, category). Amounts are rounded half-up to 2 decimals, units to at
  most 6 decimals.
- CARF has no message-level control totals; the "aggregate" checks are lint
  warnings (duplicate aggregates, zero count with non-zero amount, negative counts).
- No OECD sample XML files were published with the schema, so none are used.

## Tested against

- **Golden test vectors:** 57 XML files in [`tests/vectors`](tests/vectors) with a
  [`manifest.json`](tests/vectors/manifest.json) of options and expected rule IDs
  (at least one failing vector for every rule, plus valid messages, nil reports,
  a correction and an RCASP deletion). Reusable by other implementations.
- **Realistic report** ([`examples/dac8_de_2026.xml`](examples/dac8_de_2026.xml)):
  German EU-authorised CASP (Nexus CARF906), 4 users (3 individuals resident in
  DE / FR+BE / PT with NOTIN, 1 Dutch entity with 2 controlling persons), 4 crypto
  assets, all 8 transaction categories, exchange/transfer types, alternative
  valuation; built from JSON + an 18-line CSV into 18 RelevantTransactions
  elements (12.2 kB). Result: **XSD valid, 0 errors, 0 warnings**.
- **Third-party files:** the 18 CARF test XML files from HMRC's
  [carf-reporting](https://github.com/hmrc/carf-reporting) service (Apache-2.0,
  used locally, not redistributed). XSD results match their intent: 14 schema-valid,
  3 with schema errors (1, 1 and 150 errors), 1 malformed. Business rules then found
  issues in all 17 parseable files - mainly MessageRefId/DocRefId not following
  the user-guide structure (e.g. `MSG-2024-0001`, `DOC-USER-001`; MSG-001 17x,
  DOC-003), corrections without CorrDocRefId (DOC-005, 9x), missing Nexus
  (RCP-001, 14x) and mixed DocTypeIndic (DOC-008/009). An independent review
  confirmed these are genuine deviations from the OECD user guide (the files are
  synthetic parser fixtures, not real reports). Since v0.1.1 the identifier findings
  are warnings in the default domestic context and errors with `--context exchange`.
- **XML -> JSON -> XML round trip (v0.3.0, re-run for v0.3.2):** `to-json` + `build` reproduce the
  original message exactly (exclusive C14N, whitespace ignored) for 50 of the 57
  golden vectors, the realistic report, and all 15 parseable HMRC CARF test files
  (incl. the 10 MB file); the 7 other vectors differ only where intended (dropped
  `Nationality`/`CorrMessageRefId`, 2-decimal amounts, merged or split
  `RelevantTransactions`) or are not convertible (missing `City`); 2 HMRC files are
  not CARF XML and 1 lacks `MessageRefId` (clean error, exit 2).
- **Robustness:** seeded mutation fuzzing (deleted, duplicated, moved and
  re-typed elements, wrong attributes, `NaN`/`Infinity`/garbage text, run with and
  without XSD, both contexts, with and without `--prior`) is part of the test suite
  and asserts that no rule crashes. It found one bug (non-finite amounts such as
  `NaN` crashed TRX-001/TRX-004 and were reported only as a warning), fixed in 0.2.0.
  Since v0.3.3 property-based tests ([Hypothesis](https://hypothesis.readthedocs.io/))
  check that any JSON input that builds survives `to-json` + `build` byte for byte, and
  that arbitrary bytes or element text never crash `validate`/`to-json`; a byte-damage
  fuzzer over ZIP files found the `schema install` crashes fixed in 0.3.3.
- **Performance:** HMRC's 10.5 MB file (7,747 CryptoUsers records) validates in
  about 4.4 s (XSD + all rules) on a Windows laptop with Python 3.10.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e .[dev]   # Windows: .venv\Scripts\
carfkit schema fetch
ruff check . && ruff format --check . && pytest
python scripts/make_vectors.py   # regenerate the test vectors
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Licence: MIT. The OECD texts are
cited, not reproduced; OECD material is (c) OECD.
