"""Strict Pydantic output schemas.

Every extracted value is wrapped in ``ExtractedField`` so it carries its own
confidence, review status, evidence and issues. Models forbid unknown keys and
use strict typing, so the JSON written to disk (or sent downstream to an
underwriting system) is guaranteed to round-trip through these models.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Generic, Literal, TypeVar, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

T = TypeVar("T")

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, validate_assignment=True)


class DocType(str, Enum):
    PAN_CARD = "pan_card"
    AADHAAR_CARD = "aadhaar_card"
    SALARY_SLIP = "salary_slip"
    BANK_STATEMENT = "bank_statement"


class FieldStatus(str, Enum):
    AUTO_ACCEPTED = "auto_accepted"
    NEEDS_REVIEW = "needs_review"
    HUMAN_VERIFIED = "human_verified"
    HUMAN_CORRECTED = "human_corrected"


class Evidence(StrictModel):
    page: int = Field(ge=1)
    text: str
    ocr_confidence: Confidence


class ExtractedField(StrictModel, Generic[T]):
    value: T | None
    confidence: Confidence
    status: FieldStatus = FieldStatus.NEEDS_REVIEW
    evidence: Evidence | None = None
    issues: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _missing_means_zero_confidence(self):
        if self.value is None and self.confidence != 0.0 and self.status not in (
            FieldStatus.HUMAN_VERIFIED,
            FieldStatus.HUMAN_CORRECTED,
        ):
            raise ValueError("a missing value must have confidence 0.0")
        return self


# --- KYC ---------------------------------------------------------------------


class PanCard(StrictModel):
    doc_type: Literal[DocType.PAN_CARD] = DocType.PAN_CARD
    pan: ExtractedField[str]
    name: ExtractedField[str]
    father_name: ExtractedField[str]
    date_of_birth: ExtractedField[date]


class AadhaarCard(StrictModel):
    doc_type: Literal[DocType.AADHAAR_CARD] = DocType.AADHAAR_CARD
    # Stored masked (XXXX XXXX 1234); the full number is only used for the checksum.
    aadhaar_number_masked: ExtractedField[str]
    name: ExtractedField[str]
    date_of_birth: ExtractedField[date]
    gender: ExtractedField[Literal["MALE", "FEMALE", "TRANSGENDER"]]
    address: ExtractedField[str]


# --- Income ------------------------------------------------------------------


class SalarySlip(StrictModel):
    doc_type: Literal[DocType.SALARY_SLIP] = DocType.SALARY_SLIP
    employer_name: ExtractedField[str]
    employee_name: ExtractedField[str]
    employee_id: ExtractedField[str]
    employee_pan: ExtractedField[str]
    pay_period: ExtractedField[str]
    gross_earnings: ExtractedField[Decimal]
    total_deductions: ExtractedField[Decimal]
    net_pay: ExtractedField[Decimal]


class Transaction(StrictModel):
    date: date
    description: str
    debit: Decimal | None
    credit: Decimal | None
    balance: Decimal


class BankStatement(StrictModel):
    doc_type: Literal[DocType.BANK_STATEMENT] = DocType.BANK_STATEMENT
    bank_name: ExtractedField[str]
    account_holder: ExtractedField[str]
    account_number: ExtractedField[str]
    ifsc: ExtractedField[str]
    period_start: ExtractedField[date]
    period_end: ExtractedField[date]
    opening_balance: ExtractedField[Decimal]
    closing_balance: ExtractedField[Decimal]
    transactions: ExtractedField[list[Transaction]]


LoanDocument = Annotated[
    Union[PanCard, AadhaarCard, SalarySlip, BankStatement],
    Field(discriminator="doc_type"),
]


class DocumentStatus(str, Enum):
    AUTO_APPROVED = "auto_approved"
    PENDING_REVIEW = "pending_review"
    REVIEWED = "reviewed"


class ExtractionResult(StrictModel):
    document_id: str
    source_file: str
    ocr_backend: str
    page_count: int = Field(ge=1)
    review_threshold: Confidence
    document: LoanDocument
    overall_confidence: Confidence
    fields_needing_review: list[str]
    status: DocumentStatus
    processed_at: datetime

    def fields(self) -> dict[str, ExtractedField]:
        return {
            name: getattr(self.document, name)
            for name in type(self.document).model_fields
            if name != "doc_type"
        }
