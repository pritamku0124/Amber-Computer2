"""Regenerate the SYNTHETIC sample files (GeM export CSV + supplier quotation XLSX).

Run from the repo root:  .venv\\Scripts\\python.exe scripts\\make_sample_data.py
"""
import csv
from pathlib import Path

import sys

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # so `document_processing` imports work
from document_processing.pdf.writer import write_text_pdf  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "sample_data"


def gem_export():
    rows = [
        ["Product Name", "Category", "Brand", "Model", "Seller Name", "Seller ID", "Price (INR)",
         "Warranty", "Delivery Period", "Power (W)", "Energy Rating", "Sweep Size", "Product URL"],
        ["Industrial Wall Fan 500 mm", "Industrial Fan", "Ventrix Demo Industries (sample)", "FAN-500",
         "GovSupply Co (sample)", "GEMS-SAMPLE-001", "1,820", "3 years", "15 days", "90 W", "5 Star", "500 mm",
         "https://gem.sample.invalid/listing/fan-500"],
        ["Heavy Duty Exhaust Fan 600 mm", "Industrial Fan", "Galeon Demo Air Systems (sample)", "KX-600",
         "GovSupply Co (sample)", "GEMS-SAMPLE-001", "2,290", "5 years", "20 days", "120 W", "5 Star", "600 mm",
         "https://gem.sample.invalid/listing/kx-600"],
        ["Industrial Pedestal Fan", "Industrial Fan", "Zephora Demo Motors (sample)", "",
         "Northgate Electricals (sample)", "GEMS-SAMPLE-002", "1,399", "1 year", "10 days", "", "3 Star", "450 mm", ""],
        ["LED Flood Light 100 W", "Lighting", "Lumora (sample)", "LF-100", "GovSupply Co (sample)",
         "GEMS-SAMPLE-001", "1,150", "2 years", "7 days", "100 W", "", "", ""],
    ]
    with (OUT / "gem_export_SYNTHETIC.csv").open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)


def quotation():
    wb = Workbook()
    ws = wb.active
    ws.title = "Quotation"
    ws.append(["BuildMart Supplies (sample) - SYNTHETIC QUOTATION FOR TESTING"])
    ws.append(["Quotation No: BM/Q/2026/0412", None, "Date: 28/11/2026"])
    ws.append([])
    ws.append(["S.No", "Description", "Make", "Model No", "Qty", "Unit Rate", "GST %", "Discount %",
               "Freight", "Delivery", "Warranty", "Valid Till", "Power"])
    ws.append([1, "Industrial wall fan 500 mm", "Ventrix Demo Industries (sample)", "FAN-500", 100, "1,840",
               "18%", "2%", "Extra", "10 days", "3 years", "31/12/2026", "90 W"])
    ws.append([2, "Heavy duty exhaust fan 600 mm", "Galeon Demo Air Systems (sample)", "KX 600", 100, 2310,
               0.18, None, "Free", "2 weeks", "5 years", "31/12/2026", "120 W"])
    ws.append([3, "Installation & commissioning", None, None, 1, 15000, "18%", None, None, None, None, None, None])
    ws.append([None, "Total (excl. GST)", None, None, None, None, None, None, None, None, None, None, None])
    wb.save(OUT / "quotation_buildmart_SYNTHETIC.xlsx")


def pdfs():
    write_text_pdf(OUT / "datasheet_ventrix_fan500_SYNTHETIC.pdf", [
        ["Ventrix Demo Industries (sample) - SYNTHETIC DATASHEET FOR TESTING",
         "FAN-500 Industrial Wall Fan - Technical Data",
         "Manufacturer: Ventrix Demo Industries (sample)", "Model No: FAN-500", "BEE 5 Star rated"],
        ["Technical specifications", "Rated power: 90 W", "Sweep: 500 mm", "Speed: 1400 rpm",
         "Air delivery: 95 CMM", "Voltage: 220-240 V", "Frequency: 50 Hz", "Weight: 6.5 kg"],
        ["Warranty: 3 years from date of invoice"],
    ])
    write_text_pdf(OUT / "quotation_quickair_SYNTHETIC.pdf", [[
        "QuickAir Distributors (sample) - SYNTHETIC QUOTATION FOR TESTING",
        "Quotation No: QA/2026/118 Date: 27/11/2026",
        "Item: Industrial exhaust fan 300 mm", "Brand: Zephora Demo Motors (sample)", "Model: BL-EX300",
        "Power: 45 W", "Unit Rate: Rs. 1,240 + GST", "GST: 18% extra", "Freight: Free",
        "Delivery period: 5 days", "Warranty: 3 years", "Valid till: 31/12/2026",
    ]])
    write_text_pdf(OUT / "scanned_page_SYNTHETIC.pdf", [[]])  # a page with no text layer


if __name__ == "__main__":
    gem_export()
    quotation()
    pdfs()
    print("Sample files written to", OUT)
