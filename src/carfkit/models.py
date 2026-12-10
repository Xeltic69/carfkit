"""Typed models for a CARF XML v1.5 message.

Element names and code values follow the OECD "Crypto-Asset Reporting Framework XML
Schema - User Guide for Tax Administrations" (July 2025) and ``CARFXML_v1.5.xsd``.
Code lists (country, currency, enumerations) are enforced by the XSD; the models keep
them as plain strings so new code values do not need a library release.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Union

#: Implementation limit (not from the CARF schema, whose xsd:decimal amounts have no
#: totalDigits): numbers with more integer digits are rejected as implausible, so a
#: value such as ``1e999999999`` cannot make the builder write a huge string.
MAX_INTEGER_DIGITS = 100

NS_CARF = "urn:oecd:ties:carf:v1"
NS_STF = "urn:oecd:ties:carfstf:v5"
NS_ISO = "urn:oecd:ties:isocarftypes:v1"

#: Transaction categories = child element names of RelevantTransactions (XSD v1.5).
CATEGORIES = (
    "CryptoToCryptoIn",
    "CryptoToCryptoOut",
    "CryptoFiatIn",
    "CryptoFiatOut",
    "CryptoTransferIn",
    "CryptoTransferOut",
    "TransferWallet",
    "RRPT",
)
Category = Literal[
    "CryptoToCryptoIn",
    "CryptoToCryptoOut",
    "CryptoFiatIn",
    "CryptoFiatOut",
    "CryptoTransferIn",
    "CryptoTransferOut",
    "TransferWallet",
    "RRPT",
]

MESSAGE_TYPE_INDIC = {
    "CARF701": "new information",
    "CARF702": "corrections/deletions",
    "CARF703": "no data to report (nil)",
}
DOC_TYPE_INDIC = {
    "OECD0": "Resent Data",
    "OECD1": "New Data",
    "OECD2": "Corrected Data",
    "OECD3": "Deletion of Data",
    "OECD10": "Resent Test Data",
    "OECD11": "New Test Data",
    "OECD12": "Corrected Test Data",
    "OECD13": "Deletion of Test Data",
}
NEXUS = {
    "CARF901": "Tax Residence",
    "CARF902": "Incorporation",
    "CARF903": "Management",
    "CARF904": "Place of Business",
    "CARF905": "Branch",
    "CARF906": "Authorisation (EU, Regulation 2023/1114)",
    "CARF907": "Remote Services (EU, single registration)",
}
EXCHANGE_TYPE = {
    "CARF401": "Staking",
    "CARF402": "Crypto Loan",
    "CARF403": "Wrapping",
    "CARF404": "Collateral",
}
TRANSFER_IN_TYPE = {
    "CARF501": "Airdrop",
    "CARF502": "Staking income",
    "CARF503": "Mining income",
    "CARF504": "Crypto loan",
    "CARF505": "Transfer from another RCASP",
    "CARF506": "Sale of goods or services",
    "CARF507": "Collateral",
    "CARF508": "Other",
    "CARF509": "Unknown",
}
TRANSFER_OUT_TYPE = {
    "CARF601": "Transfer to another RCASP",
    "CARF602": "Crypto loan",
    "CARF603": "Purchase of goods or services",
    "CARF604": "Collateral",
    "CARF605": "Other",
    "CARF606": "Unknown",
}
ALT_VALUATION = {
    "CARF1001": "Book value",
    "CARF1002": "Third-party value",
    "CARF1003": "Recent RCASP valuation",
    "CARF1004": "Reasonable estimate by RCASP",
}
CTRLG_PERSON_TYPE = {f"CARF8{n:02d}": "" for n in range(1, 14)}


@dataclass
class TIN:
    """Tax identification number. Use ``TIN.notin()`` when no TIN was issued."""

    value: str
    issued_by: str | None = None
    unknown: bool | None = None

    @classmethod
    def notin(cls) -> TIN:
        return cls("NOTIN", None, True)


@dataclass
class IdentificationNumber:
    """``IN`` (organisations, with optional ``in_type``) or ``IIN`` (individual IN)."""

    value: str
    issued_by: str | None = None
    in_type: str | None = None  # LEI, EIN, BRN, Other (organisation IN only)


@dataclass
class Address:
    country_code: str
    city: str
    street: str | None = None
    building_identifier: str | None = None
    suite_identifier: str | None = None
    floor_identifier: str | None = None
    district_name: str | None = None
    pob: str | None = None
    post_code: str | None = None
    country_subentity: str | None = None
    additional_address_info: str | None = None
    legal_address_type: str | None = None  # OECD301..OECD305


@dataclass
class PersonName:
    first_name: str
    last_name: str
    middle_names: list[str] = field(default_factory=list)
    preceding_title: str | None = None
    titles: list[str] = field(default_factory=list)
    name_prefix: str | None = None
    generation_identifiers: list[str] = field(default_factory=list)
    suffixes: list[str] = field(default_factory=list)
    general_suffix: str | None = None
    name_type: str | None = None  # OECD201..OECD208
    #: Free-text ``xnlNameType`` attributes of FirstName, LastName and NamePrefix.
    first_name_type: str | None = None
    last_name_type: str | None = None
    name_prefix_type: str | None = None
    #: ``xnlNameType`` per MiddleName, parallel to ``middle_names`` (None = no attribute).
    middle_name_types: list[str | None] = field(default_factory=list)


@dataclass
class OrganisationName:
    """Organisation ``Name`` with its optional ``nameType`` (OECD201..OECD208)."""

    value: str
    name_type: str | None = None


@dataclass
class BirthPlace:
    city: str
    country_code: str | None = None
    former_country_name: str | None = None
    city_subentity: str | None = None


@dataclass
class Person:
    """PersonParty_Type: individual RCASP, individual user or controlling person."""

    res_country_codes: list[str]
    tins: list[TIN]
    names: list[PersonName]
    addresses: list[Address]
    birth_date: date
    birth_place: BirthPlace | None = None
    iins: list[IdentificationNumber] = field(default_factory=list)


@dataclass
class Organisation:
    """OrganisationParty_Type: entity RCASP or entity user."""

    res_country_codes: list[str]
    tins: list[TIN]
    names: list[str | OrganisationName]
    addresses: list[Address]
    ins: list[IdentificationNumber] = field(default_factory=list)
    iins: list[IdentificationNumber] = field(default_factory=list)


Party = Union[Person, Organisation]


@dataclass
class DocSpec:
    doc_type_indic: str
    doc_ref_id: str
    corr_doc_ref_id: str | None = None


@dataclass
class ControllingPerson:
    individual: Person
    types: list[str]  # CARF801..CARF813


@dataclass
class Transaction:
    """One aggregated line: a crypto-asset, a category and its totals for the period."""

    crypto_asset: str
    category: Category
    amount: Decimal
    currency: str
    units: Decimal
    number_of_transactions: int | None = None  # not used by TransferWallet
    exchange_type: str | None = None  # CARF401..404 (exchange categories)
    transfer_type: str | None = None  # CARF5xx (in) / CARF6xx (out)
    alt_valuation: str | None = None  # CARF1001..1004 (transfer categories)


@dataclass
class RCASP:
    party: Party
    doc_spec: DocSpec
    nexus: str | None = None
    other_nexus: tuple[str, str] | None = None  # (nexus code, ResCountryCode)


@dataclass
class CryptoUser:
    party: Party
    doc_spec: DocSpec
    transactions: list[Transaction] = field(default_factory=list)
    controlling_persons: list[ControllingPerson] = field(default_factory=list)


@dataclass
class CARFBody:
    rcasp: RCASP
    users: list[CryptoUser] = field(default_factory=list)


@dataclass
class MessageSpec:
    transmitting_country: str
    receiving_country: str
    message_ref_id: str
    message_type_indic: str
    reporting_period: date
    #: datetime, or the xsd:dateTime text written as is (kept by the parser/JSON input)
    timestamp: datetime | str
    sending_entity_in: str | None = None
    warning: str | None = None
    contact: str | None = None
    message_type: str = "CARF"


@dataclass
class CARFMessage:
    message_spec: MessageSpec
    bodies: list[CARFBody] = field(default_factory=list)
    version: str | None = "1.5"


def new_message_ref_id(sending: str, year: int, receiving: str, unique: str | None = None) -> str:
    """MessageRefId per user guide: sending country + year + receiving country + unique id."""
    return f"{sending}{year}{receiving}{unique or uuid.uuid4().hex}"


def new_doc_ref_id(sending: str, year: int, unique: str | None = None) -> str:
    """DocRefId per user guide: sending country + year + unique id."""
    return f"{sending}{year}{unique or uuid.uuid4().hex}"
