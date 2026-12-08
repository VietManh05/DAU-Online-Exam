"""Kiểm thử parser ngân hàng và sinh đề."""

from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook

from server.services.bank_parser import parse_bank_file
from server.services.paper_generator import allocate_counts, generate_papers


@pytest.mark.parametrize(
    ("total", "expected"),
    [(30, {"de": 15, "tb": 9, "kho": 6}), (50, {"de": 25, "tb": 15, "kho": 10})],
)
def test_allocate_counts(total: int, expected: dict[str, int]) -> None:
    assert allocate_counts(total) == expected


def test_generate_papers_30_questions_four_papers_no_overlap_in_one_paper() -> None:
    questions = []
    for diff, count in (("de", 50), ("tb", 30), ("kho", 20)):
        for i in range(count):
            questions.append({
                "id": f"{diff}-{i}",
                "content": f"{diff}-{i}",
                "difficulty": diff,
                "options": [{"order": "A", "content": "A"}, {"order": "B", "content": "B"}, {"order": "C", "content": "C"}, {"order": "D", "content": "D"}],
            })
    papers = generate_papers(questions, 30, 4)
    assert len(papers) == 4
    for paper in papers:
        assert len(paper["questions"]) == 30
        ids = [p["question"]["id"] for p in paper["questions"]]
        assert len(ids) == len(set(ids))
        assert len(paper["questions"][0]["option_order"]) == 4


def test_parse_xlsx_and_duplicate(tmp_path: Path) -> None:
    file = tmp_path / "bank.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["STT", "Nội dung", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"])
    ws.append([1, "Câu mẫu", "A", "B", "C", "D", "A", "Dễ"])
    ws.append([2, "Câu mẫu", "A", "B", "C", "D", "B", "TB"])
    wb.save(file)

    result = parse_bank_file(file)
    assert result["valid"] is False
    assert result["stats"] == {"de": 1, "tb": 0, "kho": 0}
    assert result["errors"][0]["row"] == 3


def test_parse_malformed_docx_returns_invalid_result(tmp_path: Path) -> None:
    malformed = tmp_path / "bad.docx"
    malformed.write_bytes(b"not a valid docx archive")

    result = parse_bank_file(malformed)

    assert result["valid"] is False
    assert result["errors"]
