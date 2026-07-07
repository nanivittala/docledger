"""Excel ledger management.

One workbook per entity per tax year. Layout:

- "Detail"          every logged transaction (source of truth, append-only)
- "Expense Summary" categories x months, live SUMIFS formulas over Detail
- "Income Summary"  same, for income categories
- "Review Queue"    documents the pipeline refused to auto-log, with reasons

Summary cells are Excel formulas (never Python-computed values), so the CPA can
correct a Detail row and every summary recalculates.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import DocKind, EntityConfig, Extraction

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DETAIL_HEADERS = ["Logged At", "Doc Date", "Month #", "Vendor", "Category",
                  "Kind", "Amount", "Source File", "Confidence", "Notes"]
REVIEW_HEADERS = ["Flagged At", "Source File", "Reason", "Vendor", "Doc Date",
                  "Amount", "Category Guess", "Notes", "Resolved?"]

HEADER_FONT = Font(name="Arial", bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", start_color="1F4E79")
BODY_FONT = Font(name="Arial")
CURRENCY_FMT = "$#,##0.00;($#,##0.00);-"


def workbook_path(root: Path, entity: EntityConfig, year: int) -> Path:
    return root / entity.name / str(year) / f"{entity.name} - {year} Ledger.xlsx"


def _style_header(ws, ncols: int) -> None:
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")


def _build_summary(ws, categories: list[str], kind: str) -> None:
    ws.cell(row=1, column=1, value="Category")
    for i, m in enumerate(MONTHS, start=2):
        ws.cell(row=1, column=i, value=m)
    ws.cell(row=1, column=14, value="Total ($)")
    _style_header(ws, 14)
    for r, cat in enumerate(categories, start=2):
        ws.cell(row=r, column=1, value=cat).font = BODY_FONT
        for m in range(1, 13):
            col = get_column_letter(m + 1)
            cell = ws.cell(row=r, column=m + 1)
            cell.value = (f'=SUMIFS(Detail!$G:$G,Detail!$E:$E,$A{r},'
                          f'Detail!$C:$C,{m},Detail!$F:$F,"{kind}")')
            cell.number_format = CURRENCY_FMT
            cell.font = BODY_FONT
        tot = ws.cell(row=r, column=14)
        tot.value = f"=SUM(B{r}:M{r})"
        tot.number_format = CURRENCY_FMT
        tot.font = Font(name="Arial", bold=True)
    last = len(categories) + 2
    ws.cell(row=last, column=1, value="TOTAL").font = Font(name="Arial", bold=True)
    for c in range(2, 15):
        col = get_column_letter(c)
        cell = ws.cell(row=last, column=c)
        cell.value = f"=SUM({col}2:{col}{last - 1})"
        cell.number_format = CURRENCY_FMT
        cell.font = Font(name="Arial", bold=True)
    ws.column_dimensions["A"].width = 26
    for c in range(2, 15):
        ws.column_dimensions[get_column_letter(c)].width = 12


def create_ledger(root: Path, entity: EntityConfig, year: int) -> Path:
    path = workbook_path(root, entity, year)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()

    detail = wb.active
    detail.title = "Detail"
    detail.append(DETAIL_HEADERS)
    _style_header(detail, len(DETAIL_HEADERS))
    widths = [19, 12, 8, 24, 22, 9, 12, 34, 11, 30]
    for i, w in enumerate(widths, start=1):
        detail.column_dimensions[get_column_letter(i)].width = w

    _build_summary(wb.create_sheet("Expense Summary"), entity.expense_categories, "expense")
    _build_summary(wb.create_sheet("Income Summary"), entity.income_categories, "income")

    review = wb.create_sheet("Review Queue")
    review.append(REVIEW_HEADERS)
    _style_header(review, len(REVIEW_HEADERS))
    for i, w in enumerate([19, 34, 20, 22, 12, 12, 20, 40, 10], start=1):
        review.column_dimensions[get_column_letter(i)].width = w

    wb.save(path)
    return path


def append_detail(path: Path, ext: Extraction, category: str, source_file: str) -> None:
    wb = load_workbook(path)
    ws = wb["Detail"]
    month_num = int(ext.date_iso[5:7]) if ext.date_iso else None
    row = [date.today().isoformat(), ext.date_iso, month_num, ext.vendor, category,
           ext.kind.value, ext.amount, source_file, ext.confidence, ext.notes]
    ws.append(row)
    r = ws.max_row
    ws.cell(row=r, column=7).number_format = CURRENCY_FMT
    for c in range(1, len(row) + 1):
        ws.cell(row=r, column=c).font = BODY_FONT
    wb.save(path)


def append_review(path: Path, ext: Extraction, reason: str,
                  source_file: str) -> None:
    wb = load_workbook(path)
    ws = wb["Review Queue"]
    ws.append([date.today().isoformat(), source_file, reason, ext.vendor,
               ext.date_iso, ext.amount, ext.category_guess, ext.notes, "No"])
    for c in range(1, 10):
        ws.cell(row=ws.max_row, column=c).font = BODY_FONT
    wb.save(path)
