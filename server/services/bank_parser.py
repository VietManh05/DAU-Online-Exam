"""Phân tích và kiểm tra ngân hàng câu hỏi .xlsx, .csv và .docx."""

from __future__ import annotations

import csv
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from docx import Document


EXPECTED_COLUMNS = ["STT", "Nội dung", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"]


def parse_bank_file(path: Path | str) -> dict[str, Any]:
    path = Path(path)
    suffix = path.suffix.lower()
    try:
        if suffix == ".xlsx":
            rows = _read_xlsx(path)
        elif suffix == ".csv":
            rows = _read_csv(path)
        elif suffix == ".docx":
            rows = _read_docx(path)
        else:
            return {"valid": False, "errors": [{"row": 0, "message": "Định dạng file không được hỗ trợ"}], "questions": [], "stats": {}}
    except (zipfile.BadZipFile, KeyError, OSError, ValueError):
        return {"valid": False, "errors": [{"row": 0, "message": "Định dạng file không được hỗ trợ"}], "questions": [], "stats": {}}

    questions: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    stats = Counter()

    for row_no, row in rows:
        if row_no == 1:
            continue
        values = [str(row.get(col, "")).strip() for col in EXPECTED_COLUMNS]
        if not any(values):
            continue
        missing = [EXPECTED_COLUMNS[i] for i, value in enumerate(values) if i != 0 and not value]
        if missing:
            errors.append({"row": row_no, "message": "Thiếu dữ liệu: " + ", ".join(missing)})
            continue

        answer = values[6].strip().upper()
        difficulty = values[7].strip()
        difficulty_map = {"dễ": "de", "tb": "tb", "trung bình": "tb", "khó": "kho"}
        diff = difficulty_map.get(difficulty.lower())
        if answer not in ("A", "B", "C", "D"):
            errors.append({"row": row_no, "message": "Đáp án đúng phải là A, B, C hoặc D"})
            continue
        if diff is None:
            errors.append({"row": row_no, "message": "Mức độ phải là Dễ, TB hoặc Khó"})
            continue

        normalized = " ".join(values[1].lower().split())
        if normalized in seen:
            errors.append({"row": row_no, "message": "Câu hỏi trùng"})
            continue
        seen.add(normalized)
        stats[diff] += 1
        questions.append({
            "stt": values[0],
            "content": values[1],
            "options": [{"order": "A", "content": values[2]}, {"order": "B", "content": values[3]}, {"order": "C", "content": values[4]}, {"order": "D", "content": values[5]}],
            "correct": answer,
            "difficulty": diff,
        })

    return {
        "valid": not errors,
        "errors": errors,
        "questions": questions,
        "stats": {"de": stats["de"], "tb": stats["tb"], "kho": stats["kho"]},
    }


def _read_xlsx(path: Path) -> list[tuple[int, dict[str, str]]]:
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    headers = [str(v).strip() if v is not None else "" for v in next(ws.iter_rows(min_row=1, max_row=1, values_only=True))]
    result: list[tuple[int, dict[str, str]]] = []
    for row_no, values in enumerate(ws.iter_rows(min_row=1, values_only=True), start=1):
        if row_no == 1:
            result.append((row_no, {name: str(value).strip() if value is not None else "" for name, value in zip(headers, values)}))
        else:
            result.append((row_no, {name: str(value).strip() if value is not None else "" for name, value in zip(headers, values)}))
    wb.close()
    return result


def _read_csv(path: Path) -> list[tuple[int, dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames:
            reader.fieldnames = [name.strip() for name in reader.fieldnames]
        return [(idx, dict(row)) for idx, row in enumerate(reader, start=2)]


def _read_docx(path: Path) -> list[tuple[int, dict[str, str]]] | list:
    doc = Document(path)
    current: dict[str, str] = {}
    result: list[tuple[int, dict[str, str]]] = []
    row_no = 1

    if doc.tables:
        table = doc.tables[0]
        headers = [cell.text.strip() for cell in table.rows[0].cells]
        for idx, table_row in enumerate(table.rows[1:], start=2):
            values = [cell.text.strip() for cell in table_row.cells]
            result.append((idx, dict(zip(headers, values))))
        return result

    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        if text.startswith("Câu "):
            if current:
                row_no += 1
                result.append((row_no, current))
            current = {"STT": str(row_no), "Nội dung": text.split(".", 1)[-1].strip()}
        elif text.startswith("A."):
            current["A"] = text[2:].strip()
        elif text.startswith("B."):
            current["B"] = text[2:].strip()
        elif text.startswith("C."):
            current["C"] = text[2:].strip()
        elif text.startswith("D."):
            current["D"] = text[2:].strip()
        elif text.startswith("Đáp án:"):
            current["Đáp án đúng"] = text.split(":", 1)[-1].strip()
        elif text.startswith("Mức độ:"):
            current["Mức độ"] = text.split(":", 1)[-1].strip()
    if current:
        row_no += 1
        result.append((row_no, current))
    return result
