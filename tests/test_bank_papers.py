"""Kiểm thử parser ngân hàng và sinh đề."""

from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook

from server.seed import generate_sample_files
from server.services.bank_parser import parse_bank_file
from server.services.paper_generator import allocate_counts, generate_papers
from tools.gen_sample_bank import generate as generate_large_sample_files


@pytest.mark.parametrize(
    ("total", "expected"),
    [
        (25, {"de": 13, "tb": 7, "kho": 5}),
        (45, {"de": 23, "tb": 13, "kho": 9}),
        (50, {"de": 25, "tb": 15, "kho": 10}),
    ],
)
def test_allocate_counts(total: int, expected: dict[str, int]) -> None:
    assert allocate_counts(total) == expected


@pytest.mark.parametrize(
    ("paper_count", "question_count"),
    [(2, 25), (4, 45), (6, 50)],
)
def test_generate_papers_has_no_batch_overlap(
    paper_count: int, question_count: int
) -> None:
    questions = []
    quotas = allocate_counts(question_count)
    for diff, count in (
        ("de", quotas["de"] * paper_count),
        ("tb", quotas["tb"] * paper_count),
        ("kho", quotas["kho"] * paper_count),
    ):
        for i in range(count):
            questions.append({
                "id": f"{diff}-{i}",
                "content": f"{diff}-{i}",
                "difficulty": diff,
                "options": [{"order": "A", "content": "A"}, {"order": "B", "content": "B"}, {"order": "C", "content": "C"}, {"order": "D", "content": "D"}],
            })
    papers = generate_papers(questions, question_count, paper_count)
    assert len(papers) == paper_count
    batch_ids = []
    for paper in papers:
        assert len(paper["questions"]) == question_count
        ids = [item["question"]["id"] for item in paper["questions"]]
        assert len(ids) == len(set(ids))
        assert len(paper["questions"][0]["option_order"]) == 4
        batch_ids.extend(ids)
    assert len(batch_ids) == paper_count * question_count
    assert len(batch_ids) == len(set(batch_ids))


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


def test_seeded_bank_samples_parse_with_expected_question_counts(tmp_path: Path) -> None:
    sample_dir = tmp_path / "samples"
    generate_sample_files(sample_dir)

    sample_counts = {
        **{path: 15 for path in sample_dir.glob("cau_hoi_mau_15*")},
    }
    assert len(sample_counts) == 4
    for path, expected_count in sample_counts.items():
        result = parse_bank_file(path)
        assert result["valid"] is True, f"{path.name}: {result['errors'][:2]}"
        assert len(result["questions"]) == expected_count

    large_dir = tmp_path / "large-samples"
    generate_large_sample_files(large_dir)
    large_files = list(large_dir.glob("ngan_hang_1000.*"))
    assert len(large_files) == 3
    for path in large_files:
        result = parse_bank_file(path)
        assert result["valid"] is True, f"{path.name}: {result['errors'][:2]}"
        assert len(result["questions"]) == 1000


def test_paper_preview_accepts_letter_option_orders() -> None:
    from client.ui.question_exam_ui import _format_paper_preview

    text = _format_paper_preview(
        {
            "paper": {
                "paper_no": 1,
                "title": "Đề mẫu",
                "status": "PENDING_HEAD_APPROVAL",
                "version_no": 1,
                "duration_minutes": 45,
            },
            "questions": [
                {
                    "position": 1,
                    "content": "Câu hỏi mẫu",
                    "correct_option": "B",
                    "options": [
                        {"order": "A", "content": "Phương án A", "is_correct": 0},
                        {"order": "B", "content": "Phương án B", "is_correct": 1},
                    ],
                }
            ],
        }
    )
    assert "A. Phương án A" in text
    assert "B. Phương án B (đáp án đúng)" in text
