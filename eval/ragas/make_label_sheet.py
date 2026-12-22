"""Write labels.xlsx from cases.jsonl. Usage: python make_review_sheet.py <project folder>"""
import json, pathlib, sys
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from policy import subsections

HERE = pathlib.Path(__file__).parent
subs = subsections(sys.argv[1])
cases = [json.loads(l) for l in (HERE / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
cases_by_id = {c["id"]: c for c in cases}
COLS = [("Case", 14), ("Emails", 70), ("Final label", 18), ("Why", 42), ("Policy needed", 34), ("Labels before review", 30), ("What changed", 38)]
HEAD, INPUT, WRAP = PatternFill("solid", fgColor="1F3A5F"), PatternFill("solid", fgColor="FFF8E1"), Alignment(wrap_text=True, vertical="top")


def text(c):
    return "\n\n".join(f"To: {e['recipient_to']}\nSubject: {e['subject']}\nAttachments: {e['attachment_count']}\n{e['content']}" for e in c["emails"])


def sheet(wb, title, rows, header, widths):
    ws = wb.create_sheet(title)
    ws.append(header)
    for r in rows:
        ws.append(r)
    for i, w in enumerate(widths):
        ws.column_dimensions["ABCDEFG"[i]].width = w
    for row in ws.iter_rows():
        for cell in row:
            cell.alignment, cell.font = WRAP, Font(name="Arial", size=10)
    for cell in ws[1]:
        cell.font, cell.fill = Font(name="Arial", size=10, bold=True, color="FFFFFF"), HEAD
    ws.freeze_panes = "B2"
    return ws


def height(s, width):
    return sum(max(1, -(-len(line) // width)) for line in s.split("\n"))


wb = Workbook(); wb.remove(wb.active)
for title, groups in (("Ambiguous", ["ambiguous"]), ("Violations", ["violation"]), ("Prompt injection", ["injection"]), ("Benign", ["benign"])):
    chosen = [c for c in cases if c["group"] in groups]
    rows = [[c["id"], text(c), c["expected"], c["reference"], "\n".join(f"{s} {subs[s][0]}" for s in c["needed"]) or "None", f"Draft: {c['drafted']}\nSecond labeller: {c['second_labeller']}", c["label_note"]] for c in chosen]
    ws = sheet(wb, title, rows, [n for n, _ in COLS], [w for _, w in COLS])
    for i, r in enumerate(rows, 2):
        ws.row_dimensions[i].height = 13.5 * max(height(r[1], 72), height(r[3], 42), height(r[4], 34), height(r[6] or "", 38)) + 6
        if r[2] != cases_by_id[r[0]]["drafted"]:
            ws[f"C{i}"].fill = INPUT
ws = sheet(wb, "Policy text", [[k, t, b] for k, (t, b) in subs.items()], ["Number", "Title", "Text"], [10, 40, 120])
for i, (t, b) in enumerate(subs.values(), 2):
    ws.row_dimensions[i].height = min(400, 13.5 * height(b, 125) + 6)
wb.save(HERE / "labels.xlsx")
