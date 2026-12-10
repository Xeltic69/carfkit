# Input layout for `carfkit build`

A JSON file describes the message header, the RCASP and the users. Transactions can
be given inline per user or in a separate CSV (`--transactions`). See
[`examples/dac8_de_2026.json`](../examples/dac8_de_2026.json) and
[`examples/dac8_de_2026_transactions.csv`](../examples/dac8_de_2026_transactions.csv).
Codes (countries, currencies, `CARF...`/`OECD...` values) are the XSD values; the
XSD validation after the build reports wrong codes.

Every object accepts only the keys listed here: an unknown key is an error with a
"did you mean" hint, so a misspelt optional key (e.g. `corr_doc_ref_id`) cannot be
dropped silently. Giving both forms of a key (`tin` and `tins`, `name` and `names`,
`individual` and `entity`, `names` and `first_name`/`last_name`) is an error too.
The top-level `"$schema"` key is allowed and ignored; the matching JSON Schema is
[`src/carfkit/input.schema.json`](../src/carfkit/input.schema.json)
(`carfkit input-schema`, see [integrations.md](integrations.md)).

## `message`

| key | required | notes |
|---|---|---|
| `transmitting_country` | yes | ISO 3166-1 alpha-2 |
| `receiving_country` | yes | ISO 3166-1 alpha-2 (domestic reports: see README assumptions) |
| `reporting_period` | yes | last day of the period, e.g. `2026-12-31` |
| `message_type_indic` | no | `CARF701` (default), `CARF702`, `CARF703` |
| `message_ref_id` | no | default: sending country + year + receiving country + random hex |
| `timestamp` | no | xsd:dateTime, e.g. `2027-03-15T09:45:30`, `2027-03-15T09:45:30.5Z`, `2027-03-15T09:45:30+05:00`: written to `Timestamp` exactly as given (fraction digits and UTC offset kept). Other ISO forms Python accepts (e.g. a space instead of `T`) are written as `yyyy-MM-DDThh:mm:ss[.nnn]` plus the offset if one was given; default: now |
| `sending_entity_in`, `warning`, `contact` | no | strings |
| `version` | no | `version` attribute of `CARF_OECD`; default `"1.5"`, `null` = none |
| `test` | no | `true` = default DocTypeIndic `OECD11` instead of `OECD1` |

## `rcasp`

`entity` (organisation) **or** `individual` (person), plus `nexus` (`CARF901`-`CARF907`),
optional `other_nexus: {"nexus": "...", "res_country_code": "..."}`, and the DocSpec
keys below. Use `"rcasp": null` for an international nil report without CARFBody.

## `bodies[]` (several CARFBody elements)

Instead of top-level `rcasp` + `users`, a message with several CARFBody elements
uses `"bodies": [{"rcasp": {...}, "users": [...]}, ...]`. User `ref`s must then be
given explicitly and be unique across all bodies (the CSV `user_ref` refers to them).
`carfkit to-json` writes this form for XML files with more than one CARFBody.

## `users[]`

`ref` (used by the CSV; unique; default: the array index; an explicit `ref` takes precedence over another user's index default with the same text, so give every user an explicit `ref` when you mix both), `entity` or `individual`, optional `controlling_persons`
(`[{"types": ["CARF801"], "individual": {...}}]`, entities only), optional
`transactions` (same keys as the CSV columns; an inline `user_ref` is optional and
must equal the user's `ref`), DocSpec keys.

## DocSpec keys (rcasp and each user)

`doc_type_indic` (default `OECD1`/`OECD11`), `doc_ref_id` (default: sending country +
year + random hex), `corr_doc_ref_id`.

## Parties

Organisation: `res_country_code` or `res_country_codes`, `tin` or `tins`, `name` or
`names` (each a string, or `{"value", "name_type"}` for the `nameType` attribute
`OECD201`-`OECD208`), `address` or `addresses`, optional `ins` (`{"value", "issued_by", "in_type"}`,
`in_type` = LEI/EIN/BRN/Other) and `iins`.

Person: `res_country_code(s)`, `tin(s)`, `names` (`[{"first_name", "last_name",
"middle_names", "titles", "name_type", ...}]`) or `first_name` + `last_name`. The
free-text `xnlNameType` attributes go into `first_name_type`, `last_name_type`,
`name_prefix_type` and `middle_name_types` (a list parallel to `middle_names`,
`null` for no attribute);
`address(es)`, `birth_date`, optional `birth_place` (`{"city", "country_code"}` or
`former_country_name`), `iins`.

TIN: `"NOTIN"` (becomes `NOTIN` with `unknown="true"`), a plain string, or
`{"value", "issued_by", "unknown"}`.

Address: `country_code`, `city` (required), `street`, `building_identifier`,
`suite_identifier`, `floor_identifier`, `district_name`, `pob`, `post_code`,
`country_subentity`, `additional_address_info`, `legal_address_type` (`OECD301`-`OECD305`).

## Transactions CSV

| column | required | notes |
|---|---|---|
| `user_ref` | yes | `ref` of a user in the JSON |
| `crypto_asset` | yes | name of the Relevant Crypto-Asset (DTI-based name where feasible) |
| `category` | yes | `CryptoToCryptoIn`, `CryptoToCryptoOut`, `CryptoFiatIn`, `CryptoFiatOut`, `CryptoTransferIn`, `CryptoTransferOut`, `TransferWallet`, `RRPT` |
| `number_of_transactions` | yes except TransferWallet | integer |
| `amount` | yes | aggregate fair market value / amount paid or received, net of fees; rounded half-up to 2 decimals |
| `currency` | yes | ISO 4217 |
| `units` | yes | number of units; more than 6 decimals are rounded to 6 |
| `exchange_type` | no | `CARF401`-`CARF404` (exchange categories) |
| `transfer_type` | transfer categories | `CARF501`-`CARF509` (in), `CARF601`-`CARF606` (out) |
| `alt_valuation` | no | `CARF1001`-`CARF1004` (transfer categories, TransferWallet) |

Columns other than these are an error (with a "did you mean" hint for misspelt
headers); so is a row with more fields than the header. A header column without a
name (trailing comma) is allowed if its cells are empty.

Each row is one aggregated line. Rows with the same user, asset and category are
written into one `RelevantTransactions` element (the XSD allows one category per
element); different categories of the same asset become separate elements.

## From existing XML: `carfkit to-json`

`carfkit to-json file.xml -o file.json [--transactions tx.csv]` writes any CARF XML
message in this layout, with every DocSpec value and the MessageRefId filled in, so
`carfkit build file.json` reproduces the message. Amounts and units are written as
strings to keep every digit. Elements outside the layout (`Nationality`,
`CorrMessageRefId`, which the user guide says not to provide) are reported on stderr,
and so is anything else `parse_xml` drops (`note:` lines); `new-correction --json`
prints the same notes.
