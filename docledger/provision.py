"""Annual provisioning: one call creates the full folder tree + blank ledgers
for a new tax year across every entity. Run on January 1 (or scheduled)."""
from __future__ import annotations

from pathlib import Path

from . import ledger
from .models import EntityConfig


def provision_year(root: Path, entities: list[EntityConfig], year: int) -> list[Path]:
    """Create <root>/<entity>/<year>/<category>/ for every category of every
    entity, plus a blank ledger workbook. Idempotent: existing folders and
    workbooks are left untouched."""
    created = []
    for entity in entities:
        for cat in entity.expense_categories + entity.income_categories:
            d = Path(root) / entity.name / str(year) / cat
            d.mkdir(parents=True, exist_ok=True)
        wb = ledger.workbook_path(Path(root), entity, year)
        if not wb.exists():
            ledger.create_ledger(Path(root), entity, year)
            created.append(wb)
    return created
