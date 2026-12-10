# Input layout for `carfkit build`

A JSON file describes the message header, the RCASP and the users. Transactions can
be given inline per user or in a separate CSV (`--transactions`). See
[`examples/dac8_de_2026.json`](../examples/dac8_de_2026.json) and
[`examples/dac8_de_2026_transactions.csv`](../examples/dac8_de_2026_transactions.csv).
Codes (countries, currencies, `CARF...`/`OECD...` values) are the XSD values; the
XSD validation after the build reports wrong codes.

## `message`

| key | required | notes |
|---|---|---|
| `transmitting_country` | yes | ISO 3166-1 alpha-2 |
| `receiving_country` | yes | ISO 3166-1 alpha-2 (domestic reports: see README assumptions) |
| `reporting_period` | yes | last day of the period, e.g. `2026-12-31` |
| `message_type_indic` | no | `CARF701` (default), `CARF702`, `CARF703` |
| `message_ref_id` | no | default: sending country + year + receiving country + random hex |
| `timestamp` | no | ISO date-time; default: now |
| `sending_entity_in`, `warning`, `contact` | no | strings |
| `test` | no | `true` = default DocTypeIndic `OECD11` instead of `OECD1` |

## `rcasp`

`entity` (organisation) **or** `individual` (person), plus `nexus` (`CARF901`-`CARF907`),
optional `other_nexus: {"nexus": "...", "res_country_code": "..."}`, and the DocSpec
keys below. Use `"rcasp": null` for an international nil report without CARFBody.

## `users[]`

`ref` (used by the CSV), `entity` or `individual`, optional `controlling_persons`
(`[{"types": ["CARF801"], "individual": {...}}]`, entities only), optional
`transactions` (same keys as the CSV columns), DocSpec keys.

## DocSpec keys (rcasp and each user)

`doc_type_indic` (default `OECD1`/`OECD11`), `doc_ref_id` (default: sending country +
year + random hex), `corr_doc_ref_id`.

## Parties

Organisation: `res_country_code` or `res_country_codes`, `tin` or `tins`, `name` or
`names`, `address` or `addresses`, optional `ins` (`{"value", "issued_by", "in_type"}`,
`in_type` = LEI/EIN/BRN/Other) and `iins`.

Person: `res_country_code(s)`, `tin(s)`, `names` (`[{"first_name", "last_name",
"middle_names", "titles", "name_type", ...}]`) or `first_name` + `last_name`,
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

Each row is one aggregated line. Rows with the same user, asset and category are
written into one `RelevantTransactions` element (the XSD allows one category per
element); different categories of the same asset become separate elements.
