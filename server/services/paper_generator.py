"""Batch-wide paper generation with difficulty quotas and no question reuse."""

import random
from fractions import Fraction

from common.constants import DIFFICULTY_RATIOS


_DIFFICULTY_KEYS = ("de", "tb", "kho")
_DIFFICULTY_ALIASES = {
    "de": "de",
    "easy": "de",
    "medium": "tb",
    "tb": "tb",
    "hard": "kho",
    "kho": "kho",
}


def _difficulty_key(value):
    if not isinstance(value, str):
        return None
    return _DIFFICULTY_ALIASES.get(value.strip().lower())


def allocate_counts(total_questions, ratios=None):
    """Allocate EASY/MEDIUM/HARD quotas via exact Largest Remainder."""
    if not isinstance(total_questions, int) or total_questions <= 0:
        raise ValueError("Số câu hỏi phải là số nguyên dương")

    raw_ratios = ratios if ratios is not None else DIFFICULTY_RATIOS
    if isinstance(raw_ratios, dict):
        weights = [
            raw_ratios.get("de", raw_ratios.get("EASY", 0)),
            raw_ratios.get("tb", raw_ratios.get("MEDIUM", 0)),
            raw_ratios.get("kho", raw_ratios.get("HARD", 0)),
        ]
    else:
        weights = list(raw_ratios)
    if len(weights) != 3 or any(not isinstance(value, (int, float)) or value < 0 for value in weights):
        raise ValueError("Tỷ lệ độ khó không hợp lệ")

    fractional_weights = [Fraction(str(value)) for value in weights]
    denominator = sum(fractional_weights, Fraction(0, 1))
    if denominator <= 0:
        raise ValueError("Tổng tỷ lệ độ khó phải lớn hơn 0")

    counts = {}
    remainders = {}
    for key, weight in zip(_DIFFICULTY_KEYS, fractional_weights):
        numerator = total_questions * weight
        whole, remainder = divmod(numerator, denominator)
        counts[key] = whole
        remainders[key] = remainder

    remaining = total_questions - sum(counts.values())
    priority = {key: index for index, key in enumerate(_DIFFICULTY_KEYS)}
    for key in sorted(
        _DIFFICULTY_KEYS,
        key=lambda item: (-remainders[item], priority[item]),
    )[:remaining]:
        counts[key] += 1
    return counts


def generate_papers(
    questions,
    questions_per_paper,
    num_papers,
    ratios=None,
    max_overlap=None,
    random_source=None,
):
    """Generate papers by sampling each difficulty pool once for the full batch.

    Thuật toán lấy mẫu mỗi nhóm độ khó một lần cho toàn bộ đợt, do đó
    Question ID không trùng giữa các đề (overlap cấu trúc = 0). Tham số
    `max_overlap` được giữ làm giới hạn an toàn: nếu overlap tính toán vượt
    ngưỡng được cấu hình, ném lỗi thay vì sinh đề lệch quy tắc.
    """
    if not isinstance(num_papers, int) or num_papers <= 0:
        raise ValueError("Số đề phải là số nguyên dương")
    quotas = allocate_counts(questions_per_paper, ratios)
    required = {key: count * num_papers for key, count in quotas.items()}

    pools = {key: [] for key in _DIFFICULTY_KEYS}
    for question in questions:
        key = _difficulty_key(question.get("difficulty"))
        if key is not None:
            pools[key].append(question)

    shortages = {
        key: {"available": len(pools[key]), "required": count}
        for key, count in required.items()
        if len(pools[key]) < count
    }
    if shortages:
        shortage_text = ", ".join(
            f"{key}: hiện có {value['available']}, cần {value['required']}"
            for key, value in shortages.items()
        )
        raise ValueError(f"Ngân hàng câu hỏi không đủ theo độ khó ({shortage_text})")

    rng = random_source or random
    sampled = {
        key: rng.sample(pools[key], required[key])
        for key in _DIFFICULTY_KEYS
    }
    cursors = {key: 0 for key in _DIFFICULTY_KEYS}
    papers = []
    seen_question_ids = set()

    for paper_no in range(1, num_papers + 1):
        selected = []
        for key in _DIFFICULTY_KEYS:
            start = cursors[key]
            end = start + quotas[key]
            selected.extend(sampled[key][start:end])
            cursors[key] = end

        rng.shuffle(selected)
        paper_questions = []
        for position, question in enumerate(selected, start=1):
            question_id = question.get("id")
            if question_id is None:
                raise ValueError("Câu hỏi thiếu Question ID")
            if question_id in seen_question_ids:
                raise ValueError("Phát hiện Question ID trùng trong toàn bộ đợt sinh đề")
            seen_question_ids.add(question_id)

            options = question.get("options") or []
            option_orders = [option.get("order") for option in options]
            if option_orders and len(option_orders) > 1:
                rng.shuffle(option_orders)
            paper_questions.append(
                {
                    "position": position,
                    "option_order": option_orders,
                    "question": question,
                }
            )

        papers.append(
            {
                "paper_no": paper_no,
                "seed": rng.randrange(1, 2**31),
                "questions": paper_questions,
                "warning": None,
            }
        )

    if len(seen_question_ids) != num_papers * questions_per_paper:
        raise ValueError("Số lượng câu hỏi trong batch không chính xác")

    if max_overlap is not None:
        try:
            max_overlap = float(max_overlap)
        except (TypeError, ValueError) as exc:
            raise ValueError("max_overlap không hợp lệ") from exc
        if not 0.0 <= max_overlap <= 1.0:
            raise ValueError("max_overlap phải nằm trong khoảng 0..1")
        question_sets = [
            {item["question"]["id"] for item in paper["questions"]}
            for paper in papers
        ]
        total_overlap = sum(
            len(first & second)
            for index, first in enumerate(question_sets)
            for second in question_sets[index + 1 :]
        )
        if max_overlap < 1.0 and total_overlap > 0:
            overlap_ratio = total_overlap / max(1, num_papers * questions_per_paper)
            if overlap_ratio > max_overlap:
                raise ValueError(
                    f"Phát hiện trùng câu giữa các đề (overlap {overlap_ratio:.2f} "
                    f"vượt quá ngưỡng cho phép {max_overlap:.2f})"
                )
    return papers


class PaperGenerator:
    """Object-oriented facade retained for callers that prefer an instance."""

    def __init__(self, overlap_threshold=0):
        self.overlap_threshold = overlap_threshold

    @staticmethod
    def allocate_counts(total_questions):
        return allocate_counts(total_questions)

    def generate_papers(
        self,
        questions,
        num_papers,
        questions_per_paper,
        exam_request_id=None,
        subject_id=None,
        random_source=None,
    ):
        return generate_papers(
            questions,
            questions_per_paper,
            num_papers,
            max_overlap=self.overlap_threshold,
            random_source=random_source,
        )

    @staticmethod
    def check_overlap(papers):
        question_sets = [
            {
                item["question"]["id"]
                for item in paper["questions"]
            }
            for paper in papers
        ]
        total_overlap = sum(
            len(first & second)
            for index, first in enumerate(question_sets)
            for second in question_sets[index + 1 :]
        )
        unique_ids = set().union(*question_sets) if question_sets else set()
        return {
            "overlap_ratio": 0.0 if not total_overlap else 1.0,
            "is_acceptable": total_overlap == 0,
            "details": {
                "papers_count": len(papers),
                "total_overlap": total_overlap,
                "unique_questions": len(unique_ids),
            },
        }
