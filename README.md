# docledger

AI-powered document-to-ledger automation. Drop invoices, receipts, and income
documents into category folders; an AI extraction pipeline reads each one and
logs it to the correct cell of the correct Excel ledger — with a review queue
and audit trail instead of silent guesses.

Built for multi-entity bookkeeping (rental properties, professional practices,
small businesses) where the output feeds tax preparation and must be trustworthy.

## How it works

```
<root>/<Entity>/<Year>/<Category>/dropped-file.pdf
                 │
                 ▼
   AI extraction (vendor, date, amount, category, confidence)
                 │
      ┌──────────┴──────────┐
      ▼                     ▼
  Detail sheet         Review Queue
  (append-only         (low confidence, missing fields,
   source of truth)     wrong tax year, category mismatch,
                        duplicate content)
      │
      ▼
  Summary sheets — live SUMIFS formulas, categories × months
```

Every workbook is per-entity, per-tax-year:

| Sheet | Purpose |
|---|---|
| `Detail` | Every logged transaction (date, vendor, category, amount, source file, confidence) |
| `Expense Summary` | Categories × Jan–Dec grid, live `SUMIFS` over Detail |
| `Income Summary` | Same, for income categories |
| `Review Queue` | Documents the pipeline refused to auto-log, with reasons |

Summary cells are Excel formulas, never Python-computed values — correct a
Detail row and everything recalculates.

## Reliability guarantees

Tax data can't tolerate silent failures, so the pipeline never guesses:

- **Confidence gating** — extractions below threshold go to the review queue
- **Field validation** — missing amount or date → review, never a blank cell
- **Tax-year check** — a 2025 invoice dropped in a 2026 folder → review
- **Category cross-check** — model's independent category read vs. the folder it
  was dropped in; strong disagreement → review
- **Content dedupe** — SHA-256 hashing catches the same invoice dropped twice
  under different filenames → flagged as potential double entry
- **Idempotent re-runs** — processed files are tracked; running the pipeline
  again never double-logs
- **Audit log** — every decision (logged or escalated, with reason) appended to
  a JSONL audit trail

## Annual reset

```python
from docledger import provision_year
provision_year(root, entities, 2027)
```

One call creates the full folder tree and blank ledgers for every entity for
the new tax year. Idempotent.

## Extraction

Production path uses the Anthropic API with vision (PDFs, photos of receipts,
scans) and a strict-JSON extraction prompt. The test suite runs against a
deterministic stub extractor, so all routing, ledger, and escalation logic is
covered without network access.

```python
from pathlib import Path
from docledger import ClaudeExtractor, EntityConfig, Pipeline

entities = [EntityConfig(
    name="Rental 1",
    expense_categories=["Utilities", "Insurance Premiums", "Repairs", "HOA Dues"],
    income_categories=["Rental Income"])]

Pipeline(Path("/path/to/synced/folders"), entities, ClaudeExtractor()).run()
```

Entity names, categories, and income/expense splits are pure configuration —
adding a property or a business is a config change, not a code change.

## Demo

```bash
pip install openpyxl anthropic
python demo.py
```

Provisions a 2026 structure for two entities, drops seven sample documents
(including a deliberately low-confidence one), and runs the pipeline:

```
logged: 6, reviewed: 1, skipped: 0
  -> review: Law Office/2026/Case Expenses/blurry_receipt.txt (low_confidence)
```

Two August utility bills land in the same Aug/Utilities summary cell via
SUMIFS; the blurry receipt lands in the review queue instead of the ledger.

## Tests

```bash
pip install pytest openpyxl
python -m pytest tests/ -q     # 10 passed
```

Covers healthy expense/income runs, low-confidence escalation, missing-field
escalation, wrong-tax-year escalation, duplicate detection, idempotent re-runs,
audit logging, provisioning, and formula integrity.

## Cloud storage

The pipeline watches a local directory tree, which works as-is against any
synced folder (OneDrive, Google Drive, Dropbox desktop clients). For
server-side operation, swap the directory scan for the provider's change API
(e.g. Microsoft Graph delta queries for OneDrive) — the extraction, ledger, and
escalation layers are unchanged.
