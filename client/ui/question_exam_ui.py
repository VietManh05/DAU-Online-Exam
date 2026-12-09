"""Giao diện Giảng viên, Phòng Đào tạo và Khoa: ngân hàng câu hỏi, 3 file Excel mức độ, ngân hàng đề & đăng ký kỳ thi."""

from __future__ import annotations

from datetime import datetime, timezone
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

from common.constants import (
    DEFAULT_EXAM_DURATION_MINUTES,
    DEFAULT_EXAM_QUESTIONS,
    DEFAULT_PAPER_COUNT,
    MAX_PAPER_OVERLAP,
    ROLE_GIANG_VIEN,
    ROLE_KHOA,
)
from common.protocol import ACTIONS, ERR
from client.socket_client import ClientError, SocketClient
from client.ui.helpers import (
    BG_APP,
    BG_HEADER,
    BG_SURFACE,
    BORDER_COLOR,
    TEXT_SECONDARY,
    build_treeview,
    format_err,
    make_button,
    run_async,
    show_text_modal,
)


class _RequestBankUploadError(RuntimeError):
    def __init__(self, request_id: int, cause: Exception) -> None:
        super().__init__(
            f"Yêu cầu #{request_id} đã được tạo nhưng ngân hàng chưa tải thành công: {cause}. "
            "Chọn yêu cầu đó và dùng 'Tải ngân hàng câu hỏi' để thử lại."
        )


def _format_exam_detail(res: dict[str, Any]) -> str:
    codes = ", ".join(c["code"] for c in res.get("codes", [])) or "-"
    lines = [
        f"Đề thi: {res.get('title', '')}  |  Môn: {res.get('subject_code', '')} - {res.get('subject_name', '')}",
        f"Tổng câu: {res.get('total_questions', 0)}  |  Thời lượng: {res.get('duration_minutes', 0)} phút  |  Trạng thái: {res.get('status', '')}",
        f"Các mã đề đã sinh: {codes}",
        "=" * 74,
    ]
    for q in res.get("questions", []):
        lines.append(f"{q['position']}. [{q['difficulty']}] {q['content']} ({q['points']}đ)")
    return "\n".join(lines)


def _format_paper_preview(res: dict[str, Any]) -> str:
    paper = res.get("paper", {})
    lines = [
        f"Đề #{paper.get('paper_no', '-')} (mã đề {paper.get('paper_no', '-')})",
        f"Tiêu đề: {paper.get('title', '')}",
        f"Trạng thái: {paper.get('status', '')}  |  Phiên bản: {paper.get('version_no', 1)}  |  Thời lượng: {paper.get('duration_minutes', 0)} phút",
        "=" * 74,
    ]
    for q in res.get("questions", []):
        options = q.get("options", [])
        correct_letter = q.get("correct_option", "-")
        opt_texts = []
        for opt in options:
            order = opt.get("order")
            letter = order if isinstance(order, str) else chr(64 + int(order or 0))
            marker = " (đáp án đúng)" if str(letter) == str(correct_letter) else ""
            opt_texts.append(f"{letter}. {opt.get('content', '')}{marker}")
        lines.append(f"{q.get('position', '-')}. {q.get('content', '')}")
        for ot in opt_texts:
            lines.append(f"    {ot}")
    return "\n".join(lines)


class QuestionBankFrame(ttk.Frame):
    """Giảng viên: Quản lý ngân hàng câu hỏi theo môn & đẩy trực tiếp file Excel (không cần duyệt)."""

    def __init__(self, parent: tk.Misc, client: SocketClient, role: str | None = None) -> None:
        super().__init__(parent)
        self.client = client
        self.role = role or ((client.user or {}).get("role") if client.user else None) or ROLE_GIANG_VIEN
        self._subjects: list[dict[str, Any]] = []
        self._questions: list[dict[str, Any]] = []
        self._build_ui()
        self._load_subjects()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)

        tk.Label(bar, text="Môn học:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_subj = tk.StringVar()
        self.cb_subj = ttk.Combobox(bar, textvariable=self.var_subj, state="readonly", width=28)
        self.cb_subj.pack(side=tk.LEFT, padx=(4, 10))
        self.cb_subj.bind("<<ComboboxSelected>>", lambda *_: self.refresh())

        tk.Label(bar, text="Mức độ:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_diff = tk.StringVar(value="")
        cb_diff = ttk.Combobox(bar, textvariable=self.var_diff, values=["", "de", "tb", "kho"], state="readonly", width=6)
        cb_diff.pack(side=tk.LEFT, padx=(4, 10))
        cb_diff.bind("<<ComboboxSelected>>", lambda *_: self.refresh())

        tk.Label(bar, text="Từ khóa:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_kw = tk.StringVar()
        ent_kw = ttk.Entry(bar, textvariable=self.var_kw, width=16)
        ent_kw.pack(side=tk.LEFT, padx=(4, 6))
        ent_kw.bind("<Return>", lambda *_: self.refresh())
        make_button(bar, "↻", self.refresh, padx=8, pady=4).pack(side=tk.LEFT, padx=(0, 8))

        if self.role == ROLE_GIANG_VIEN:
            make_button(bar, "Đẩy file Excel câu hỏi", self._import_file, variant="primary").pack(side=tk.RIGHT, padx=(4, 0))
            make_button(bar, "Xóa", self._delete_question, variant="danger").pack(side=tk.RIGHT, padx=4)
            make_button(bar, "Sửa", self._edit_question).pack(side=tk.RIGHT, padx=4)
            make_button(bar, "+ Thêm câu", self._add_question, variant="success").pack(side=tk.RIGHT, padx=4)

        ai_bar = tk.Frame(self, bg=BG_APP, padx=10, pady=6)
        ai_bar.pack(fill=tk.X)
        if self.role == ROLE_KHOA:
            make_button(ai_bar, "Phân loại AI ngân hàng này", self._start_ai_analysis, variant="primary").pack(side=tk.LEFT, padx=(0, 6))
            self.btn_pause_ai = make_button(ai_bar, "Tạm dừng", lambda: self._control_ai_job(ACTIONS.QUESTION_CLASSIFICATION_PAUSE))
            self.btn_pause_ai.pack(side=tk.LEFT, padx=3)
            self.btn_resume_ai = make_button(ai_bar, "Tiếp tục", lambda: self._control_ai_job(ACTIONS.QUESTION_CLASSIFICATION_RESUME))
            self.btn_resume_ai.pack(side=tk.LEFT, padx=3)
            self.btn_retry_ai = make_button(ai_bar, "Thử lại lỗi", lambda: self._control_ai_job(ACTIONS.QUESTION_CLASSIFICATION_RETRY))
            self.btn_retry_ai.pack(side=tk.LEFT, padx=3)
            self.btn_cancel_ai = make_button(ai_bar, "Hủy", lambda: self._control_ai_job(ACTIONS.QUESTION_CLASSIFICATION_CANCEL), variant="danger")
            self.btn_cancel_ai.pack(side=tk.LEFT, padx=3)
        else:
            make_button(ai_bar, "Duyệt gợi ý độ khó", self._open_classification_review).pack(side=tk.LEFT, padx=6)
            make_button(ai_bar, "Xác nhận thủ công", self._set_manual_classification).pack(side=tk.LEFT, padx=6)
        self.lbl_ai_job = tk.Label(ai_bar, text="", bg=BG_APP, fg=TEXT_SECONDARY)
        self.lbl_ai_job.pack(side=tk.LEFT, padx=10)

        self.prog_bar = tk.Frame(self, bg=BG_APP, padx=10, pady=2)
        self.lbl_prog = tk.Label(self.prog_bar, text="", font=("Segoe UI", 9), fg="#1D4ED8", bg=BG_APP)
        self.lbl_prog.pack(side=tk.LEFT)
        self.prog = ttk.Progressbar(self.prog_bar, length=240, mode="determinate")
        self.prog.pack(side=tk.LEFT, padx=8)

        self.tree = build_treeview(
            self,
            [
                ("id", "ID", 55),
                ("diff", "Mức độ", 70),
                ("topic", "Chủ đề", 130),
                ("content", "Nội dung câu hỏi", 540),
                ("ans", "Đáp án đúng", 190),
            ],
            padx=10,
            pady=(0, 10),
        )
        self.tree.bind("<Double-1>", lambda *_: self._edit_question())

    def _load_subjects(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_LIST, {}), self._on_subjects)

    def _on_subjects(self, res: dict[str, Any]) -> None:
        all_subjs = res.get("items", [])
        uid = (self.client.user or {}).get("id")
        mine = [s for s in all_subjs if s.get("lecturer_id") == uid]
        self._subjects = mine if mine else all_subjs
        vals = [f"{s['id']} - {s['code']} ({s['name']})" for s in self._subjects]
        self.cb_subj.configure(values=vals)
        if vals and not self.var_subj.get():
            self.var_subj.set(vals[0])
        self.refresh()

    def _selected_subject_id(self) -> int | None:
        raw = self.var_subj.get().strip()
        return int(raw.split(" - ")[0]) if raw else None

    def refresh(self) -> None:
        sid = self._selected_subject_id()
        if not sid:
            return
        run_async(
            self,
            lambda: self.client.request(
                ACTIONS.QUESTION_LIST,
                {
                    "subject_id": sid,
                    "difficulty": self.var_diff.get().strip(),
                    "keyword": self.var_kw.get().strip(),
                    "page_size": 200,
                },
            ),
            self._render_questions,
        )

    def _render_questions(self, res: dict[str, Any]) -> None:
        self._questions = res.get("items", [])
        for it in self.tree.get_children():
            self.tree.delete(it)
        for q in self._questions:
            corr = next((o["content"] for o in q.get("options", []) if o.get("is_correct")), "")
            self.tree.insert("", tk.END, iid=str(q["id"]), values=(q["id"], q["difficulty"], q["topic"], q["content"], corr))

    def _start_ai_analysis(self) -> None:
        subject_id = self._selected_subject_id()
        selected_ids = [int(value) for value in self.tree.selection()]
        if not subject_id:
            messagebox.showwarning("Phân loại AI", "Học phần hiện tại không có câu hỏi đang hoạt động.")
            return
        scope = (
            f"{len(selected_ids)} câu hỏi đã chọn"
            if selected_ids
            else "toàn bộ câu hỏi đang hoạt động của học phần này"
        )
        if not messagebox.askyesno(
            "Phân tích độ khó",
            f"Tạo job phân tích {scope} theo từng lô? "
            "Kết quả AI chỉ là gợi ý, không tự động xác nhận.",
            parent=self,
        ):
            return

        def create() -> dict[str, Any]:
            job = self.client.request(
                ACTIONS.QUESTION_CLASSIFICATION_CREATE,
                {
                    "question_ids": selected_ids or None,
                    "subject_id": subject_id,
                    "batch_size": 10,
                },
            )
            if int(job.get("question_count", 0)) > 0:
                self.client.request(
                    ACTIONS.QUESTION_CLASSIFICATION_START,
                    {"job_id": job["job_id"]},
                )
            return job

        run_async(
            self,
            create,
            self._on_ai_job_created,
            self._on_ai_create_error,
        )

    def _on_ai_create_error(self, error: Exception) -> None:
        if isinstance(error, ClientError) and error.code == ERR.INVALID_STATE:
            messagebox.showinfo("Phân loại AI", format_err(error), parent=self)
        else:
            messagebox.showerror("Lỗi phân tích", format_err(error), parent=self)

    def _on_ai_job_created(self, result: dict[str, Any]) -> None:
        self._active_ai_job_id = result["job_id"]
        self._set_ai_job_controls("RUNNING")
        question_count = int(result.get("question_count", 0))
        skipped = int(result.get("skipped_existing", 0))
        if question_count == 0 and skipped > 0:
            self.lbl_ai_job.configure(
                text=f"Job #{result['job_id']}: tất cả {skipped} câu đã được phân tích trước đó."
            )
            messagebox.showinfo(
                "Phân loại AI",
                f"Tất cả {skipped} câu hỏi đã có kết quả AI cho phiên bản hiện tại.",
                parent=self,
            )
            self._set_ai_job_controls("COMPLETED")
            self.refresh()
            return
        self.lbl_ai_job.configure(
            text=f"Job #{result['job_id']} đang phân tích {question_count} câu..."
        )
        self._poll_ai_job()

    def _poll_ai_job(self) -> None:
        job_id = getattr(self, "_active_ai_job_id", None)
        if not job_id or not self.winfo_exists():
            return

        def poll() -> dict[str, Any]:
            return self.client.request(
                ACTIONS.QUESTION_CLASSIFICATION_STATUS, {"job_id": job_id}
            )

        def update(result: dict[str, Any]) -> None:
            counts = result.get("progress", {})
            done = sum(counts.get(key, 0) for key in ("SUCCEEDED", "FAILED", "CANCELLED"))
            total = result.get("question_count", 0)
            self.lbl_ai_job.configure(
                text=f"Job #{job_id}: {done}/{total} câu | {result.get('status', '')}"
            )
            self._set_ai_job_controls(result.get("status", ""))
            if result.get("status") in ("PENDING", "RUNNING"):
                self.after(1500, self._poll_ai_job)
            elif result.get("status") == "FAILED":
                messagebox.showwarning(
                    "Không thể phân tích AI",
                    result.get("error_message") or "Job phân loại AI thất bại.",
                    parent=self,
                )
            elif result.get("status") == "COMPLETED":
                if hasattr(self, "_review_tree") and self._review_tree.winfo_exists():
                    self._refresh_classification_review()
                self.refresh()

        run_async(
            self,
            poll,
            update,
            lambda error: messagebox.showerror("Lỗi trạng thái AI", format_err(error), parent=self),
        )

    def _set_ai_job_controls(self, status: str) -> None:
        has_job = bool(getattr(self, "_active_ai_job_id", None))
        self.btn_pause_ai.configure(
            state=tk.NORMAL if has_job and status in ("PENDING", "RUNNING") else tk.DISABLED
        )
        self.btn_resume_ai.configure(
            state=tk.NORMAL if has_job and status == "PAUSED" else tk.DISABLED
        )
        self.btn_retry_ai.configure(
            state=tk.NORMAL if has_job and status == "FAILED" else tk.DISABLED
        )
        self.btn_cancel_ai.configure(
            state=tk.NORMAL if has_job and status in ("PENDING", "RUNNING", "PAUSED") else tk.DISABLED
        )

    def _control_ai_job(self, action: str) -> None:
        job_id = getattr(self, "_active_ai_job_id", None)
        if not job_id:
            return
        run_async(
            self,
            lambda: self.client.request(action, {"job_id": job_id}),
            lambda result: (
                self._set_ai_job_controls(result.get("status", "")),
                self._poll_ai_job(),
            ),
            lambda error: messagebox.showerror("Lỗi job AI", format_err(error), parent=self),
        )

    def _open_classification_review(self) -> None:
        dlg = tk.Toplevel(self)
        dlg.title("Duyệt gợi ý phân loại độ khó")
        dlg.geometry("1080x560")
        dlg.transient(self.winfo_toplevel())
        self._review_window = dlg

        columns = ("id", "difficulty", "confidence", "priority", "confirmed", "status", "question")
        self._review_tree = ttk.Treeview(dlg, columns=columns, show="headings", selectmode="extended")
        headings = {
            "id": ("ID", 55),
            "difficulty": ("AI gợi ý", 85),
            "confidence": ("Tin cậy*", 80),
            "priority": ("Mức rà soát", 110),
            "confirmed": ("Đã xác nhận", 100),
            "status": ("Trạng thái", 100),
            "question": ("Nội dung câu hỏi", 500),
        }
        for column, (title, width) in headings.items():
            self._review_tree.heading(column, text=title)
            self._review_tree.column(column, width=width, anchor=tk.W)
        self._review_tree.tag_configure("DETAILED", background="#FEE2E2")
        self._review_tree.tag_configure("CAREFUL", background="#FEF3C7")
        self._review_tree.bind("<Double-1>", lambda *_: self._show_suggestion_detail())
        self._review_tree.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        controls = tk.Frame(dlg)
        controls.pack(fill=tk.X, padx=10, pady=(0, 10))
        make_button(controls, "Tải lại", self._refresh_classification_review).pack(side=tk.LEFT, padx=3)
        make_button(controls, "Xác nhận gợi ý đã chọn", self._confirm_selected_suggestions, variant="primary").pack(side=tk.LEFT, padx=3)
        make_button(controls, "Đổi độ khó", self._override_selected_suggestion).pack(side=tk.LEFT, padx=3)
        make_button(controls, "Lịch sử", self._show_classification_history).pack(side=tk.LEFT, padx=3)
        tk.Label(
            controls,
            text="*Điểm tin cậy do mô hình tự báo cáo, chưa hiệu chuẩn; không phải bằng chứng đúng.",
            fg=TEXT_SECONDARY,
        ).pack(side=tk.RIGHT)
        self._refresh_classification_review()

    def _refresh_classification_review(self) -> None:
        tree = getattr(self, "_review_tree", None)
        if not tree or not tree.winfo_exists():
            return

        def render(result: dict[str, Any]) -> None:
            if not tree.winfo_exists():
                return
            self._classification_suggestions = {
                int(item["id"]): item for item in result.get("items", [])
            }
            for item in tree.get_children():
                tree.delete(item)
            for suggestion in result.get("items", []):
                tree.insert(
                    "",
                    tk.END,
                    iid=str(suggestion["id"]),
                    values=(
                        suggestion["question_id"],
                        suggestion["suggested_difficulty"],
                        f"{suggestion['confidence_score']:.0f}",
                        suggestion["review_priority"],
                        suggestion.get("confirmed_difficulty") or "-",
                        "Đã xác nhận" if suggestion.get("review_status") == "REVIEWED" else "Chưa duyệt",
                        suggestion["content"],
                    ),
                    tags=(suggestion["review_priority"],),
                )

        run_async(
            self,
            lambda: self.client.request(ACTIONS.QUESTION_CLASSIFICATION_LIST, {}),
            render,
            lambda error: messagebox.showerror("Lỗi", format_err(error), parent=self),
        )

    def _show_suggestion_detail(self) -> None:
        selected = self._selected_suggestion_ids()
        if len(selected) != 1:
            return
        suggestion = getattr(self, "_classification_suggestions", {}).get(selected[0])
        if not suggestion:
            return
        analysis = suggestion.get("analysis", {})
        lines = [
            f"Câu hỏi #{suggestion['question_id']}",
            suggestion["content"],
            "",
            f"AI gợi ý: {suggestion['suggested_difficulty']}",
            f"Confidence: {suggestion['confidence_score']:.1f}/100 (điểm tự báo cáo, chưa hiệu chuẩn)",
            "",
            "Giải thích:",
            suggestion["explanation"],
            "",
            "Điểm mơ hồ:",
            *[f"- {value}" for value in suggestion.get("detected_ambiguities", [])],
            "",
            "Thông tin còn thiếu:",
            *[f"- {value}" for value in suggestion.get("missing_information", [])],
            "",
            f"Khái niệm: {', '.join(analysis.get('knowledge_topics', []))}",
            f"Cấp độ nhận thức: {analysis.get('cognitive_level', 'UNKNOWN')}",
            f"Model: {suggestion['model_version']}",
        ]
        show_text_modal(self._review_window, "Chi tiết gợi ý phân loại", "\n".join(lines))

    def _selected_suggestion_ids(self) -> list[int]:
        tree = getattr(self, "_review_tree", None)
        return [int(value) for value in tree.selection()] if tree else []

    def _confirm_selected_suggestions(self) -> None:
        suggestion_ids = self._selected_suggestion_ids()
        if not suggestion_ids:
            messagebox.showwarning("Duyệt độ khó", "Chọn ít nhất một gợi ý.", parent=self._review_window)
            return
        if not messagebox.askyesno(
            "Xác nhận phân loại",
            f"Bạn sắp xác nhận rõ {len(suggestion_ids)} gợi ý AI. Tiếp tục?",
            parent=self._review_window,
        ):
            return
        run_async(
            self._review_window,
            lambda: self.client.request(
                ACTIONS.QUESTION_CLASSIFICATION_BULK_CONFIRM,
                {"suggestion_ids": suggestion_ids},
            ),
            lambda result: (
                messagebox.showinfo(
                    "Đã xác nhận",
                    f"Đã xác nhận {result['confirmed_count']} câu hỏi.",
                    parent=self._review_window,
                ),
                self._refresh_classification_review(),
            ),
            lambda error: messagebox.showerror("Lỗi", format_err(error), parent=self._review_window),
        )

    def _override_selected_suggestion(self) -> None:
        suggestion_ids = self._selected_suggestion_ids()
        if len(suggestion_ids) != 1:
            messagebox.showwarning("Đổi độ khó", "Chọn đúng một gợi ý cần thay đổi.", parent=self._review_window)
            return
        difficulty = simpledialog.askstring(
            "Đổi độ khó",
            "Nhập mức đã xác nhận: de, tb, kho hoặc unknown",
            parent=self._review_window,
        )
        if difficulty is None:
            return
        difficulty = difficulty.strip().lower()
        if difficulty not in ("de", "tb", "kho", "unknown"):
            messagebox.showwarning("Đổi độ khó", "Mức độ không hợp lệ.", parent=self._review_window)
            return
        run_async(
            self._review_window,
            lambda: self.client.request(
                ACTIONS.QUESTION_CLASSIFICATION_REVIEW,
                {
                    "suggestion_id": suggestion_ids[0],
                    "confirmed_difficulty": difficulty,
                },
            ),
            lambda _: self._refresh_classification_review(),
            lambda error: messagebox.showerror("Lỗi", format_err(error), parent=self._review_window),
        )

    def _show_classification_history(self) -> None:
        suggestion_ids = self._selected_suggestion_ids()
        if len(suggestion_ids) != 1:
            messagebox.showwarning("Lịch sử", "Chọn một gợi ý để xem lịch sử.", parent=self._review_window)
            return
        suggestion_id = suggestion_ids[0]
        selected = self._review_tree.item(str(suggestion_id), "values")
        question_id = int(selected[0])

        def show(result: dict[str, Any]) -> None:
            lines = [
                f"{item.get('event_type', '')} | {item.get('action', '')} | "
                f"{item.get('difficulty', '')} | {item.get('detail', '')} | "
                f"{item.get('happened_at', '')}"
                for item in result.get("events", [])
            ]
            if not lines:
                lines = ["Chưa có lịch sử phân loại."]
            show_text_modal(self._review_window, "Lịch sử phân loại", "\n".join(lines))

        run_async(
            self._review_window,
            lambda: self.client.request(
                ACTIONS.QUESTION_CLASSIFICATION_HISTORY, {"question_id": question_id}
            ),
            show,
            lambda error: messagebox.showerror("Lỗi", format_err(error), parent=self._review_window),
        )

    def _set_manual_classification(self) -> None:
        selection = self.tree.selection()
        if len(selection) != 1:
            messagebox.showwarning("Xác nhận thủ công", "Chọn đúng một câu hỏi.", parent=self)
            return
        question_id = int(selection[0])
        difficulty = simpledialog.askstring(
            "Xác nhận thủ công",
            "Nhập độ khó đã được giảng viên xác nhận: de, tb, kho hoặc unknown",
            parent=self,
        )
        if difficulty is None:
            return
        difficulty = difficulty.strip().lower()
        if difficulty not in ("de", "tb", "kho", "unknown"):
            messagebox.showwarning("Xác nhận thủ công", "Mức độ không hợp lệ.", parent=self)
            return
        run_async(
            self,
            lambda: self.client.request(
                ACTIONS.QUESTION_CLASSIFICATION_MANUAL_SET,
                {
                    "question_id": question_id,
                    "confirmed_difficulty": difficulty,
                },
            ),
            lambda _: messagebox.showinfo(
                "Đã lưu", "Độ khó đã được giảng viên xác nhận.", parent=self
            ),
            lambda error: messagebox.showerror("Lỗi", format_err(error), parent=self),
        )

    def _add_question(self) -> None:
        sid = self._selected_subject_id()
        if sid:
            self._open_question_dialog(sid, None)

    def _edit_question(self) -> None:
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Vui lòng chọn câu hỏi cần sửa")
            return
        qid = int(sel[0])
        q = next((x for x in self._questions if x["id"] == qid), None)
        if q:
            self._open_question_dialog(q["subject_id"], q)

    def _open_question_dialog(self, subject_id: int, q: dict[str, Any] | None) -> None:
        dlg = tk.Toplevel(self)
        dlg.title("Thêm câu hỏi" if q is None else f"Sửa câu hỏi #{q['id']}")
        dlg.geometry("560x430")
        dlg.grab_set()

        v_topic = tk.StringVar(value=q["topic"] if q else "Chung")
        v_diff = tk.StringVar(value=q["difficulty"] if q else "de")
        tk.Label(dlg, text="Chủ đề:").grid(row=0, column=0, sticky=tk.W, padx=12, pady=6)
        ttk.Entry(dlg, textvariable=v_topic, width=30).grid(row=0, column=1, sticky=tk.W, padx=8, pady=6)
        tk.Label(dlg, text="Mức độ:").grid(row=1, column=0, sticky=tk.W, padx=12, pady=6)
        ttk.Combobox(dlg, textvariable=v_diff, values=["de", "tb", "kho"], state="readonly", width=10).grid(row=1, column=1, sticky=tk.W, padx=8, pady=6)

        tk.Label(dlg, text="Nội dung:").grid(row=2, column=0, sticky=tk.NW, padx=12, pady=6)
        txt_content = tk.Text(dlg, height=4, width=48)
        txt_content.grid(row=2, column=1, padx=8, pady=6)
        if q:
            txt_content.insert("1.0", q["content"])

        opts = q.get("options", []) if q else []
        opt_vars = []
        corr_var = tk.IntVar(value=1)
        for idx in range(4):
            lbl = ["A", "B", "C", "D"][idx]
            val = opts[idx]["content"] if idx < len(opts) else ""
            if idx < len(opts) and opts[idx].get("is_correct"):
                corr_var.set(idx + 1)
            tk.Radiobutton(dlg, text=f"Đáp án {lbl}", variable=corr_var, value=idx + 1).grid(row=3 + idx, column=0, sticky=tk.W, padx=12, pady=4)
            v = tk.StringVar(value=val)
            ttk.Entry(dlg, textvariable=v, width=48).grid(row=3 + idx, column=1, padx=8, pady=4)
            opt_vars.append(v)

        def _save() -> None:
            payload = {
                "subject_id": subject_id,
                "topic": v_topic.get().strip() or "Chung",
                "difficulty": v_diff.get(),
                "content": txt_content.get("1.0", tk.END).strip(),
                "options": [v.get().strip() for v in opt_vars],
                "correct_option": corr_var.get(),
            }
            if q is None:
                fn = lambda: self.client.request(ACTIONS.QUESTION_CREATE, payload)
            else:
                payload["question_id"] = q["id"]
                fn = lambda: self.client.request(ACTIONS.QUESTION_UPDATE, payload)
            run_async(
                dlg,
                fn,
                lambda _: (dlg.destroy(), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Lưu câu hỏi", command=_save).grid(row=7, column=1, sticky=tk.E, padx=10, pady=12)

    def _delete_question(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        qid = int(sel[0])
        if not messagebox.askyesno("Xác nhận", f"Xóa câu hỏi #{qid}?"):
            return
        run_async(self, lambda: self.client.request(ACTIONS.QUESTION_DELETE, {"question_id": qid}), lambda _: self.refresh())

    def _import_file(self) -> None:
        sid = self._selected_subject_id()
        if not sid:
            return
        path = filedialog.askopenfilename(
            title="Chọn file ngân hàng câu hỏi (.xlsx, .csv, .docx)",
            filetypes=[("Supported files", "*.xlsx *.csv *.docx")],
        )
        if not path:
            return

        self.prog_bar.pack(fill=tk.X, before=self.tree.master)
        self.prog["value"] = 0
        self.lbl_prog.configure(text="Đang đẩy câu hỏi trực tiếp vào ngân hàng môn...")

        def _on_progress(sent: int, total: int) -> None:
            pct = int((sent * 100) / max(1, total))
            self.after(0, lambda: (self.prog.configure(value=pct), self.lbl_prog.configure(text=f"Đang truyền: {pct}% ({sent}/{total} B)")))

        def _done(res: dict[str, Any]) -> None:
            self.prog_bar.pack_forget()
            msg = (
                f"Đã thêm trực tiếp vào ngân hàng câu hỏi (không cần duyệt)!\n"
                f"Tổng dòng đọc: {res.get('total_rows', 0)}\n"
                f"Đã nhập thành công: {res.get('imported', 0)}\n"
                f"Bỏ qua trùng lặp: {res.get('skipped_duplicates', 0)}\n"
                f"Số lỗi: {res.get('error_count', 0)}"
            )
            if res.get("errors"):
                msg += "\n\nChi tiết lỗi:\n" + "\n".join(str(x) for x in res["errors"][:12])
            messagebox.showinfo("Hoàn tất nhập câu hỏi", msg)
            self.refresh()

        run_async(
            self,
            lambda: self.client.upload_file(
                path,
                purpose="QUESTION_IMPORT",
                params={"subject_id": sid, "duplicate_mode": "skip"},
                progress_cb=_on_progress,
            ),
            _done,
            lambda e: (self.prog_bar.pack_forget(), messagebox.showerror("Lỗi nhập file", format_err(e))),
        )


class LecturerRequestsFrame(ttk.Frame):
    """Giảng viên gửi yêu cầu thi kèm ngân hàng câu hỏi tới Phòng Đào tạo."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._subjects: list[dict[str, Any]] = []
        self._requests: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)

        make_button(bar, "+ Đăng ký kỳ thi", self._create_request, variant="primary").pack(side=tk.LEFT, padx=(0, 6))
        self.btn_resubmit = make_button(bar, "Sửa & Gửi lại", self._edit_selected_request)
        self.btn_resubmit.pack(side=tk.LEFT, padx=4)
        self.btn_upload_bank = make_button(bar, "Tải ngân hàng câu hỏi", self._upload_bank)
        self.btn_upload_bank.pack(side=tk.LEFT, padx=4)
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT)

        self.tree = build_treeview(
            self,
            [
                ("id", "ID", 45),
                ("exam_term", "Kỳ thi", 170),
                ("subj", "Môn học", 145),
                ("class", "Lớp", 75),
                ("room", "Phòng học", 85),
                ("date", "Ngày thi", 125),
                ("dur", "Thời gian", 75),
                ("faculty", "Khoa", 125),
                ("status", "Trạng thái", 120),
                ("reason", "Ghi chú PĐT", 160),
            ],
            padx=10,
            pady=(0, 10),
        )
        self.tree.bind("<<TreeviewSelect>>", lambda *_: self._update_buttons())
        self.tree.bind("<Double-1>", lambda *_: self._edit_selected_request())

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_LIST, {}), lambda r: setattr(self, "_subjects", r.get("items", [])))
        run_async(self, lambda: self.client.request(ACTIONS.LIST_MY_REQUESTS, {}), self._render_requests)

    def _render_requests(self, res: dict[str, Any]) -> None:
        self._requests = res.get("items", [])
        for it in self.tree.get_children():
            self.tree.delete(it)
        for r in self._requests:
            dt = f"{r.get('suggested_exam_date') or ''} {r.get('suggested_start_time') or ''}".strip() or "-"
            self.tree.insert(
                "",
                tk.END,
                iid=str(r["id"]),
                values=(
                    r["id"],
                    r.get("exam_term") or r["title"],
                    r.get("subject_name", ""),
                    r.get("class_name") or "-",
                    r.get("room_name") or "-",
                    dt,
                    f"{r.get('duration_minutes', 0)} phút",
                    r.get("faculty") or "-",
                    r["status"],
                    r.get("reject_reason") or "",
                ),
            )
        self._update_buttons()

    def _selected_request(self) -> dict[str, Any] | None:
        sel = self.tree.selection()
        if not sel:
            return None
        rid = int(sel[0])
        return next((r for r in self._requests if r["id"] == rid), None)

    def _update_buttons(self) -> None:
        req = self._selected_request()
        self.btn_resubmit.configure(state=tk.NORMAL if (req and req.get("status") == "NHAP") else tk.DISABLED)
        self.btn_upload_bank.configure(
            state=tk.NORMAL if (req and req.get("status") in ("NHAP", "CHO_PDT_DUYET")) else tk.DISABLED
        )

    def _send_bank_file(self, request: dict[str, Any], path: str) -> dict[str, Any]:
        result = self.client.upload_file(
            path,
            purpose="UPLOAD_BANK",
            params={"subject_id": request["subject_id"], "request_id": request["id"]},
        )
        if not result.get("verified"):
            errors = "; ".join(str(item) for item in result.get("errors", []))
            raise ValueError(f"Không thể xác minh ngân hàng câu hỏi: {errors or 'file không hợp lệ'}")
        linked = int(result.get("linked_questions", 0))
        required = int(request.get("expected_question_count", DEFAULT_EXAM_QUESTIONS))
        if linked < required:
            raise ValueError(f"Ngân hàng hiện có {linked}/{required} câu; hãy bổ sung đủ số câu yêu cầu.")
        return result

    def _upload_bank(self) -> None:
        request = self._selected_request()
        if not request:
            return
        path = filedialog.askopenfilename(
            title="Chọn ngân hàng câu hỏi cho yêu cầu",
            filetypes=[("Supported files", "*.xlsx *.csv *.docx")],
        )
        if not path:
            return
        run_async(
            self,
            lambda: self._send_bank_file(request, path),
            lambda result: (
                messagebox.showinfo(
                    "Đã tải ngân hàng",
                    f"Yêu cầu #{request['id']} hiện có {result['linked_questions']} câu hỏi.",
                    parent=self,
                ),
                self.refresh(),
            ),
            lambda exc: messagebox.showerror("Lỗi tải ngân hàng", format_err(exc), parent=self),
        )

    def _create_request(self) -> None:
        if not self._subjects:
            messagebox.showwarning("Chú ý", "Chưa có môn học")
            return
        self._open_request_dialog(None)

    def _edit_selected_request(self) -> None:
        req = self._selected_request()
        if not req:
            messagebox.showwarning("Chú ý", "Vui lòng chọn một đăng ký kỳ thi trong bảng")
            return
        if req.get("status") != "NHAP":
            messagebox.showinfo("Thông báo", "Chỉ có thể chỉnh sửa đăng ký ở trạng thái NHAP (bị PĐT trả lại).")
            return
        self._open_request_dialog(req)

    def _open_request_dialog(self, request: dict[str, Any] | None) -> None:
        user = self.client.user or {}
        uid = user.get("id")
        mine_subjs = [s for s in self._subjects if s.get("lecturer_id") == uid]
        subj_pool = mine_subjs if mine_subjs else self._subjects
        subject_options = [f"{s['id']} - {s['code']} ({s['name']})" for s in subj_pool]
        default_subj = subject_options[0]
        if request:
            default_subj = next((o for o in subject_options if o.startswith(f"{request['subject_id']} - ")), subject_options[0])

        dlg = tk.Toplevel(self)
        dlg.title("Đăng ký kỳ thi" if request is None else f"Chỉnh sửa đăng ký #{request['id']}")
        dlg.geometry("580x460")
        dlg.grab_set()

        v_lecturer = tk.StringVar(value=(request.get("lecturer_name") if request else "") or user.get("full_name", ""))
        v_faculty = tk.StringVar(value=(request.get("faculty") if request else "") or user.get("faculty", "Công nghệ thông tin"))
        v_subject = tk.StringVar(value=default_subj)
        v_term = tk.StringVar(value=(request.get("exam_term") or request.get("title", "Thi cuối kỳ HK1")) if request else "Thi cuối kỳ HK1")
        v_class = tk.StringVar(value=request.get("class_name", "21CT1") if request else "21CT1")
        v_room = tk.StringVar(value=request.get("room_name", "PM-301") if request else "PM-301")
        v_date = tk.StringVar(value=request.get("suggested_exam_date", datetime.now().strftime("%Y-%m-%d")) if request else datetime.now().strftime("%Y-%m-%d"))
        v_time = tk.StringVar(value=request.get("suggested_start_time", "08:00") if request else "08:00")
        v_dur = tk.StringVar(value=str(request.get("duration_minutes", DEFAULT_EXAM_DURATION_MINUTES)) if request else str(DEFAULT_EXAM_DURATION_MINUTES))
        v_notes = tk.StringVar(value=request.get("notes", "") if request else "")
        v_bank_file = tk.StringVar()

        form = tk.Frame(dlg, padx=14, pady=10)
        form.pack(fill=tk.BOTH, expand=True)

        row_idx = 0
        if request and request.get("reject_reason"):
            tk.Label(form, text=f"Lý do trả lại: {request['reject_reason']}", fg="#DC2626", wraplength=500).grid(
                row=row_idx, column=0, columnspan=4, sticky=tk.W, pady=(0, 6)
            )
            row_idx += 1

        fields = [
            ("Tên Giảng viên:", v_lecturer, "Khoa:", v_faculty),
            ("Lớp:", v_class, "Phòng học:", v_room),
            ("Ngày thi (YYYY-MM-DD):", v_date, "Giờ thi (HH:MM):", v_time),
        ]

        tk.Label(form, text="Môn học:").grid(row=row_idx, column=0, sticky=tk.W, pady=5)
        ttk.Combobox(form, textvariable=v_subject, values=subject_options, state="readonly").grid(
            row=row_idx, column=1, columnspan=3, sticky=tk.EW, padx=(6, 0), pady=5
        )
        row_idx += 1

        tk.Label(form, text="Kỳ thi:").grid(row=row_idx, column=0, sticky=tk.W, pady=5)
        ttk.Entry(form, textvariable=v_term).grid(row=row_idx, column=1, columnspan=3, sticky=tk.EW, padx=(6, 0), pady=5)
        row_idx += 1

        for l1, var1, l2, var2 in fields:
            tk.Label(form, text=l1).grid(row=row_idx, column=0, sticky=tk.W, pady=5)
            ttk.Entry(form, textvariable=var1, width=18).grid(row=row_idx, column=1, sticky=tk.EW, padx=6, pady=5)
            tk.Label(form, text=l2).grid(row=row_idx, column=2, sticky=tk.W, padx=(8, 0), pady=5)
            ttk.Entry(form, textvariable=var2, width=18).grid(row=row_idx, column=3, sticky=tk.EW, padx=(6, 0), pady=5)
            row_idx += 1

        tk.Label(form, text="Thời gian làm bài (phút):").grid(row=row_idx, column=0, sticky=tk.W, pady=5)
        ttk.Entry(form, textvariable=v_dur, width=10).grid(row=row_idx, column=1, sticky=tk.W, padx=6, pady=5)
        row_idx += 1

        tk.Label(form, text="Ghi chú:").grid(row=row_idx, column=0, sticky=tk.W, pady=5)
        ttk.Entry(form, textvariable=v_notes).grid(row=row_idx, column=1, columnspan=3, sticky=tk.EW, padx=(6, 0), pady=5)
        row_idx += 1

        tk.Label(form, text="Ngân hàng câu hỏi:").grid(row=row_idx, column=0, sticky=tk.W, pady=5)
        ttk.Entry(form, textvariable=v_bank_file).grid(row=row_idx, column=1, columnspan=2, sticky=tk.EW, padx=6, pady=5)

        def _choose_bank_file() -> None:
            path = filedialog.askopenfilename(
                title="Chọn ngân hàng câu hỏi",
                filetypes=[("Supported files", "*.xlsx *.csv *.docx")],
            )
            if path:
                v_bank_file.set(path)

        make_button(form, "Chọn file", _choose_bank_file).grid(row=row_idx, column=3, sticky=tk.E, padx=6, pady=5)
        row_idx += 1

        form.grid_columnconfigure(1, weight=1)
        form.grid_columnconfigure(3, weight=1)

        def _submit(resubmit: bool) -> None:
            try:
                dur = int(v_dur.get())
            except ValueError:
                messagebox.showerror("Lỗi", "Thời gian làm bài phải là số nguyên.", parent=dlg)
                return
            bank_path = v_bank_file.get().strip()
            if request is None and not bank_path:
                messagebox.showerror("Thiếu ngân hàng", "Vui lòng chọn file ngân hàng câu hỏi trước khi gửi yêu cầu.", parent=dlg)
                return
            term = v_term.get().strip()
            payload = {
                "subject_id": int(v_subject.get().split(" - ")[0]),
                "title": term,
                "exam_term": term,
                "lecturer_name": v_lecturer.get().strip(),
                "faculty": v_faculty.get().strip(),
                "class_name": v_class.get().strip(),
                "room_name": v_room.get().strip(),
                "suggested_exam_date": v_date.get().strip(),
                "suggested_start_time": v_time.get().strip() or "08:00",
                "duration_minutes": dur,
                "semester": "1",
                "academic_year": "2025-2026",
                "expected_student_count": 40,
                "expected_question_count": DEFAULT_EXAM_QUESTIONS,
                "expected_paper_count": 4,
                "exam_type": "TRAC_NGHIEM",
                "notes": v_notes.get().strip(),
            }
            if request is None:
                def _create_and_upload() -> dict[str, Any]:
                    created = self.client.request(ACTIONS.CREATE_EXAM_REQUEST, payload)
                    try:
                        self._send_bank_file(
                            {
                                "id": created["id"],
                                "subject_id": payload["subject_id"],
                                "expected_question_count": payload["expected_question_count"],
                            },
                            bank_path,
                        )
                    except Exception as exc:
                        raise _RequestBankUploadError(created["id"], exc) from exc
                    return created

                def _create_error(exc: Exception) -> None:
                    messagebox.showerror("Lỗi gửi yêu cầu", format_err(exc), parent=dlg)
                    if isinstance(exc, _RequestBankUploadError):
                        dlg.destroy()
                        self.refresh()

                run_async(
                    dlg,
                    _create_and_upload,
                    lambda r: (
                        dlg.destroy(),
                        messagebox.showinfo(
                            "Đã gửi đăng ký",
                            f"Yêu cầu #{r['id']} và ngân hàng câu hỏi đã gửi tới Phòng Đào tạo xét duyệt.",
                        ),
                        self.refresh(),
                    ),
                    _create_error,
                )
            else:
                payload["request_id"] = request["id"]

                def _work() -> dict[str, Any]:
                    res = self.client.request(ACTIONS.UPDATE_EXAM_REQUEST, payload)
                    if bank_path:
                        self._send_bank_file(request, bank_path)
                    if resubmit:
                        return self.client.request(ACTIONS.RESUBMIT_EXAM_REQUEST, {"request_id": request["id"]})
                    return res

                run_async(
                    dlg,
                    _work,
                    lambda _: (dlg.destroy(), self.refresh()),
                    lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
                )

        btns = tk.Frame(form, pady=10)
        btns.grid(row=row_idx, column=0, columnspan=4, sticky=tk.E)
        if request is None:
            ttk.Button(btns, text="Gửi Phòng Đào tạo", command=lambda: _submit(True)).pack(side=tk.RIGHT)
        else:
            ttk.Button(btns, text="Lưu nháp", command=lambda: _submit(False)).pack(side=tk.LEFT, padx=4)
            ttk.Button(btns, text="Lưu & Gửi lại", command=lambda: _submit(True)).pack(side=tk.LEFT, padx=4)


class TrainingRequestApprovalFrame(ttk.Frame):
    """Phòng Đào tạo: Xét duyệt mọi yêu cầu đăng ký kỳ thi."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._items: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)

        self.btn_approve = make_button(bar, "✔ Duyệt đăng ký", self._approve, variant="success")
        self.btn_approve.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_return = make_button(bar, "Trả lại sửa", self._return_request, variant="warning")
        self.btn_return.pack(side=tk.LEFT, padx=4)
        self.btn_reject = make_button(bar, "Từ chối", self._reject, variant="danger")
        self.btn_reject.pack(side=tk.LEFT, padx=4)
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT)

        self.tree = build_treeview(
            self,
            [
                ("id", "ID", 45),
                ("term", "Kỳ thi", 170),
                ("subj", "Môn học", 150),
                ("lecturer", "Giảng viên", 145),
                ("faculty", "Khoa", 125),
                ("class", "Lớp", 75),
                ("room", "Phòng", 80),
                ("date", "Ngày thi", 120),
                ("dur", "Phút", 55),
                ("status", "Trạng thái", 115),
            ],
            padx=10,
            pady=(0, 6),
        )
        self.tree.bind("<<TreeviewSelect>>", lambda *_: self._on_select())

        self.lbl_detail = tk.Label(
            self,
            text="Chọn một đăng ký kỳ thi để xem thông tin chi tiết.",
            bg=BG_SURFACE,
            fg=TEXT_SECONDARY,
            anchor="w",
            justify=tk.LEFT,
            padx=12,
            pady=8,
            highlightbackground=BORDER_COLOR,
            highlightthickness=1,
        )
        self.lbl_detail.pack(fill=tk.X, padx=10, pady=(0, 10))

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.LIST_PENDING_EXAMS, {}), self._render)

    def _render(self, res: dict[str, Any]) -> None:
        self._items = res.get("items", [])
        for it in self.tree.get_children():
            self.tree.delete(it)
        for r in self._items:
            dt = f"{r.get('suggested_exam_date') or ''} {r.get('suggested_start_time') or ''}".strip() or "-"
            self.tree.insert("", tk.END, iid=str(r["id"]), values=(
                r["id"],
                r.get("exam_term") or r["title"],
                f"{r.get('subject_code', '')} - {r.get('subject_name', '')}",
                r.get("lecturer_name") or r.get("created_name", ""),
                r.get("faculty") or "-",
                r.get("class_name") or "-",
                r.get("room_name") or "-",
                dt,
                r.get("duration_minutes", 0),
                r["status"],
            ))
        self._on_select()

    def _selected(self) -> dict[str, Any] | None:
        sel = self.tree.selection()
        if not sel:
            return None
        rid = int(sel[0])
        return next((x for x in self._items if x["id"] == rid), None)

    def _on_select(self) -> None:
        row = self._selected()
        can_act = bool(row and row.get("status") == "CHO_PDT_DUYET")
        state = tk.NORMAL if can_act else tk.DISABLED
        for btn in (self.btn_approve, self.btn_return, self.btn_reject):
            btn.configure(state=state)
        if not row:
            self.lbl_detail.configure(text="Chọn một đăng ký kỳ thi để xem thông tin chi tiết.")
            return
        self.lbl_detail.configure(
            text=(
                f"GV: {row.get('lecturer_name') or row.get('created_name', '')}  |  Khoa: {row.get('faculty') or '-'}  |  "
                f"Lớp: {row.get('class_name') or '-'}  |  Phòng: {row.get('room_name') or '-'}  |  "
                f"Thời gian: {row.get('duration_minutes', 0)} phút  |  Ghi chú: {row.get('notes') or 'Không có'}"
            )
        )

    def _approve(self) -> None:
        row = self._selected()
        if row:
            run_async(self, lambda: self.client.request(ACTIONS.APPROVE_EXAM, {"request_id": row["id"]}), lambda _: self.refresh())

    def _return_request(self) -> None:
        row = self._selected()
        if not row:
            return
        reason = simpledialog.askstring("Trả lại đăng ký", "Nhập lý do yêu cầu giảng viên chỉnh sửa:", parent=self)
        if reason and reason.strip():
            run_async(
                self,
                lambda: self.client.request(ACTIONS.RETURN_EXAM_REQUEST, {"request_id": row["id"], "reason": reason.strip()}),
                lambda _: self.refresh(),
            )

    def _reject(self) -> None:
        row = self._selected()
        if not row:
            return
        reason = simpledialog.askstring("Từ chối đăng ký", "Nhập lý do từ chối:", parent=self)
        if reason and reason.strip():
            run_async(
                self,
                lambda: self.client.request(ACTIONS.REJECT_EXAM, {"request_id": row["id"], "reason": reason.strip()}),
                lambda _: self.refresh(),
            )


class TrainingSubjectExamApprovalFrame(ttk.Frame):
    """Phòng Đào tạo: Xét duyệt các đề thi do Khoa khởi tạo."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._exams: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)

        self.btn_approve = make_button(bar, "✔ Duyệt đề thi", self._approve_exam, variant="success")
        self.btn_approve.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_return = make_button(bar, "Trả lại Khoa", self._return_exam, variant="danger")
        self.btn_return.pack(side=tk.LEFT, padx=4)
        make_button(bar, "Xem nội dung đề", self._view_detail, variant="primary").pack(side=tk.LEFT, padx=(10, 4))
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT)

        self.tree = build_treeview(
            self,
            [
                ("id", "ID", 45),
                ("subj", "Môn học", 170),
                ("title", "Tên đề thi", 250),
                ("q", "Số câu", 65),
                ("codes", "Số mã đề", 75),
                ("dur", "Phút", 60),
                ("creator", "Người tạo", 140),
                ("status", "Trạng thái", 130),
                ("note", "Ghi chú duyệt", 180),
            ],
            padx=10,
            pady=(0, 10),
        )
        self.tree.bind("<<TreeviewSelect>>", lambda *_: self._update_buttons())
        self.tree.bind("<Double-1>", lambda *_: self._view_detail())

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.EXAM_LIST, {}), self._render)

    def _render(self, res: dict[str, Any]) -> None:
        self._exams = res.get("items", [])
        for it in self.tree.get_children():
            self.tree.delete(it)
        for e in self._exams:
            self.tree.insert("", tk.END, iid=str(e["id"]), values=(
                e["id"],
                f"{e.get('subject_code', '')} - {e.get('subject_name', '')}",
                e["title"],
                e["total_questions"],
                e.get("code_count", 0),
                e["duration_minutes"],
                e.get("creator_name") or "-",
                e["status"],
                e.get("review_note") or "",
            ))
        self._update_buttons()

    def _selected(self) -> dict[str, Any] | None:
        sel = self.tree.selection()
        if not sel:
            return None
        eid = int(sel[0])
        return next((x for x in self._exams if x["id"] == eid), None)

    def _update_buttons(self) -> None:
        ex = self._selected()
        can_act = bool(ex and ex.get("status") == "PENDING_REVIEW")
        state = tk.NORMAL if can_act else tk.DISABLED
        self.btn_approve.configure(state=state)
        self.btn_return.configure(state=state)

    def _view_detail(self) -> None:
        ex = self._selected()
        if not ex:
            messagebox.showwarning("Chú ý", "Chọn 1 đề thi để xem")
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.EXAM_DETAIL, {"exam_id": ex["id"]}),
            lambda d: show_text_modal(self, f"Chi tiết đề #{ex['id']}", _format_exam_detail(d)),
        )

    def _approve_exam(self) -> None:
        ex = self._selected()
        if not ex:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.APPROVE_SUBJECT_EXAM, {"exam_id": ex["id"]}),
            lambda _: (messagebox.showinfo("Đã duyệt", "Đề thi đã được Phòng Đào tạo phê duyệt."), self.refresh()),
        )

    def _return_exam(self) -> None:
        ex = self._selected()
        if not ex:
            return
        reason = simpledialog.askstring("Trả đề về Khoa", "Nhập lý do trả đề:", parent=self)
        if reason and reason.strip():
            run_async(
                self,
                lambda: self.client.request(ACTIONS.RETURN_SUBJECT_EXAM, {"exam_id": ex["id"], "reason": reason.strip()}),
                lambda _: self.refresh(),
            )


class FacultySubjectBankFrame(ttk.Frame):
    """Khoa - Tab 1: Quản lý môn học theo giảng viên, xem ngân hàng câu hỏi, 3 cột Excel (Dễ/Vừa/Khó) & Tạo đề ngẫu nhiên 30 câu (4 mã đề)."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._subjects: list[dict[str, Any]] = []
        self._lecturers: list[dict[str, Any]] = []
        self._file_de = ""
        self._file_tb = ""
        self._file_kho = ""
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # Trái: Quản lý Môn học theo Giảng viên
        left = ttk.LabelFrame(pane, text="Môn học theo Giảng viên (nhấn để xem ngân hàng câu hỏi)")
        pane.add(left, weight=2)

        lbar = tk.Frame(left, bg=BG_APP, padx=6, pady=6)
        lbar.pack(fill=tk.X)
        make_button(lbar, "+ Thêm môn", self._add_subject, variant="success").pack(side=tk.LEFT, padx=(0, 4))
        make_button(lbar, "Sửa", self._edit_subject).pack(side=tk.LEFT, padx=4)
        make_button(lbar, "Xóa", self._delete_subject, variant="danger").pack(side=tk.LEFT, padx=4)
        make_button(lbar, "↻", self.refresh, padx=8, pady=4).pack(side=tk.RIGHT)

        self.tree_subj = build_treeview(
            left,
            [
                ("id", "ID", 40),
                ("code", "Mã môn", 70),
                ("name", "Tên môn học", 165),
                ("lecturer", "Giảng viên", 130),
                ("qcnt", "Số câu", 60),
            ],
            padx=6,
            pady=(0, 6),
        )
        self.tree_subj.bind("<<TreeviewSelect>>", lambda *_: self._load_subject_questions())

        # Phải: Ngân hàng câu hỏi + 3 cột Excel Dễ/Vừa/Khó + Tạo đề ngẫu nhiên
        right = ttk.Frame(pane)
        pane.add(right, weight=3)

        qbox = ttk.LabelFrame(right, text="Ngân hàng câu hỏi của môn đang chọn")
        qbox.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        qbar = tk.Frame(qbox, bg=BG_APP, padx=6, pady=6)
        qbar.pack(fill=tk.X)
        self.lbl_subj_title = tk.Label(qbar, text="Chưa chọn môn", font=("Segoe UI", 9, "bold"), fg=BG_HEADER, bg=BG_APP)
        self.lbl_subj_title.pack(side=tk.LEFT)

        make_button(
            qbar,
            "🎲 Tạo đề ngẫu nhiên (30 câu · 4 mã đề)",
            self._generate_random_4_codes,
            variant="success",
        ).pack(side=tk.RIGHT)

        self.tree_q = build_treeview(
            qbox,
            [
                ("id", "ID", 45),
                ("diff", "Mức độ", 65),
                ("topic", "Chủ đề", 110),
                ("content", "Nội dung câu hỏi", 360),
            ],
            height=8,
            padx=6,
            pady=(0, 6),
        )

        # Khối 3 cột Excel tương ứng 3 mức độ: Dễ / Vừa / Khó
        excel_box = ttk.LabelFrame(right, text="Tạo đề thi từ 3 file Excel (Mức độ Dễ · Vừa · Khó)")
        excel_box.pack(fill=tk.X)

        grid = tk.Frame(excel_box, bg=BG_APP, padx=8, pady=8)
        grid.pack(fill=tk.X)

        self.lbl_de = tk.Label(grid, text="Chưa chọn file", fg=TEXT_SECONDARY, bg=BG_SURFACE, relief=tk.SOLID, bd=1, padx=6, pady=4, anchor="w")
        self.lbl_tb = tk.Label(grid, text="Chưa chọn file", fg=TEXT_SECONDARY, bg=BG_SURFACE, relief=tk.SOLID, bd=1, padx=6, pady=4, anchor="w")
        self.lbl_kho = tk.Label(grid, text="Chưa chọn file", fg=TEXT_SECONDARY, bg=BG_SURFACE, relief=tk.SOLID, bd=1, padx=6, pady=4, anchor="w")

        col_specs = [
            (0, "Cột 1: File Mức độ Dễ", "de", self.lbl_de),
            (1, "Cột 2: File Mức độ Vừa", "tb", self.lbl_tb),
            (2, "Cột 3: File Mức độ Khó", "kho", self.lbl_kho),
        ]
        for col_idx, heading, level, lbl_widget in col_specs:
            tk.Label(grid, text=heading, font=("Segoe UI", 9, "bold"), bg=BG_APP).grid(row=0, column=col_idx, sticky=tk.W, padx=4)
            lbl_widget.grid(row=1, column=col_idx, sticky=tk.EW, padx=4, pady=4)
            make_button(grid, "Chọn file Excel...", lambda lv=level: self._pick_level_file(lv)).grid(
                row=2, column=col_idx, sticky=tk.EW, padx=4, pady=(0, 4)
            )
            grid.grid_columnconfigure(col_idx, weight=1)

        action_row = tk.Frame(excel_box, bg=BG_APP, padx=10, pady=6)
        action_row.pack(fill=tk.X)
        make_button(
            action_row,
            "Quét 3 file Excel & Sinh đề thi (4 mã đề)",
            self._scan_three_files_and_create,
            variant="primary",
        ).pack(side=tk.RIGHT)

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.USER_LIST, {"role": ROLE_GIANG_VIEN, "page_size": 200}), lambda r: setattr(self, "_lecturers", r.get("items", [])))
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_LIST, {}), self._render_subjects)

    def _render_subjects(self, res: dict[str, Any]) -> None:
        self._subjects = res.get("items", [])
        sel_before = self.tree_subj.selection()
        for it in self.tree_subj.get_children():
            self.tree_subj.delete(it)
        for s in self._subjects:
            self.tree_subj.insert("", tk.END, iid=str(s["id"]), values=(
                s["id"], s["code"], s["name"], s.get("lecturer_name") or "(Chưa gán)", s["question_count"],
            ))
        if sel_before and self.tree_subj.exists(sel_before[0]):
            self.tree_subj.selection_set(sel_before[0])
        elif self._subjects:
            self.tree_subj.selection_set(str(self._subjects[0]["id"]))
        self._load_subject_questions()

    def _selected_subject(self) -> dict[str, Any] | None:
        sel = self.tree_subj.selection()
        if not sel:
            return None
        sid = int(sel[0])
        return next((s for s in self._subjects if s["id"] == sid), None)

    def _load_subject_questions(self) -> None:
        subj = self._selected_subject()
        for it in self.tree_q.get_children():
            self.tree_q.delete(it)
        if not subj:
            self.lbl_subj_title.configure(text="Chưa chọn môn")
            return
        self.lbl_subj_title.configure(
            text=f"{subj['code']} - {subj['name']} (GV: {subj.get('lecturer_name') or '-'}) · {subj['question_count']} câu"
        )
        run_async(
            self,
            lambda: self.client.request(ACTIONS.QUESTION_LIST, {"subject_id": subj["id"], "page_size": 200}),
            self._render_questions,
        )

    def _render_questions(self, res: dict[str, Any]) -> None:
        for it in self.tree_q.get_children():
            self.tree_q.delete(it)
        for q in res.get("items", []):
            self.tree_q.insert("", tk.END, values=(q["id"], q["difficulty"], q["topic"], q["content"]))

    def _add_subject(self) -> None:
        self._open_subject_dialog(None)

    def _edit_subject(self) -> None:
        subj = self._selected_subject()
        if subj:
            self._open_subject_dialog(subj)

    def _open_subject_dialog(self, subj: dict[str, Any] | None) -> None:
        dlg = tk.Toplevel(self)
        dlg.title("Thêm môn học" if subj is None else f"Sửa môn {subj['code']}")
        dlg.geometry("430x240")
        dlg.grab_set()

        lec_opts = ["0 - (Chưa phân công)"] + [f"{l['id']} - {l['full_name']} ({l['username']})" for l in self._lecturers]
        cur_lec = lec_opts[0]
        if subj and subj.get("lecturer_id"):
            cur_lec = next((o for o in lec_opts if o.startswith(f"{subj['lecturer_id']} - ")), lec_opts[0])

        v_code = tk.StringVar(value=subj["code"] if subj else "")
        v_name = tk.StringVar(value=subj["name"] if subj else "")
        v_credits = tk.StringVar(value=str(subj["credits"]) if subj else "3")
        v_lec = tk.StringVar(value=cur_lec)

        tk.Label(dlg, text="Mã môn:").grid(row=0, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Entry(dlg, textvariable=v_code, width=28).grid(row=0, column=1, padx=8, pady=7)
        tk.Label(dlg, text="Tên môn học:").grid(row=1, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Entry(dlg, textvariable=v_name, width=28).grid(row=1, column=1, padx=8, pady=7)
        tk.Label(dlg, text="Số tín chỉ:").grid(row=2, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Entry(dlg, textvariable=v_credits, width=10).grid(row=2, column=1, sticky=tk.W, padx=8, pady=7)
        tk.Label(dlg, text="Giảng viên phụ trách:").grid(row=3, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Combobox(dlg, textvariable=v_lec, values=lec_opts, state="readonly", width=26).grid(row=3, column=1, padx=8, pady=7)

        def _save() -> None:
            try:
                credits = int(v_credits.get())
            except ValueError:
                messagebox.showerror("Lỗi", "Số tín chỉ phải là số nguyên", parent=dlg)
                return
            lec_id = int(v_lec.get().split(" - ", 1)[0])
            payload = {
                "code": v_code.get().strip(),
                "name": v_name.get().strip(),
                "credits": credits,
                "lecturer_id": lec_id if lec_id > 0 else None,
            }
            if subj is None:
                fn = lambda: self.client.request(ACTIONS.SUBJECT_CREATE, payload)
            else:
                payload["subject_id"] = subj["id"]
                fn = lambda: self.client.request(ACTIONS.SUBJECT_UPDATE, payload)
            run_async(
                dlg,
                fn,
                lambda _: (dlg.destroy(), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Lưu", command=_save).grid(row=4, column=1, sticky=tk.E, padx=8, pady=12)

    def _delete_subject(self) -> None:
        subj = self._selected_subject()
        if not subj:
            return
        if not messagebox.askyesno("Xác nhận", f"Xóa môn '{subj['code']} - {subj['name']}'?"):
            return
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_DELETE, {"subject_id": subj["id"]}), lambda _: self.refresh())

    def _pick_level_file(self, level: str) -> None:
        path = filedialog.askopenfilename(title=f"Chọn file Excel câu hỏi ({level.upper()})", filetypes=[("Excel/CSV", "*.xlsx *.csv")])
        if not path:
            return
        name = path.replace("\\", "/").rsplit("/", 1)[-1]
        if level == "de":
            self._file_de = path
            self.lbl_de.configure(text=name)
        elif level == "tb":
            self._file_tb = path
            self.lbl_tb.configure(text=name)
        else:
            self._file_kho = path
            self.lbl_kho.configure(text=name)

    def _scan_three_files_and_create(self) -> None:
        subj = self._selected_subject()
        if not subj:
            messagebox.showwarning("Chú ý", "Chọn 1 môn học ở bảng bên trái trước.")
            return
        files = [(lv, p) for lv, p in (("de", self._file_de), ("tb", self._file_tb), ("kho", self._file_kho)) if p]
        if not files:
            messagebox.showwarning("Chưa chọn file", "Hãy chọn ít nhất 1 file Excel (khuyến nghị đủ 3 file Dễ, Vừa, Khó).")
            return

        title = simpledialog.askstring(
            "Tên đề thi",
            "Nhập tên bộ đề thi sẽ lưu vào ngân hàng đề của môn:",
            initialvalue=f"Đề thi {subj['name']} (3 mức độ)",
            parent=self,
        )
        if not title:
            return

        def _work() -> dict[str, Any]:
            all_qids: list[int] = []
            total_imp = 0
            for lv, path in files:
                res = self.client.upload_file(
                    path,
                    purpose="QUESTION_IMPORT",
                    params={"subject_id": subj["id"], "duplicate_mode": "skip", "forced_difficulty": lv},
                )
                total_imp += int(res.get("imported", 0))
                all_qids.extend(res.get("question_ids", []))
            if not all_qids:
                raise ValueError("Không đọc được câu hỏi hợp lệ nào từ các file đã chọn.")
            gen = self.client.request(
                ACTIONS.GENERATE_SUBJECT_EXAMS,
                {
                    "subject_id": subj["id"],
                    "title": title.strip(),
                    "question_count": min(DEFAULT_EXAM_QUESTIONS, len(all_qids)),
                    "code_count": 4,
                    "question_ids": all_qids,
                },
            )
            gen["imported_new"] = total_imp
            return gen

        run_async(
            self,
            _work,
            lambda r: (
                messagebox.showinfo(
                    "Đã quét 3 file & Sinh đề",
                    f"Đã tạo đề #{r['exam_id']} ({r['total_questions']} câu)\n"
                    f"4 mã đề: {', '.join(r['codes'])}\n"
                    f"Đã lưu vào Ngân hàng đề của môn {subj['code']}.",
                ),
                self.refresh(),
            ),
        )

    def _generate_random_4_codes(self) -> None:
        subj = self._selected_subject()
        if not subj:
            messagebox.showwarning("Chú ý", "Chọn 1 môn học ở bảng bên trái trước.")
            return
        title = simpledialog.askstring(
            "Tạo đề ngẫu nhiên (30 câu · 4 mã đề)",
            "Nhập tên đề thi:",
            initialvalue=f"Đề thi ngẫu nhiên {subj['name']}",
            parent=self,
        )
        if not title:
            return
        run_async(
            self,
            lambda: self.client.request(
                ACTIONS.GENERATE_SUBJECT_EXAMS,
                {
                    "subject_id": subj["id"],
                    "title": title.strip(),
                    "question_count": DEFAULT_EXAM_QUESTIONS,
                    "code_count": 4,
                },
            ),
            lambda r: (
                messagebox.showinfo(
                    "Đã tạo 4 mã đề",
                    f"Đã xáo trộn {r['total_questions']} câu thành 4 mã đề: {', '.join(r['codes'])}\n"
                    f"Đã lưu vào Ngân hàng đề môn {subj['code']}.",
                ),
                self.refresh(),
            ),
        )


class FacultyExamBankFrame(ttk.Frame):
    """Khoa - Tab 2: Quản lý ngân hàng đề theo từng môn, xem lại đề đã tạo & gửi Phòng Đào tạo duyệt."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._subjects: list[dict[str, Any]] = []
        self._exams: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        left = ttk.LabelFrame(pane, text="Danh sách Môn học")
        pane.add(left, weight=1)
        self.tree_subj = build_treeview(
            left,
            [("id", "ID", 40), ("code", "Mã môn", 70), ("name", "Tên môn học", 180), ("ecnt", "Số đề", 60)],
            padx=6,
            pady=6,
        )
        self.tree_subj.bind("<<TreeviewSelect>>", lambda *_: self._load_subject_exams())

        right = ttk.LabelFrame(pane, text="Ngân hàng đề của môn đang chọn")
        pane.add(right, weight=2)
        bar = tk.Frame(right, bg=BG_APP, padx=6, pady=6)
        bar.pack(fill=tk.X)
        make_button(bar, "Xem chi tiết đề", self._view_detail, variant="primary").pack(side=tk.LEFT, padx=(0, 4))
        self.btn_send_pdt = make_button(bar, "Gửi Phòng Đào tạo duyệt", self._submit_to_pdt, variant="success")
        self.btn_send_pdt.pack(side=tk.LEFT, padx=4)
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT)

        self.tree_exams = build_treeview(
            right,
            [
                ("id", "ID", 45),
                ("title", "Tên đề thi", 220),
                ("q", "Số câu", 60),
                ("codes", "Mã đề", 60),
                ("dur", "Phút", 55),
                ("status", "Trạng thái", 125),
                ("note", "Ghi chú PĐT", 160),
            ],
            padx=6,
            pady=(0, 6),
        )
        self.tree_exams.bind("<<TreeviewSelect>>", lambda *_: self._update_buttons())
        self.tree_exams.bind("<Double-1>", lambda *_: self._view_detail())

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_LIST, {}), self._render_subjects)

    def _render_subjects(self, res: dict[str, Any]) -> None:
        self._subjects = res.get("items", [])
        sel_before = self.tree_subj.selection()
        for it in self.tree_subj.get_children():
            self.tree_subj.delete(it)
        for s in self._subjects:
            self.tree_subj.insert("", tk.END, iid=str(s["id"]), values=(
                s["id"], s["code"], s["name"], s.get("exam_count", 0),
            ))
        if sel_before and self.tree_subj.exists(sel_before[0]):
            self.tree_subj.selection_set(sel_before[0])
        elif self._subjects:
            self.tree_subj.selection_set(str(self._subjects[0]["id"]))
        self._load_subject_exams()

    def _load_subject_exams(self) -> None:
        sel = self.tree_subj.selection()
        if not sel:
            return
        sid = int(sel[0])
        run_async(self, lambda: self.client.request(ACTIONS.EXAM_LIST, {"subject_id": sid}), self._render_exams)

    def _render_exams(self, res: dict[str, Any]) -> None:
        self._exams = res.get("items", [])
        for it in self.tree_exams.get_children():
            self.tree_exams.delete(it)
        for e in self._exams:
            self.tree_exams.insert("", tk.END, iid=str(e["id"]), values=(
                e["id"], e["title"], e["total_questions"], e.get("code_count", 0),
                e["duration_minutes"], e["status"], e.get("review_note") or "",
            ))
        self._update_buttons()

    def _selected_exam(self) -> dict[str, Any] | None:
        sel = self.tree_exams.selection()
        if not sel:
            return None
        eid = int(sel[0])
        return next((e for e in self._exams if e["id"] == eid), None)

    def _update_buttons(self) -> None:
        ex = self._selected_exam()
        can_send = bool(ex and ex.get("status") in ("DRAFT", "REVISION_REQUIRED"))
        self.btn_send_pdt.configure(state=tk.NORMAL if can_send else tk.DISABLED)

    def _view_detail(self) -> None:
        ex = self._selected_exam()
        if not ex:
            messagebox.showwarning("Chú ý", "Chọn 1 đề thi để xem")
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.EXAM_DETAIL, {"exam_id": ex["id"]}),
            lambda d: show_text_modal(self, f"Chi tiết đề #{ex['id']}", _format_exam_detail(d)),
        )

    def _submit_to_pdt(self) -> None:
        ex = self._selected_exam()
        if not ex:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.SUBMIT_EXAM_TO_PDT, {"exam_id": ex["id"]}),
            lambda _: (messagebox.showinfo("Đã gửi duyệt", "Đề thi đã gửi lên Phòng Đào tạo xét duyệt."), self.refresh()),
        )


class FacultyScheduleFrame(ttk.Frame):
    """Khoa - Tab 3: Tạo lịch thi theo môn & theo dõi lịch thi."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._subjects: list[dict[str, Any]] = []
        self._exams: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)
        make_button(bar, "+ Tạo lịch thi", self._create_plan, variant="primary").pack(side=tk.LEFT)
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT)

        self.tree = build_treeview(
            self,
            [
                ("id", "ID", 45),
                ("name", "Tên kỳ thi / Lịch thi", 240),
                ("subj", "Môn học", 170),
                ("exam", "Đề thi", 220),
                ("time", "Ngày giờ thi", 150),
                ("dur", "Phút", 60),
                ("status", "Trạng thái", 95),
            ],
            padx=10,
            pady=(0, 10),
        )

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_LIST, {}), lambda r: setattr(self, "_subjects", r.get("items", [])))
        run_async(self, lambda: self.client.request(ACTIONS.EXAM_LIST, {}), lambda r: setattr(self, "_exams", r.get("items", [])))
        run_async(self, lambda: self.client.request(ACTIONS.PLAN_LIST, {}), self._render)

    def _render(self, res: dict[str, Any]) -> None:
        for it in self.tree.get_children():
            self.tree.delete(it)
        for p in res.get("items", []):
            self.tree.insert("", tk.END, values=(
                p["id"], p["name"], f"{p.get('subject_code', '')} - {p.get('subject_name', '')}",
                p.get("exam_title") or "(Chưa gắn đề)", p["scheduled_at"], p["duration_minutes"], p["status"],
            ))

    def _create_plan(self) -> None:
        if not self._subjects:
            messagebox.showwarning("Chú ý", "Chưa có môn học")
            return
        dlg = tk.Toplevel(self)
        dlg.title("Tạo lịch thi")
        dlg.geometry("540x270")
        dlg.grab_set()

        subj_opts = [f"{s['id']} - {s['code']} ({s['name']})" for s in self._subjects]
        v_subj = tk.StringVar(value=subj_opts[0])
        approved = [e for e in self._exams if e.get("status") in ("APPROVED", "LOCKED")]
        exam_opts = ["0 - (Chưa gắn đề)"] + [f"{e['id']} - [{e['subject_code']}] {e['title']}" for e in approved]
        v_exam = tk.StringVar(value=exam_opts[0])
        v_name = tk.StringVar(value="Lịch thi cuối kỳ")
        v_date = tk.StringVar(value=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        v_time = tk.StringVar(value="08:00")
        v_dur = tk.StringVar(value=str(DEFAULT_EXAM_DURATION_MINUTES))

        tk.Label(dlg, text="Môn học:").grid(row=0, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Combobox(dlg, textvariable=v_subj, values=subj_opts, state="readonly", width=46).grid(row=0, column=1, padx=8, pady=7)
        tk.Label(dlg, text="Đề thi (đã duyệt):").grid(row=1, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Combobox(dlg, textvariable=v_exam, values=exam_opts, state="readonly", width=46).grid(row=1, column=1, padx=8, pady=7)
        tk.Label(dlg, text="Tên lịch thi:").grid(row=2, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Entry(dlg, textvariable=v_name, width=48).grid(row=2, column=1, padx=8, pady=7)
        tk.Label(dlg, text="Ngày thi (YYYY-MM-DD):").grid(row=3, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Entry(dlg, textvariable=v_date, width=22).grid(row=3, column=1, sticky=tk.W, padx=8, pady=7)
        tk.Label(dlg, text="Giờ & Thời lượng (phút):").grid(row=4, column=0, sticky=tk.W, padx=12, pady=7)
        row_t = tk.Frame(dlg)
        row_t.grid(row=4, column=1, sticky=tk.W, padx=8, pady=7)
        ttk.Entry(row_t, textvariable=v_time, width=10).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Entry(row_t, textvariable=v_dur, width=8).pack(side=tk.LEFT)

        def _save() -> None:
            sid = int(v_subj.get().split(" - ", 1)[0])
            eid = int(v_exam.get().split(" - ", 1)[0])
            try:
                dur = int(v_dur.get())
            except ValueError:
                messagebox.showerror("Lỗi", "Thời lượng phải là số nguyên", parent=dlg)
                return
            payload: dict[str, Any] = {
                "name": v_name.get().strip(),
                "subject_id": sid,
                "scheduled_at": f"{v_date.get().strip()}T{v_time.get().strip()}:00Z",
                "duration_minutes": dur,
            }
            if eid > 0:
                payload["exam_id"] = eid
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.PLAN_CREATE, payload),
                lambda _: (dlg.destroy(), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Lưu lịch thi", command=_save).grid(row=5, column=1, sticky=tk.E, padx=10, pady=12)


class FacultyWorkflowFrame(ttk.Frame):
    """Khoa nhận yêu cầu đã duyệt, tạo đề theo yêu cầu và trình Trưởng Khoa."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._requests: list[dict[str, Any]] = []
        self._papers: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=8, pady=6)
        bar.pack(fill=tk.X)
        self.btn_generate = make_button(bar, "Sinh bộ đề", self._generate, variant="primary")
        self.btn_generate.pack(side=tk.LEFT, padx=3)
        self.btn_submit = make_button(bar, "Trình Trưởng Khoa", self._submit, variant="primary")
        self.btn_submit.pack(side=tk.LEFT, padx=3)
        self.btn_handover = make_button(bar, "Chuyển Khảo thí", self._handover, variant="success")
        self.btn_handover.pack(side=tk.LEFT, padx=3)
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT)
        self.tree_requests = build_treeview(
            self,
            [
                ("id", "ID", 45), ("title", "Yêu cầu", 230), ("subject", "Học phần", 160),
                ("spec", "Câu / mã / phút", 130), ("status", "Trạng thái", 145),
            ],
            height=7, padx=8, pady=(0, 6),
        )
        self.tree_requests.bind("<<TreeviewSelect>>", lambda *_: self._request_selected())
        self.tree_papers = build_treeview(
            self,
            [
                ("id", "ID", 50), ("number", "Mã", 55), ("version", "Phiên bản", 85),
                ("title", "Đề", 300), ("status", "Trạng thái", 170),
            ],
            height=6, padx=8, pady=(0, 6),
        )
        self.tree_papers.bind("<Double-1>", lambda *_: self._preview_paper())

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.LIST_PENDING_EXAMS, {}), self._render_requests)

    def _render_requests(self, res: dict[str, Any]) -> None:
        self._requests = res.get("items", [])
        for item in self.tree_requests.get_children():
            self.tree_requests.delete(item)
        for request in self._requests:
            spec = (
                f"{request.get('expected_question_count', DEFAULT_EXAM_QUESTIONS)} / "
                f"{request.get('expected_paper_count', DEFAULT_PAPER_COUNT)} / "
                f"{request.get('duration_minutes', DEFAULT_EXAM_DURATION_MINUTES)}"
            )
            self.tree_requests.insert(
                "", tk.END, iid=str(request["id"]),
                values=(request["id"], request["title"], request.get("subject_name", ""), spec, request["status"]),
            )
        if self._requests and not self.tree_requests.selection():
            self.tree_requests.selection_set(str(self._requests[0]["id"]))
        self._request_selected()

    def _selected_request(self) -> dict[str, Any] | None:
        selection = self.tree_requests.selection()
        if not selection:
            return None
        request_id = int(selection[0])
        return next((item for item in self._requests if item["id"] == request_id), None)

    def _request_selected(self) -> None:
        request = self._selected_request()
        self._papers = []
        for item in self.tree_papers.get_children():
            self.tree_papers.delete(item)
        for button in (self.btn_generate, self.btn_submit, self.btn_handover):
            button.configure(state=tk.DISABLED)
        if not request:
            return
        status = request.get("status")
        if status == "DA_DUYET":
            self.btn_generate.configure(state=tk.NORMAL)
        if status == "DA_TAO_DE":
            run_async(
                self,
                lambda: self.client.request(ACTIONS.LIST_PAPERS, {"request_id": request["id"]}),
                lambda res: self._render_papers(request["id"], res),
            )

    def _render_papers(self, request_id: int, res: dict[str, Any]) -> None:
        current = self._selected_request()
        if not current or current["id"] != request_id:
            return
        self._papers = res.get("items", [])
        for item in self.tree_papers.get_children():
            self.tree_papers.delete(item)
        for paper in self._papers:
            self.tree_papers.insert(
                "", tk.END, iid=str(paper["id"]),
                values=(paper["id"], paper["paper_no"], f"v{paper['version_no']}", paper["title"], paper["status"]),
            )
        statuses = {paper.get("status") for paper in self._papers}
        if statuses == {"RETURNED_TO_FACULTY"}:
            self.btn_generate.configure(state=tk.NORMAL)
            self.btn_submit.configure(state=tk.NORMAL)
        elif self._papers and statuses <= {"PENDING_HEAD_APPROVAL", "RETURNED_TO_FACULTY"}:
            self.btn_submit.configure(state=tk.NORMAL)
        elif self._papers and statuses == {"APPROVED"} and current.get("handover_state") == "NOT_SENT":
            self.btn_handover.configure(state=tk.NORMAL)

    def _generate(self) -> None:
        request = self._selected_request()
        if not request:
            return
        payload = {
            "request_id": request["id"],
            "so_cau": int(request.get("expected_question_count") or DEFAULT_EXAM_QUESTIONS),
            "so_de": int(request.get("expected_paper_count") or DEFAULT_PAPER_COUNT),
            "max_overlap": MAX_PAPER_OVERLAP,
        }
        run_async(
            self, lambda: self.client.request(ACTIONS.GENERATE_PAPERS, payload),
            lambda _: self.refresh(),
            lambda exc: messagebox.showerror("Lỗi", format_err(exc), parent=self),
        )

    def _submit(self) -> None:
        request = self._selected_request()
        if request:
            run_async(
                self,
                lambda: self.client.request(ACTIONS.SUBMIT_PAPERS_FOR_APPROVAL, {"request_id": request["id"]}),
                lambda _: self.refresh(),
                lambda exc: messagebox.showerror("Lỗi", format_err(exc), parent=self),
            )

    def _handover(self) -> None:
        request = self._selected_request()
        if request:
            run_async(
                self,
                lambda: self.client.request(ACTIONS.SEND_TO_KHAOTHI, {"request_id": request["id"]}),
                lambda _: self.refresh(),
                lambda exc: messagebox.showerror("Lỗi", format_err(exc), parent=self),
            )

    def _preview_paper(self) -> None:
        selection = self.tree_papers.selection()
        if not selection:
            return
        paper_id = int(selection[0])
        run_async(
            self,
            lambda: self.client.request(ACTIONS.PREVIEW_PAPER, {"paper_id": paper_id}),
            lambda res: show_text_modal(self, f"Xem đề #{paper_id}", _format_paper_preview(res)),
        )


class HeadApprovalFrame(ttk.Frame):
    """Trưởng Khoa xem nội dung từng đề trước khi duyệt hoặc trả bộ đề."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._requests: list[dict[str, Any]] = []
        self._papers: list[dict[str, Any]] = []
        self._previewed: set[int] = set()
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=8, pady=6)
        bar.pack(fill=tk.X)
        self.btn_approve = make_button(bar, "Duyệt bộ đề", self._approve, variant="success")
        self.btn_approve.pack(side=tk.LEFT, padx=4)
        self.btn_return = make_button(bar, "Trả đề về Khoa", self._return, variant="danger")
        self.btn_return.pack(side=tk.LEFT, padx=4)
        self.btn_approve.configure(state=tk.DISABLED)
        self.btn_return.configure(state=tk.DISABLED)
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT)
        self.tree_requests = build_treeview(
            self,
            [
                ("id", "ID", 45), ("title", "Yêu cầu", 260), ("subject", "Học phần", 170),
                ("lecturer", "Giảng viên", 170), ("status", "Trạng thái", 150),
            ],
            height=6, padx=8, pady=(0, 6),
        )
        self.tree_requests.bind("<<TreeviewSelect>>", lambda *_: self._request_selected())
        preview_bar = tk.Frame(self, bg=BG_APP, padx=8, pady=5)
        preview_bar.pack(fill=tk.X)
        make_button(preview_bar, "Xem đề (bắt buộc trước khi duyệt)", self._preview).pack(side=tk.LEFT)
        self.tree_papers = build_treeview(
            self,
            [
                ("id", "ID", 50), ("number", "Mã", 55), ("version", "Phiên bản", 85),
                ("title", "Đề", 300), ("status", "Trạng thái", 170),
            ],
            height=6, padx=8, pady=(0, 6),
        )
        self.tree_papers.bind("<Double-1>", lambda *_: self._preview())

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.LIST_PENDING_EXAMS, {}), self._render_requests)

    def _render_requests(self, res: dict[str, Any]) -> None:
        self._requests = res.get("items", [])
        for item in self.tree_requests.get_children():
            self.tree_requests.delete(item)
        for request in self._requests:
            self.tree_requests.insert(
                "", tk.END, iid=str(request["id"]),
                values=(
                    request["id"], request["title"], request.get("subject_name", ""),
                    request.get("created_name", ""), request["status"],
                ),
            )
        self._previewed.clear()
        if self._requests:
            self.tree_requests.selection_set(str(self._requests[0]["id"]))
        self._request_selected()

    def _selected_request(self) -> dict[str, Any] | None:
        selection = self.tree_requests.selection()
        if not selection:
            return None
        request_id = int(selection[0])
        return next((item for item in self._requests if item["id"] == request_id), None)

    def _request_selected(self) -> None:
        request = self._selected_request()
        self._papers = []
        self._previewed.clear()
        for item in self.tree_papers.get_children():
            self.tree_papers.delete(item)
        self._update_actions()
        if not request:
            return
        request_id = request["id"]

        def render(res: dict[str, Any]) -> None:
            current = self._selected_request()
            if current and current["id"] == request_id:
                self._papers = res.get("items", [])
                for item in self.tree_papers.get_children():
                    self.tree_papers.delete(item)
                for paper in self._papers:
                    self.tree_papers.insert(
                        "", tk.END, iid=str(paper["id"]),
                        values=(paper["id"], paper["paper_no"], f"v{paper['version_no']}", paper["title"], paper["status"]),
                    )
                self._update_actions()

        run_async(
            self,
            lambda: self.client.request(ACTIONS.LIST_PAPERS, {"request_id": request_id}),
            render,
        )

    def _update_actions(self) -> None:
        paper_ids = {int(paper["id"]) for paper in self._papers}
        ready = bool(paper_ids) and paper_ids.issubset(self._previewed)
        ready = ready and all(paper.get("status") == "PENDING_HEAD_APPROVAL" for paper in self._papers)
        self.btn_approve.configure(state=tk.NORMAL if ready else tk.DISABLED)
        self.btn_return.configure(state=tk.NORMAL if ready else tk.DISABLED)

    def _preview(self) -> None:
        selection = self.tree_papers.selection()
        if not selection:
            messagebox.showwarning("Chú ý", "Chọn một mã đề để xem trước.", parent=self)
            return
        paper_id = int(selection[0])

        def display(res: dict[str, Any]) -> None:
            show_text_modal(self, f"Xem đề #{paper_id}", _format_paper_preview(res))
            self._previewed.add(paper_id)
            self._update_actions()

        run_async(
            self,
            lambda: self.client.request(ACTIONS.PREVIEW_PAPER, {"paper_id": paper_id}),
            display,
            lambda exc: messagebox.showerror("Lỗi", format_err(exc), parent=self),
        )

    def _approve(self) -> None:
        request = self._selected_request()
        if not request:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.APPROVE_PAPERS, {"request_id": request["id"], "comment": "Trưởng Khoa đã duyệt"}),
            lambda _: self.refresh(),
            lambda exc: messagebox.showerror("Lỗi", format_err(exc), parent=self),
        )

    def _return(self) -> None:
        request = self._selected_request()
        if not request:
            return
        reason = simpledialog.askstring("Trả đề về Khoa", "Nhập lý do trả đề:", parent=self)
        if not reason or not reason.strip():
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.RETURN_PAPERS, {"request_id": request["id"], "reason": reason.strip()}),
            lambda _: self.refresh(),
            lambda exc: messagebox.showerror("Lỗi", format_err(exc), parent=self),
        )


ExamBuilderFrame = LecturerRequestsFrame
