"""Document extraction.

Two implementations of the same interface:

- ClaudeExtractor: production path. Sends the document (PDF/image/text) to the
  Anthropic API with a strict-JSON prompt and parses the structured result.
- StubExtractor: deterministic parser for plain-text sample invoices, used by
  the test suite so the pipeline is fully testable without network access.

The pipeline only depends on the `extract(path) -> Extraction` interface, so the
production and test paths exercise identical routing/ledger/review logic.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Protocol

from .models import DocKind, Extraction

EXTRACTION_PROMPT = """You are an accounting document extraction engine.
Extract from the attached document and respond ONLY with JSON, no markdown fences:
{
  "vendor": string or null,
  "date_iso": "YYYY-MM-DD" or null (the invoice/receipt/service date),
  "amount": number or null (total amount due/paid),
  "category_guess": string or null (e.g. "Utilities", "Insurance Premiums", "Repairs", "HOA Dues", "Case Expenses", "Continuing Education", "Rental Income", "Commission Income"),
  "kind": "expense" or "income",
  "confidence": number 0.0-1.0 (your confidence that vendor, date and amount are all correct),
  "notes": string (anything ambiguous: multiple amounts, unclear date, poor scan quality)
}
If the document is unreadable or not a financial document, set confidence to 0.0."""

MEDIA_TYPES = {".pdf": "application/pdf", ".png": "image/png",
               ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


class Extractor(Protocol):
    def extract(self, path: Path) -> Extraction: ...


class ClaudeExtractor:
    """Production extractor using the Anthropic API (vision for images/PDFs)."""

    def __init__(self, model: str = "claude-sonnet-4-6"):
        import anthropic
        self.client = anthropic.Anthropic()
        self.model = model

    def extract(self, path: Path) -> Extraction:
        suffix = path.suffix.lower()
        if suffix in MEDIA_TYPES:
            data = base64.standard_b64encode(path.read_bytes()).decode()
            block_type = "document" if suffix == ".pdf" else "image"
            content = [
                {"type": block_type,
                 "source": {"type": "base64", "media_type": MEDIA_TYPES[suffix], "data": data}},
                {"type": "text", "text": EXTRACTION_PROMPT},
            ]
        else:
            content = [{"type": "text",
                        "text": f"{EXTRACTION_PROMPT}\n\nDOCUMENT:\n{path.read_text(errors='replace')}"}]

        resp = self.client.messages.create(
            model=self.model, max_tokens=1000,
            messages=[{"role": "user", "content": content}])
        raw = "".join(b.text for b in resp.content if b.type == "text")
        try:
            d = json.loads(re.sub(r"```(json)?", "", raw).strip())
        except json.JSONDecodeError:
            return Extraction(confidence=0.0, notes=f"Model returned non-JSON: {raw[:200]}")
        return Extraction(
            vendor=d.get("vendor"), date_iso=d.get("date_iso"),
            amount=float(d["amount"]) if d.get("amount") is not None else None,
            category_guess=d.get("category_guess"),
            kind=DocKind(d.get("kind", "expense")),
            confidence=float(d.get("confidence", 0.0)),
            notes=d.get("notes", ""))


class StubExtractor:
    """Deterministic extractor for plain-text sample documents (test suite)."""

    FIELDS = {
        "vendor": re.compile(r"^VENDOR:\s*(.+)$", re.M),
        "date": re.compile(r"^DATE:\s*(\d{4}-\d{2}-\d{2})$", re.M),
        "amount": re.compile(r"^AMOUNT:\s*\$?([\d,]+\.?\d*)$", re.M),
        "category": re.compile(r"^CATEGORY:\s*(.+)$", re.M),
        "kind": re.compile(r"^KIND:\s*(expense|income)$", re.M),
        "confidence": re.compile(r"^CONFIDENCE:\s*([\d.]+)$", re.M),
    }

    def extract(self, path: Path) -> Extraction:
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            return Extraction(confidence=0.0, notes="unreadable file")
        get = lambda k: (m.group(1).strip() if (m := self.FIELDS[k].search(text)) else None)
        amount = get("amount")
        conf = get("confidence")
        return Extraction(
            vendor=get("vendor"), date_iso=get("date"),
            amount=float(amount.replace(",", "")) if amount else None,
            category_guess=get("category"),
            kind=DocKind(get("kind") or "expense"),
            confidence=float(conf) if conf else (0.95 if amount and get("date") else 0.3),
            notes="")
