"""carfkit: build and validate OECD CARF (EU DAC8) XML v1.5 files.

Not tax or legal advice. National authorities may add rules on top of the OECD schema.
"""

from .builder import to_xml
from .correction import new_correction
from .export import message_to_dict, write_transactions_csv
from .history import History, HistoryError
from .inputs import InputError, input_schema, load_input, message_from_dict
from .models import (
    RCASP,
    TIN,
    Address,
    BirthPlace,
    CARFBody,
    CARFMessage,
    ControllingPerson,
    CryptoUser,
    DocSpec,
    IdentificationNumber,
    MessageSpec,
    Organisation,
    OrganisationName,
    Person,
    PersonName,
    Transaction,
    new_doc_ref_id,
    new_message_ref_id,
)
from .parse import ParseError, from_element, parse_xml
from .validate import Report, validate

__version__ = "0.4.0"

__all__ = [
    "RCASP",
    "TIN",
    "Address",
    "BirthPlace",
    "CARFBody",
    "CARFMessage",
    "ControllingPerson",
    "CryptoUser",
    "DocSpec",
    "History",
    "HistoryError",
    "IdentificationNumber",
    "InputError",
    "MessageSpec",
    "Organisation",
    "OrganisationName",
    "ParseError",
    "Person",
    "PersonName",
    "Report",
    "Transaction",
    "__version__",
    "from_element",
    "input_schema",
    "load_input",
    "message_from_dict",
    "message_to_dict",
    "new_correction",
    "new_doc_ref_id",
    "new_message_ref_id",
    "parse_xml",
    "to_xml",
    "validate",
    "write_transactions_csv",
]
