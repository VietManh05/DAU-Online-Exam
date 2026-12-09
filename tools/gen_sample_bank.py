"""Tạo ngân hàng mẫu 1000 câu và file .xlsx/.csv/.docx."""

from __future__ import annotations

import csv
from pathlib import Path

import openpyxl
from docx import Document


ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "data" / "samples"
HEADER = ["STT", "Nội dung", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"]


def generate(output_dir: Path = OUTPUT) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    rows: list[list] = []
    question_no = 1
    for label, diff, count in (("Dễ", "de", 500), ("TB", "tb", 300), ("Khó", "kho", 200)):
        for i in range(count):
            correct = ("A", "B", "C", "D")[(question_no - 1) % 4]
            options = {
                "A": f"A. Nội dung đáp án A của câu {question_no}",
                "B": f"B. Nội dung đáp án B của câu {question_no}",
                "C": f"C. Nội dung đáp án C của câu {question_no}",
                "D": f"D. Nội dung đáp án D của câu {question_no}",
            }
            options[correct] = f"{correct}. Đáp án đúng của câu {label.lower()} số {question_no}"
            rows.append([question_no, f"Nội dung câu hỏi mẫu {question_no} ở mức {label}", options["A"].split(". ", 1)[1], options["B"].split(". ", 1)[1], options["C"].split(". ", 1)[1], options["D"].split(". ", 1)[1], correct, label])
            question_no += 1

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ngân hàng"
    ws.append(HEADER)
    for row in rows:
        ws.append(row)
    wb.save(output_dir / "ngan_hang_1000.xlsx")

    with (output_dir / "ngan_hang_1000.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(rows)

    doc = Document()
    doc.add_heading("Ngân hàng câu hỏi mẫu 1000 câu", level=1)
    table = doc.add_table(rows=1, cols=len(HEADER))
    for idx, name in enumerate(HEADER):
        table.rows[0].cells[idx].text = name
    for row in rows:
        cells = table.add_row().cells
        for idx, value in enumerate(row):
            cells[idx].text = str(value)
    doc.save(output_dir / "ngan_hang_1000.docx")

    print(f"Đã tạo 1000 câu tại {output_dir}")


if __name__ == "__main__":
    generate()
