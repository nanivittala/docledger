import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from docledger import EntityConfig, Pipeline, StubExtractor, provision_year

RENTAL1 = EntityConfig(
    name="Rental 1 - Park Ave",
    expense_categories=["Utilities", "Insurance Premiums", "Repairs", "HOA Dues"],
    income_categories=["Rental Income"])
LAW = EntityConfig(
    name="Law Office",
    expense_categories=["Case Expenses", "Continuing Education", "Office Supplies"],
    income_categories=["Legal Fees"])
REALTOR = EntityConfig(
    name="Realtor - Park City",
    expense_categories=["Marketing", "MLS Dues", "Travel"],
    income_categories=["Commission Income"])
ENTITIES = [RENTAL1, LAW, REALTOR]


def doc(path: Path, vendor, date, amount, category, kind="expense", confidence=None):
    lines = [f"VENDOR: {vendor}", f"DATE: {date}", f"AMOUNT: ${amount}",
             f"CATEGORY: {category}", f"KIND: {kind}"]
    if confidence is not None:
        lines.append(f"CONFIDENCE: {confidence}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))


@pytest.fixture
def root(tmp_path):
    provision_year(tmp_path, ENTITIES, 2026)
    return tmp_path


def run(root):
    return Pipeline(root, ENTITIES, StubExtractor()).run()


def test_provision_creates_full_structure(root):
    for e in ENTITIES:
        for cat in e.expense_categories + e.income_categories:
            assert (root / e.name / "2026" / cat).is_dir()
        wb_path = root / e.name / "2026" / f"{e.name} - 2026 Ledger.xlsx"
        assert wb_path.exists()
        wb = load_workbook(wb_path)
        assert set(wb.sheetnames) == {"Detail", "Expense Summary",
                                      "Income Summary", "Review Queue"}
    # idempotent: second call creates nothing new
    assert provision_year(root, ENTITIES, 2026) == []


def test_healthy_expense_logged_to_detail(root):
    doc(root / RENTAL1.name / "2026" / "Utilities" / "aug_electric.txt",
        "Rocky Mtn Power", "2026-08-14", "212.47", "Utilities")
    res = run(root)
    assert len(res.logged) == 1 and not res.reviewed
    ws = load_workbook(root / RENTAL1.name / "2026" /
                       f"{RENTAL1.name} - 2026 Ledger.xlsx")["Detail"]
    row = list(ws.iter_rows(min_row=2, values_only=True))[0]
    assert row[1] == "2026-08-14" and row[2] == 8
    assert row[3] == "Rocky Mtn Power" and row[4] == "Utilities"
    assert row[6] == 212.47


def test_income_doc_routes_to_income_kind(root):
    doc(root / REALTOR.name / "2026" / "Commission Income" / "closing.txt",
        "Summit Title Co", "2026-03-02", "9,500.00", "Commission Income", kind="income")
    res = run(root)
    assert len(res.logged) == 1
    ws = load_workbook(root / REALTOR.name / "2026" /
                       f"{REALTOR.name} - 2026 Ledger.xlsx")["Detail"]
    assert list(ws.iter_rows(min_row=2, values_only=True))[0][5] == "income"


def test_low_confidence_escalates_to_review(root):
    doc(root / LAW.name / "2026" / "Case Expenses" / "blurry_receipt.txt",
        "Unknown", "2026-05-01", "44.00", "Case Expenses", confidence="0.4")
    res = run(root)
    assert not res.logged
    assert res.reviewed[0][1] == "low_confidence"
    ws = load_workbook(root / LAW.name / "2026" /
                       f"{LAW.name} - 2026 Ledger.xlsx")["Review Queue"]
    assert ws.max_row == 2  # header + one flagged row


def test_missing_amount_escalates(root):
    p = root / RENTAL1.name / "2026" / "Repairs" / "no_amount.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("VENDOR: Bob's Plumbing\nDATE: 2026-06-10\nCATEGORY: Repairs\nKIND: expense\nCONFIDENCE: 0.9")
    res = run(root)
    assert not res.logged and "missing_fields" in res.reviewed[0][1]


def test_wrong_tax_year_escalates(root):
    doc(root / RENTAL1.name / "2026" / "HOA Dues" / "old_bill.txt",
        "Park Ave HOA", "2025-12-01", "300.00", "HOA Dues")
    res = run(root)
    assert not res.logged and "wrong_tax_year" in res.reviewed[0][1]


def test_duplicate_content_flagged_not_double_logged(root):
    a = root / RENTAL1.name / "2026" / "Utilities" / "electric.txt"
    b = root / RENTAL1.name / "2026" / "Utilities" / "electric_copy.txt"
    doc(a, "Rocky Mtn Power", "2026-08-14", "212.47", "Utilities")
    res1 = run(root)
    assert len(res1.logged) == 1
    b.write_text(a.read_text())
    res2 = run(root)
    assert not res2.logged and res2.reviewed[0][1] == "duplicate_content"
    ws = load_workbook(root / RENTAL1.name / "2026" /
                       f"{RENTAL1.name} - 2026 Ledger.xlsx")["Detail"]
    assert ws.max_row == 2  # still only one logged transaction


def test_rerun_is_idempotent(root):
    doc(root / LAW.name / "2026" / "Continuing Education" / "cle.txt",
        "Utah State Bar", "2026-02-20", "150.00", "Continuing Education")
    assert len(run(root).logged) == 1
    res2 = run(root)
    assert not res2.logged and len(res2.skipped) == 1


def test_audit_log_records_every_decision(root):
    doc(root / LAW.name / "2026" / "Case Expenses" / "filing_fee.txt",
        "4th District Court", "2026-04-11", "375.00", "Case Expenses")
    doc(root / LAW.name / "2026" / "Case Expenses" / "bad.txt",
        "X", "2026-04-12", "1.00", "Case Expenses", confidence="0.1")
    run(root)
    events = [json.loads(l) for l in
              (root / ".docledger_audit.jsonl").read_text().splitlines()]
    assert {e["event"] for e in events} == {"logged", "review"}


def test_summary_uses_live_formulas(root):
    wb = load_workbook(root / RENTAL1.name / "2026" /
                       f"{RENTAL1.name} - 2026 Ledger.xlsx")
    ws = wb["Expense Summary"]
    aug_utilities = ws.cell(row=2, column=9).value  # Utilities row, Aug col
    assert aug_utilities.startswith("=SUMIFS(Detail!")
    assert ws.cell(row=2, column=14).value == "=SUM(B2:M2)"
