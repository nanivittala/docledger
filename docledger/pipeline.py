"""Folder-watching pipeline.

Folder convention (mirrors the client's OneDrive layout):

    <root>/<Entity Name>/<Year>/<Category>/dropped-file.pdf

For each new file: extract -> validate -> either log to the entity/year ledger's
Detail sheet, or escalate to the Review Queue. Never guess, never drop silently.

State (processed-file hashes) lives in <root>/.docledger_state.json so re-runs
are idempotent and duplicate drops are caught even under different filenames.
Every decision is appended to <root>/.docledger_audit.jsonl.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import ledger
from .extractor import Extractor
from .models import CONFIDENCE_THRESHOLD, DocKind, EntityConfig, Extraction, ReviewReason

IGNORED = {".docledger_state.json", ".docledger_audit.jsonl", "desktop.ini", "Thumbs.db"}


@dataclass
class RunResult:
    logged: list[str]
    reviewed: list[tuple[str, str]]   # (file, reason)
    skipped: list[str]                # already processed


class Pipeline:
    def __init__(self, root: Path, entities: list[EntityConfig], extractor: Extractor):
        self.root = Path(root)
        self.entities = {e.name: e for e in entities}
        self.extractor = extractor
        self.state_path = self.root / ".docledger_state.json"
        self.audit_path = self.root / ".docledger_audit.jsonl"
        self.state = (json.loads(self.state_path.read_text())
                      if self.state_path.exists() else {"hashes": {}, "paths": []})

    # -- audit ---------------------------------------------------------------
    def _audit(self, event: str, **kw) -> None:
        rec = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **kw}
        with self.audit_path.open("a") as f:
            f.write(json.dumps(rec) + "\n")

    def _save_state(self) -> None:
        self.state_path.write_text(json.dumps(self.state, indent=1))

    # -- routing -------------------------------------------------------------
    def _classify(self, ext: Extraction, entity: EntityConfig,
                  folder_category: str, year: int) -> tuple[str | None, str | None]:
        """Return (category, None) to log, or (None, reason) to review."""
        if ext.confidence < CONFIDENCE_THRESHOLD:
            return None, ReviewReason.LOW_CONFIDENCE.value
        if ext.missing_fields():
            return None, ReviewReason.MISSING_FIELDS.value + ":" + ",".join(ext.missing_fields())
        if ext.date_iso and int(ext.date_iso[:4]) != year:
            return None, ReviewReason.CATEGORY_MISMATCH.value + ":wrong_tax_year"
        valid = (entity.income_categories if ext.kind == DocKind.INCOME
                 else entity.expense_categories)
        if folder_category not in valid:
            return None, ReviewReason.CATEGORY_MISMATCH.value + ":unknown_folder"
        # Model disagrees strongly with the folder it was dropped in -> human check
        if (ext.category_guess and ext.category_guess.lower() != folder_category.lower()
                and ext.confidence < 0.9):
            return None, ReviewReason.CATEGORY_MISMATCH.value + ":model_disagrees"
        return folder_category, None

    # -- main entry ----------------------------------------------------------
    def run(self) -> RunResult:
        result = RunResult([], [], [])
        for entity_dir in sorted(p for p in self.root.iterdir() if p.is_dir()):
            entity = self.entities.get(entity_dir.name)
            if not entity:
                continue
            for year_dir in sorted(p for p in entity_dir.iterdir()
                                   if p.is_dir() and p.name.isdigit()):
                year = int(year_dir.name)
                wb_path = ledger.workbook_path(self.root, entity, year)
                if not wb_path.exists():
                    ledger.create_ledger(self.root, entity, year)
                for cat_dir in sorted(p for p in year_dir.iterdir() if p.is_dir()):
                    for doc in sorted(p for p in cat_dir.iterdir()
                                      if p.is_file() and p.name not in IGNORED
                                      and not p.name.endswith(".xlsx")):
                        self._process(doc, entity, cat_dir.name, year, wb_path, result)
        self._save_state()
        return result

    def _process(self, doc: Path, entity: EntityConfig, folder_category: str,
                 year: int, wb_path: Path, result: RunResult) -> None:
        rel = str(doc.relative_to(self.root))
        if rel in self.state["paths"]:
            result.skipped.append(rel)
            return
        digest = hashlib.sha256(doc.read_bytes()).hexdigest()

        if digest in self.state["hashes"]:
            ext = Extraction(notes=f"identical to {self.state['hashes'][digest]}")
            ledger.append_review(wb_path, ext, ReviewReason.DUPLICATE_CONTENT.value, rel)
            self._audit("review", file=rel, reason=ReviewReason.DUPLICATE_CONTENT.value,
                        duplicate_of=self.state["hashes"][digest])
            result.reviewed.append((rel, ReviewReason.DUPLICATE_CONTENT.value))
            self.state["paths"].append(rel)
            return

        try:
            ext = self.extractor.extract(doc)
        except Exception as e:  # extraction crash still gets escalated, never dropped
            ext = Extraction(confidence=0.0, notes=f"extractor error: {e}")

        category, reason = self._classify(ext, entity, folder_category, year)
        if reason:
            ledger.append_review(wb_path, ext, reason, rel)
            self._audit("review", file=rel, reason=reason, confidence=ext.confidence)
            result.reviewed.append((rel, reason))
        else:
            ledger.append_detail(wb_path, ext, category, rel)
            self._audit("logged", file=rel, entity=entity.name, year=year,
                        category=category, amount=ext.amount, vendor=ext.vendor,
                        doc_date=ext.date_iso, confidence=ext.confidence)
            result.logged.append(rel)

        self.state["paths"].append(rel)
        self.state["hashes"][digest] = rel
