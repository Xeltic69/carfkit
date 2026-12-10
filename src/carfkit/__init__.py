"""carfkit: build and validate OECD CARF (EU DAC8) XML v1.5 files.

Not tax or legal advice. National authorities may add rules on top of the OECD schema.
"""

from .builder import to_xml
from .correction import new_correction
from .history import History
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
    Person,
    PersonName,
    Transaction,
    new_doc_ref_id,
    new_message_ref_id,
)
from .validate import Report, validate

__version__ = "0.1.1"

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
    "IdentificationNumber",
    "MessageSpec",
    "Organisation",
    "Person",
    "PersonName",
    "Report",
    "Transaction",
    "__version__",
    "new_correction",
    "new_doc_ref_id",
    "new_message_ref_id",
    "to_xml",
    "validate",
]
