"""Sinh đề ngẫu nhiên theo tỉ lệ 50/30/20 và xáo câu/đáp án."""

from __future__ import annotations

import random
from typing import Iterable


def allocate_counts(total: int, ratios: tuple[int, int, int] = (50, 30, 20)) -> dict[str, int]:
    if total <= 0:
        raise ValueError("SO_CAU phải lớn hơn 0")
    ratio_sum = sum(ratios)
    if ratio_sum != 100:
        raise ValueError("Tổng tỉ lệ phải bằng 100")
    raw = [total * r / 100 for r in ratios]
    counts = [int(v) for v in raw]
    remainder = total - sum(counts)
    fractions = sorted(range(3), key=lambda i: raw[i] - counts[i], reverse=True)
    for i in fractions[:remainder]:
        counts[i] += 1
    return {"de": counts[0], "tb": counts[1], "kho": counts[2]}


def generate_papers(
    questions: Iterable[dict],
    so_cau: int,
    so_de: int,
    ratios: tuple[int, int, int] = (50, 30, 20),
    max_overlap: float = 0.40,
    base_seed: int | None = None,
) -> list[dict]:
    if not 4 <= so_de <= 6:
        raise ValueError("SO_DE phải từ 4 đến 6")
    grouped: dict[str, list[dict]] = {"de": [], "tb": [], "kho": []}
    for question in questions:
        grouped.setdefault(question["difficulty"], []).append(question)
    quota = allocate_counts(so_cau, ratios)
    for diff, count in quota.items():
        if len(grouped[diff]) < count:
            raise ValueError(f"Ngân hàng thiếu câu {diff}: có {len(grouped[diff])}, cần {count}")

    root = random.Random(base_seed)
    papers: list[dict] = []
    used_by_paper: list[set[int | str]] = []
    for paper_no in range(1, so_de + 1):
        selected: list[dict] = []
        for diff, count in quota.items():
            pool = list(grouped[diff])
            root.shuffle(pool)
            selected.extend(pool[:count])
        root.shuffle(selected)
        paper_ids = {str(q["id"]) if "id" in q else str(q["content"]) for q in selected}

        overlap_ratio = max(
            (len(paper_ids & previous) / so_cau) if previous else 0.0
            for previous in used_by_paper
        ) if used_by_paper else 0.0
        warning = "CẢNH_BÁO_TRÙNG" if overlap_ratio > max_overlap else ""

        paper_questions: list[dict] = []
        for position, question in enumerate(selected, start=1):
            options = list(question["options"])
            root.shuffle(options)
            paper_questions.append({"question": question, "position": position, "option_order": [o["order"] for o in options]})
        seed = root.randint(1, 2_147_483_647)
        papers.append({"paper_no": paper_no, "seed": seed, "questions": paper_questions, "warning": warning})
        used_by_paper.append(paper_ids)
    return papers
