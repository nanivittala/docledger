"""Core data models for the document-to-ledger pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class DocKind(str, Enum):
    EXPENSE = "expense"
    INCOME = "income"


class ReviewReason(str, Enum):
    LOW_CONFIDENCE = "low_confidence"
    MISSING_FIELDS = "missing_fields"
    CATEGORY_MISMATCH = "category_mismatch"
    UNREADABLE = "unreadable"
    DUPLICATE_CONTENT = "duplicate_content"


@dataclass
class Extraction:
    """Result of AI extraction from a single document."""
    vendor: str | None = None
    date_iso: str | None = None          # YYYY-MM-DD
    amount: float | None = None
    category_guess: str | None = None    # model's independent read of the category
    kind: DocKind = DocKind.EXPENSE
    confidence: float = 0.0              # 0.0 - 1.0
    notes: str = ""

    def missing_fields(self) -> list[str]:
        out = []
        if self.amount is None:
            out.append("amount")
        if not self.date_iso:
            out.append("date")
        return out


@dataclass
class EntityConfig:
    """One business entity: a rental property, the law office, the realtor business."""
    name: str                            # e.g. "Rental 1 - Park Ave"
    expense_categories: list[str]
    income_categories: list[str] = field(default_factory=lambda: ["Rental Income"])


CONFIDENCE_THRESHOLD = 0.75
