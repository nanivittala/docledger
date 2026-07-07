"""Demo: provision 2026, drop sample documents, run the pipeline."""
from pathlib import Path

from docledger import EntityConfig, Pipeline, StubExtractor, provision_year

ROOT = Path("demo_onedrive")

RENTAL1 = EntityConfig("Rental 1 - Park Ave",
                       ["Utilities", "Insurance Premiums", "Repairs", "HOA Dues"],
                       ["Rental Income"])
LAW = EntityConfig("Law Office",
                   ["Case Expenses", "Continuing Education", "Office Supplies"],
                   ["Legal Fees"])
ENTITIES = [RENTAL1, LAW]

DOCS = [
    (RENTAL1, "Utilities", "aug_electric.txt",
     "VENDOR: Rocky Mountain Power\nDATE: 2026-08-14\nAMOUNT: $212.47\nCATEGORY: Utilities\nKIND: expense"),
    (RENTAL1, "Utilities", "aug_water.txt",
     "VENDOR: Park City Water\nDATE: 2026-08-20\nAMOUNT: $88.10\nCATEGORY: Utilities\nKIND: expense"),
    (RENTAL1, "HOA Dues", "q3_hoa.txt",
     "VENDOR: Park Ave HOA\nDATE: 2026-07-01\nAMOUNT: $450.00\nCATEGORY: HOA Dues\nKIND: expense"),
    (RENTAL1, "Rental Income", "aug_rent.txt",
     "VENDOR: Tenant - Unit A\nDATE: 2026-08-01\nAMOUNT: $2,400.00\nCATEGORY: Rental Income\nKIND: income"),
    (LAW, "Case Expenses", "filing_fee.txt",
     "VENDOR: 4th District Court\nDATE: 2026-04-11\nAMOUNT: $375.00\nCATEGORY: Case Expenses\nKIND: expense"),
    (LAW, "Continuing Education", "cle_seminar.txt",
     "VENDOR: Utah State Bar\nDATE: 2026-02-20\nAMOUNT: $150.00\nCATEGORY: Continuing Education\nKIND: expense"),
    (LAW, "Case Expenses", "blurry_receipt.txt",
     "VENDOR: Unknown\nDATE: 2026-05-01\nAMOUNT: $44.00\nCATEGORY: Case Expenses\nKIND: expense\nCONFIDENCE: 0.4"),
]

provision_year(ROOT, ENTITIES, 2026)
for entity, cat, name, body in DOCS:
    p = ROOT / entity.name / "2026" / cat / name
    p.write_text(body)

res = Pipeline(ROOT, ENTITIES, StubExtractor()).run()
print(f"logged: {len(res.logged)}, reviewed: {len(res.reviewed)}, skipped: {len(res.skipped)}")
for f, r in res.reviewed:
    print(f"  -> review: {f} ({r})")
