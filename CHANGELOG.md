# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer.

## [0.3.3] - 2026-12-10

### Fixed
- `carfkit schema install <file>` crashed with exit 4 ("internal error: BadZipFile")
  when the file is not a ZIP, e.g. the HTML error page a refused browser download
  saves. A byte-damage fuzzer found more crashes on damaged ZIPs (`zlib.error`,
  `EOFError`, `ValueError: negative seek value`). Every unreadable ZIP is now a
  `SchemaError` naming the file. ZIP members named like an XSD file but larger than
  4 MB are rejected before decompression, so a ZIP bomb cannot exhaust memory. The
  official files are well below 1 MB.
- `validate --prior` accepted a file that is not a CARF message (another XML root
  such as a CRS report, or a CARF root without `MessageSpec/MessageRefId`). The
  history then stayed empty, the cross-message rules checked nothing and the report
  said VALID (exit 0). This is now exit 2 with `prior message <file>: root element
  is ..., expected {urn:oecd:ties:carf:v1}CARF_OECD`. Entity references in a prior
  file are rejected the same way. A prior file that is not well-formed XML names
  the file too. Library: `History.from_files` raises the new `carfkit.HistoryError`.
- A directory passed where a file is expected (`build`, `--transactions`, ...) was
  reported as "file not found". It is now reported as "expected a file, got a
  directory".
- `to-json` on XML nested deeper than 256 levels printed only
  libxml2's "use XML_PARSE_HUGE option". The message now explains the limit.

### Changed
- `carfkit schema fetch` / `install` / `info` failures exit with code 3 ("CARF XSD not
  available"), as the exit-code table documents, instead of 1 (which means
  "validation errors").

### Added
- Property-based tests with Hypothesis (new dev dependency). They check that any
  edited JSON input either raises `InputError` or builds XML that `to-json` + `build`
  reproduces byte for byte with no notes, and that arbitrary bytes or element text
  never crash `validate` or `parse_xml`. A seeded fuzzer checks damaged and truncated
  ZIP files for `schema install`. There are 17 new tests (280 -> 297).

## [0.3.2] - 2026-12-10

### Fixed
- `parse_xml` / `to-json` truncated leaf text without a note: only the text before
  the first processing instruction or child element was read, so the schema-valid
  `<City>Ber<?keep x?>lin</City>` became `"Ber"`. Text around processing
  instructions is now kept (`"Berlin"`); a child element inside a text-only element
  (schema-invalid) is dropped with a note and the surrounding text is kept.
- `parse_xml`: attributes the XSD does not declare were dropped silently on most
  leaf elements (`AddressFix` parts, `MessageSpec`, `DocSpec`, `CryptoAsset`,
  `ResCountryCode`, ...); every element is now checked against the attributes
  `CARFXML_v1.5.xsd` declares for it, and the others are noted.
- `parse_xml`: an element in the wrong namespace (e.g. `stf:City`, or a CARF-namespace
  `DocRefId`) was accepted and rebuilt in the right one; it is now dropped with a note
  (a required one then gives the usual `missing ...` error). Only the `DocSpec`
  children are in the `stf` namespace (`oecdcarftypes_v5.0.xsd`).
- `parse_xml`: amounts and units outside the `xsd:decimal` lexical form (exponents
  such as `1.5E2` or `1e5000`, `1_000`, `NaN`) were accepted and normalised; they are
  now a `ParseError` with the XPath. `NumberofTransactions` and dates are checked
  against `xsd:integer` / `YYYY-MM-DD` the same way (`1_000`, `19850412` rejected).
- `carfkit new-correction --json` dropped content the model does not carry (e.g.
  `Nationality`) without a message; it now prints the same `note:` lines as `to-json`.
- `build` crashed with `decimal.InvalidOperation` on amounts or units with more than
  28 significant digits; they are now rounded with enough precision. Numbers with more
  than 100 integer digits are rejected as implausible (JSON/CSV input and XML).
- Hostile and malformed input never crashes: an unexpected exception is reported as
  exit code 4 ("internal error", with a link to the issue tracker; `CARFKIT_DEBUG=1`
  shows the traceback) instead of a traceback with exit 1. `new-correction` gives a
  clear error for a prior message with a non-CARF root, entity references, a missing
  `MessageSpec`/`DocSpec` or empty DocRefIds; history and prior files are parsed with
  the same no-entity/no-network settings as `validate`.
- JSON input in UTF-16/32 with a BOM (Windows PowerShell 5 `>`) or with a UTF-8 BOM is
  accepted; non-UTF-8 JSON/CSV names the byte and line; characters XML 1.0 cannot
  carry (NUL, other control characters, lone surrogates) are an input error with the
  field path or CSV row.

## [0.3.1] - 2026-12-10

### Fixed
- `to-json` -> `build` changed or rejected valid `Timestamp` values: JSON input
  parsed the timestamp with `datetime.fromisoformat` and rewrote it, so a
  fraction other than 3/6 digits (`.5`, `.1234567`, `.5Z`) failed on Python 3.10
  ("is not an ISO date-time", exit 2), and a UTC offset (`+05:00`, `Z`) was
  dropped without converting, which moved the instant. An `xsd:dateTime` value
  is now kept exactly as written (`carfkit.inputs.is_xsd_datetime`); other ISO
  forms Python accepts are still converted. Library change:
  `message_from_dict()` now returns such a timestamp as the string, as
  `parse_xml()` already did (`MessageSpec.timestamp: datetime | str`).
- Builder: an aware `datetime` timestamp keeps its UTC offset (`Z` or `+hh:mm`)
  instead of being written as local time without the offset.
- `parse_xml` / `to-json`: an entity reference (`&name;` declared in a DTD) is
  not expanded and its text was lost without a note; it is now a `ParseError`
  with the XPath (exit 2).
- `carfkit validate` / `validate()` crashed with `XMLSchemaValidateError`
  ("Internal error in XML Schema validation") on such a file; it is now an `XML`
  error finding with the XPath and line (exit 1, like malformed XML).
- `parse_xml` on schema-invalid input: extra copies of a maxOccurs=1 element and
  the second branch of the Individual/Entity choice are dropped with a note
  (XPath) instead of silently; an `Amount` without `currCode` is a `ParseError`
  at the XPath instead of a misleading JSON-path error in `build`.

### Documentation
- `docs/input-format.md`: timestamp forms, and that an explicit user `ref` takes
  precedence over another user's index default with the same text (behaviour
  unchanged since 0.3.0).

## [0.3.0] - 2026-12-10

### Added
- XML -> model parser: `carfkit.parse_xml()` / `from_element()` read any CARF XML
  v1.5 message into the `CARFMessage` model. Content the model does not carry
  (`Nationality`, `CorrMessageRefId`, unknown elements/attributes,
  `RelevantTransactions` without a category) is reported in a `notes` list with
  its XPath instead of being lost silently; missing required elements and
  unconvertible values raise `ParseError` with the XPath.
- `carfkit to-json file.xml -o file.json [--transactions tx.csv]` and
  `carfkit.message_to_dict()` / `write_transactions_csv()`: existing XML -> the
  editable JSON (+CSV) input layout; `carfkit build` reproduces the message.
- `carfkit new-correction --json`: write the correction as JSON to edit the
  corrected values, then `carfkit build` it (closes the "corrections only at XML
  level" limitation).
- Builder/models: `xnlNameType` of FirstName, MiddleName, NamePrefix and LastName
  (`PersonName.first_name_type`, `middle_name_types`, `name_prefix_type`,
  `last_name_type`) and `nameType` of organisation names (`OrganisationName`);
  both were defined in `CARFXML_v1.5.xsd` but could not be produced.
- JSON input: several CARFBody elements per message (`"bodies": [...]`), and
  `message.version`.

### Fixed
- JSON input: a timestamp ending in `Z` was rejected on Python 3.10.
- JSON input: duplicate explicit user `ref`s are an error (CSV rows went to the
  last user with that ref); `users` given with `"rcasp": null` are an error instead
  of being dropped silently.

## [0.2.1] - 2026-12-10

### Fixed
- SARIF `artifactLocation.uri` is now a percent-encoded URI reference, relative to
  the current directory (`file:` URI outside it) instead of a raw, possibly
  absolute Windows path; the `file=` of `--format github` is workspace-relative.
- A wrong-root document with the XSD enabled produced two findings for one cause
  (XSD "no matching global declaration" plus the root-element error); it is now one.
- Directory arguments: overlapping inputs are de-duplicated, `*.XML` is found on
  case-sensitive file systems, hidden directories (`.venv`, `.git`), `node_modules`,
  `venv` and `site-packages` are not searched, and `--prior` expands wildcards and
  directories too.
- `--json` combined with `--format` is now an argument error (exit 2) instead of
  silently overriding the format.
- Text, github and sarif output no longer crash with `UnicodeEncodeError` when stdout
  is not UTF-8 (e.g. cp1252 on Windows); unencodable characters are backslash-escaped.
  (Pre-existing since 0.1.0.)

### Documentation
- Note on GitHub's limit of displayed annotations per step/job and on path handling.

## [0.2.0] - 2026-12-10

### Added
- `carfkit validate --format {text,json,github,sarif}`: GitHub Actions annotations
  and SARIF 2.1.0 output (`--json` still works).
- `carfkit validate` accepts directories (all `*.xml` below) and wildcard patterns,
  also where the shell does not expand them (Windows, quoted CI patterns).
- GitHub Action (`action.yml`, composite) and pre-commit hook
  (`.pre-commit-hooks.yaml`); see `docs/integrations.md`.
- Seeded mutation-fuzz tests for the validator.

### Fixed
- `NaN`, `sNaN` and `Infinity` in `Amount`/`NumberofUnits`/`NumberofTransactions`
  made rules TRX-001, TRX-004 (and others) fail with `InvalidOperation`; the
  XSD still reports them, the business rules now skip non-finite values.
- A well-formed XML file whose root element is not `CARF_OECD` in the CARF
  namespace (HTML, other schemas) passed with `--no-xsd`; it is now an `XML` error.

## [0.1.1] - 2026-12-10

### Fixed
- `carfkit build` no longer crashes on wrong JSON types or structure (lxml
  TypeError, KeyError): input is type-checked and errors name the field path
  (e.g. `$.message.transmitting_country: expected a string, got number`) or the
  CSV line; exit code 2. Invalid JSON and non-numeric CSV amounts are reported too.
- `carfkit validate nofile.xml` (and missing `--prior`, build input or correction
  files, unparsable prior XML) print a clean error and exit 2 instead of a
  traceback with exit 1. Exit codes are documented (0 OK, 1 invalid, 2 usage/IO,
  3 schema unavailable).

### Changed
- MSG-001 (MessageRefId composition) and DOC-003 (DocRefId composition) are
  warnings in the default domestic context and stay errors with
  `--context exchange`, because the user guide states them for exchanges between
  tax administrations.

## [0.1.0] - 2026-12-10

### Added
- Typed models and XML builder for OECD CARF XML Schema v1.5 (CARF / EU DAC8).
- JSON + CSV input layout and `carfkit build`.
- Validation: official XSD (downloaded on first use, SHA-256 pinned) plus 42
  business rules with stable IDs, OECD status-message codes, user-guide
  references and XPath locations; human and JSON output.
- Cross-message checks with `--prior` (DocRefId/MessageRefId reuse, unknown or
  stale CorrDocRefId, resend, RCASP deletion).
- `carfkit new-correction` for corrections/deletions of earlier records.
- 57 golden test vectors with a manifest, realistic example report.
