"""Giao diện cho Giảng viên, Khoa và Trưởng Khoa: ngân hàng câu hỏi, đề thi và duyệt đề."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

from common.protocol import ACTIONS
from common.constants import (
    DEFAULT_EXAM_DURATION_MINUTES,
    DEFAULT_EXAM_QUESTIONS,
    DEFAULT_PAPER_COUNT,
    MAX_PAPER_OVERLAP,
    ROLE_GIANG_VIEN,
    ROLE_KHOA,
    ROLE_TRUONG_KHOA,
)
from client.socket_client import SocketClient
from client.ui.helpers import format_err, run_async
from server.services.subject_exam_service import calc_quota


class QuestionBankFrame(ttk.Frame):
    """Quản lý ngân hàng câu hỏi và nhập hàng loạt từ .xlsx/.csv/.docx qua TCP socket."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._subjects: list[dict[str, Any]] = []
        self._questions: list[dict[str, Any]] = []
        self._build_ui()
        self._load_subjects()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, pady=6, padx=8)
        bar.pack(fill=tk.X)

        tk.Label(bar, text="Học phần:").pack(side=tk.LEFT)
        self.var_subj = tk.StringVar()
        self.cb_subj = ttk.Combobox(bar, textvariable=self.var_subj, state="readonly", width=28)
        self.cb_subj.pack(side=tk.LEFT, padx=(4, 10))
        self.cb_subj.bind("<<ComboboxSelected>>", lambda *_: self.refresh())

        tk.Label(bar, text="Mức độ:").pack(side=tk.LEFT)
        self.var_diff = tk.StringVar(value="")
        ttk.Combobox(bar, textvariable=self.var_diff, values=["", "de", "tb", "kho"], state="readonly", width=7).pack(side=tk.LEFT, padx=(4, 10))

        tk.Label(bar, text="Từ khóa:").pack(side=tk.LEFT)
        self.var_kw = tk.StringVar()
        ttk.Entry(bar, textvariable=self.var_kw, width=18).pack(side=tk.LEFT, padx=(4, 8))

        ttk.Button(bar, text="Lọc", command=self.refresh).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="+ Thêm câu hỏi", command=self._add_question).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Sửa", command=self._edit_question).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="Xóa", command=self._delete_question).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="Nhập từ file (.xlsx/.csv/.docx)", command=self._import_file).pack(side=tk.RIGHT, padx=4)

        # Thanh tiến độ truyền file
        prog_bar = tk.Frame(self, padx=8)
        prog_bar.pack(fill=tk.X)
        self.lbl_prog = tk.Label(prog_bar, text="", font=("Segoe UI", 9), fg="#1D4ED8")
        self.lbl_prog.pack(side=tk.LEFT)
        self.prog = ttk.Progressbar(prog_bar, length=240, mode="determinate")

        cols = ("id", "diff", "topic", "content", "ans")
        self.tree = ttk.Treeview(self, columns=cols, show="headings")
        for c, t, w in [
            ("id", "ID", 55),
            ("diff", "Mức độ", 70),
            ("topic", "Chủ đề", 130),
            ("content", "Nội dung câu hỏi", 540),
            ("ans", "Đáp án đúng", 180),
        ]:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor=tk.W)

        sc = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sc.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0), pady=6)
        sc.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 8), pady=6)

    def _load_subjects(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_LIST, {}), self._on_subjects)

    def _on_subjects(self, res: dict[str, Any]) -> None:
        self._subjects = res.get("items", [])
        vals = [f"{s['id']} - {s['code']} ({s['name']})" for s in self._subjects]
        self.cb_subj.configure(values=vals)
        if vals and not self.var_subj.get():
            self.var_subj.set(vals[0])
        self.refresh()

    def _selected_subject_id(self) -> int | None:
        raw = self.var_subj.get().strip()
        if not raw:
            return None
        return int(raw.split(" - ")[0])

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

    def _add_question(self) -> None:
        sid = self._selected_subject_id()
        if not sid:
            return
        self._open_question_dialog(sid, None)

    def _edit_question(self) -> None:
        sel = self.tree.selection()
        if not sel:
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
        tk.Label(dlg, text="Chủ đề:").grid(row=0, column=0, sticky=tk.W, padx=10, pady=6)
        ttk.Entry(dlg, textvariable=v_topic, width=30).grid(row=0, column=1, sticky=tk.W, padx=8, pady=6)
        tk.Label(dlg, text="Mức độ (de/tb/kho):").grid(row=1, column=0, sticky=tk.W, padx=10, pady=6)
        ttk.Combobox(dlg, textvariable=v_diff, values=["de", "tb", "kho"], state="readonly", width=10).grid(row=1, column=1, sticky=tk.W, padx=8, pady=6)

        tk.Label(dlg, text="Nội dung:").grid(row=2, column=0, sticky=tk.NW, padx=10, pady=6)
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
            tk.Radiobutton(dlg, text=f"Đáp án {lbl} đúng", variable=corr_var, value=idx + 1).grid(row=3 + idx, column=0, sticky=tk.W, padx=10, pady=4)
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
        request_id = simpledialog.askinteger(
            "Gắn vào yêu cầu",
            "Nhập ID yêu cầu kỳ thi (để trống nếu nhập vào ngân hàng chung):",
            parent=self,
            minvalue=1,
        )
        path = filedialog.askopenfilename(
            title="Chọn file ngân hàng câu hỏi (.xlsx, .csv, .docx)",
            filetypes=[("Supported files", "*.xlsx *.csv *.docx")],
        )
        if not path:
            return

        self.prog.pack(side=tk.LEFT, padx=8)
        self.prog["value"] = 0
        self.lbl_prog.configure(text="Đang gửi file qua TCP socket...")

        def _on_progress(sent: int, total: int) -> None:
            pct = int((sent * 100) / max(1, total))
            self.after(0, lambda: (self.prog.configure(value=pct), self.lbl_prog.configure(text=f"Đang truyền: {pct}% ({sent}/{total} B)")))

        def _done(res: dict[str, Any]) -> None:
            self.prog.pack_forget()
            self.lbl_prog.configure(text="")
            msg = (
                f"Tổng dòng đọc: {res.get('total_rows', 0)}\n"
                f"Đã nhập thành công: {res.get('imported', 0)}\n"
                f"Bỏ qua trùng lặp: {res.get('skipped_duplicates', 0)}\n"
                f"Số lỗi: {res.get('error_count', 0)}"
            )
            if res.get("errors"):
                rendered_errors = []
                for error in res["errors"][:15]:
                    if isinstance(error, dict):
                        row = error.get("row")
                        message = error.get("message") or str(error)
                        rendered_errors.append(f"Dòng {row}: {message}" if row not in (None, 0) else str(message))
                    else:
                        rendered_errors.append(str(error))
                msg += "\n\nChi tiết lỗi:\n" + "\n".join(rendered_errors)
            messagebox.showinfo("Kết quả nhập câu hỏi qua socket", msg)
            err_csv = res.get("error_csv_file")
            if err_csv and messagebox.askyesno("Tải danh sách lỗi", "Bạn có muốn tải file CSV danh sách dòng lỗi từ Server không?"):
                save_to = filedialog.asksaveasfilename(defaultextension=".csv", initialfile=err_csv)
                if save_to:
                    run_async(
                        self,
                        lambda: self.client.download_report(ACTIONS.REPORT_EXPORT, {"error_csv_file": err_csv}, save_to),
                        lambda p: messagebox.showinfo("Đã lưu", f"Đã tải file lỗi về:\n{p}"),
                    )
            self.refresh()

        run_async(
            self,
            lambda: self.client.upload_file(
                path,
                purpose="UPLOAD_BANK" if request_id else "QUESTION_IMPORT",
                params={
                    "subject_id": sid,
                    "request_id": request_id,
                    "duplicate_mode": "skip",
                },
                progress_cb=_on_progress,
            ),
            _done,
            lambda e: (self.prog.pack_forget(), self.lbl_prog.configure(text=""), messagebox.showerror("Lỗi nhập file", format_err(e))),
        )


class ExamBuilderFrame(ttk.Frame):
    """Tạo đề ngẫu nhiên, xem chi tiết/phiên bản và trình đề cho Trưởng Khoa duyệt."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._subjects: list[dict[str, Any]] = []
        self._exams: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, pady=6, padx=8)
        bar.pack(fill=tk.X)

        user = self.client.user or {}
        primary = "Tạo yêu cầu"
        primary_command = self._create_exam_request
        if user.get("role") == ROLE_GIANG_VIEN:
            primary = "Tạo yêu cầu"
            primary_command = self._create_exam_request
        elif user.get("role") == ROLE_KHOA:
            primary = "Sinh 4–6 đề"
            primary_command = self._generate_workflow_papers
        elif user.get("role") == ROLE_TRUONG_KHOA:
            primary = "Xem và duyệt đề"
            primary_command = self._process_papers_for_approval

        tk.Button(
            bar,
            text=primary,
            command=primary_command,
            bg="#2563EB",
            fg="white",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.LEFT, padx=(0, 6))

        menu_button = tk.Menubutton(bar, text="⋯ Thao tác khác", relief=tk.FLAT, padx=10)
        menu = tk.Menu(menu_button, tearoff=False)
        menu.add_command(label="Làm mới", command=self.refresh)
        menu.add_command(label="Xem chi tiết đề", command=self._view_detail)
        menu.add_command(label="Lịch sử phiên bản", command=self._view_versions)
        menu.add_command(label="Sửa đề", command=self._edit_exam)
        menu.add_command(label="Gửi phản biện", command=self._submit_review)
        if user.get("role") == ROLE_GIANG_VIEN:
            menu.add_command(label="Tạo đề tự động", command=self._create_exam_dialog)
            menu.add_command(label="Yêu cầu thi của tôi", command=self._view_my_requests)
            menu.add_command(label="Gửi lại yêu cầu đã trả", command=self._resubmit_my_request)
        if user.get("role") == ROLE_KHOA:
            menu.add_command(label="Duyệt yêu cầu đã tiếp nhận", command=self._approve_pending_request)
            menu.add_command(label="Trình Trưởng Khoa duyệt", command=self._submit_papers_for_approval)
            menu.add_command(label="Chuyển đề sang Khảo thí", command=self._send_workflow_request)
        menu_button.configure(menu=menu)
        menu_button.pack(side=tk.LEFT)

        cols = ("id", "title", "subj", "total", "ratio", "dur", "ver", "status", "note")
        self.tree = ttk.Treeview(self, columns=cols, show="headings")
        for c, t, w in [
            ("id", "ID", 45),
            ("title", "Tiêu đề đề thi", 240),
            ("subj", "Học phần", 130),
            ("total", "Số câu", 65),
            ("ratio", "Dễ/TB/Khó", 95),
            ("dur", "Phút", 60),
            ("ver", "Phiên bản", 75),
            ("status", "Trạng thái", 125),
            ("note", "Ghi chú duyệt", 180),
        ]:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill=tk.BOTH, expand=True, padx=8, pady=6)

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_LIST, {}), lambda r: setattr(self, "_subjects", r.get("items", [])))
        run_async(self, lambda: self.client.request(ACTIONS.EXAM_LIST, {}), self._render_exams)

    def _render_exams(self, res: dict[str, Any]) -> None:
        self._exams = res.get("items", [])
        for it in self.tree.get_children():
            self.tree.delete(it)
        for e in self._exams:
            self.tree.insert(
                "",
                tk.END,
                iid=str(e["id"]),
                values=(
                    e["id"],
                    e["title"],
                    e["subject_name"],
                    e["total_questions"],
                    f"{e['easy_count']}/{e['medium_count']}/{e['hard_count']}",
                    e["duration_minutes"],
                    f"v{e['version_no']}",
                    e["status"],
                    e.get("review_note", ""),
                ),
            )

    def _selected_exam_id(self) -> int | None:
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Chọn 1 đề thi trong bảng")
            return None
        return int(sel[0])

    def _create_exam_request(self) -> None:
        if not self._subjects:
            messagebox.showwarning("Chú ý", "Chưa có học phần")
            return
        subject_options = [f"{s['id']} - {s['code']} ({s['name']})" for s in self._subjects]
        dlg = tk.Toplevel(self)
        dlg.title("Tạo yêu cầu kỳ thi")
        dlg.geometry("620x520")
        dlg.grab_set()
        v_subject = tk.StringVar(value=subject_options[0])
        v_title = tk.StringVar(value="Thi cuối kỳ")
        v_semester = tk.StringVar(value="1")
        v_academic_year = tk.StringVar(value="2025-2026")
        v_students = tk.StringVar(value="50")
        v_questions = tk.StringVar(value=str(DEFAULT_EXAM_QUESTIONS))
        v_papers = tk.StringVar(value=str(DEFAULT_PAPER_COUNT))
        v_duration = tk.StringVar(value=str(DEFAULT_EXAM_DURATION_MINUTES))
        v_exam_type = tk.StringVar(value="TRAC_NGHIEM")
        v_exam_date = tk.StringVar(value="")
        v_start_time = tk.StringVar(value="")
        v_notes = tk.StringVar(value="")
        tk.Label(dlg, text="Học phần:").grid(row=0, column=0, sticky=tk.W, padx=10, pady=8)
        ttk.Combobox(dlg, textvariable=v_subject, values=subject_options, state="readonly", width=38).grid(row=0, column=1, padx=8, pady=8)
        tk.Label(dlg, text="Tên kỳ thi:").grid(row=1, column=0, sticky=tk.W, padx=10, pady=8)
        ttk.Entry(dlg, textvariable=v_title, width=41).grid(row=1, column=1, padx=8, pady=8)
        fields = [
            ("Học kỳ:", v_semester),
            ("Năm học:", v_academic_year),
            ("Số sinh viên dự kiến:", v_students),
            ("Số câu hỏi:", v_questions),
            ("Số đề/mã đề:", v_papers),
            ("Thời lượng (phút):", v_duration),
            ("Ngày thi đề xuất:", v_exam_date),
            ("Giờ thi đề xuất:", v_start_time),
            ("Ghi chú:", v_notes),
        ]
        for row, (label, variable) in enumerate(fields, start=2):
            tk.Label(dlg, text=label).grid(row=row, column=0, sticky=tk.W, padx=10, pady=5)
            ttk.Entry(dlg, textvariable=variable, width=41).grid(row=row, column=1, padx=8, pady=5)
        tk.Label(dlg, text="Hình thức thi:").grid(row=11, column=0, sticky=tk.W, padx=10, pady=5)
        ttk.Combobox(dlg, textvariable=v_exam_type, values=["TRAC_NGHIEM", "HON_HOP", "TU_LUAN"], state="readonly", width=38).grid(row=11, column=1, padx=8, pady=5)

        def _submit() -> None:
            payload = {
                "subject_id": int(v_subject.get().split(" - ")[0]),
                "title": v_title.get().strip(),
                "bank_file": "",
                "semester": v_semester.get().strip(),
                "academic_year": v_academic_year.get().strip(),
                "expected_student_count": int(v_students.get()),
                "expected_question_count": int(v_questions.get()),
                "expected_paper_count": int(v_papers.get()),
                "duration_minutes": int(v_duration.get()),
                "exam_type": v_exam_type.get(),
                "suggested_exam_date": v_exam_date.get().strip(),
                "suggested_start_time": v_start_time.get().strip(),
                "notes": v_notes.get().strip(),
            }
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.CREATE_EXAM_REQUEST, payload),
                lambda r: (
                    dlg.destroy(),
                    messagebox.showinfo(
                        "Đã tạo yêu cầu",
                        f"Yêu cầu #{r['id']} đã gửi cho Phòng Đào tạo.\n"
                        f"Sau khi duyệt, dùng Tải ngân hàng câu hỏi để gắn câu hỏi vào yêu cầu.",
                    ),
                    self.refresh(),
                ),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Gửi yêu cầu", command=_submit).grid(row=12, column=1, sticky=tk.E, padx=10, pady=14)

    def _resubmit_my_request(self) -> None:
        run_async(
            self,
            lambda: self.client.request(ACTIONS.LIST_MY_REQUESTS, {}),
            lambda r: self._pick_resubmit_request(r.get("items", [])),
        )

    def _pick_resubmit_request(self, items: list[dict[str, Any]]) -> None:
        draft_items = [item for item in items if item["status"] == "NHAP"]
        if not draft_items:
            messagebox.showinfo("Gửi lại yêu cầu", "Không có yêu cầu nháp/trả lại")
            return
        opts = [f"{item['id']} - {item['title']}" for item in draft_items]
        chosen = tk.StringVar(value=opts[0])
        dlg = tk.Toplevel(self)
        dlg.title("Gửi lại yêu cầu đã chỉnh sửa")
        dlg.geometry("520x150")
        dlg.grab_set()
        tk.Label(dlg, text="Yêu cầu:").grid(row=0, column=0, padx=10, pady=10)
        ttk.Combobox(dlg, textvariable=chosen, values=opts, state="readonly", width=55).grid(row=0, column=1, padx=8, pady=10)

        def submit() -> None:
            request_id = int(chosen.get().split(" - ")[0])
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.RESUBMIT_EXAM_REQUEST, {"request_id": request_id}),
                lambda _: (dlg.destroy(), messagebox.showinfo("Đã gửi lại", "Yêu cầu đã gửi về Phòng Đào tạo"), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Gửi lại", command=submit).grid(row=1, column=1, sticky=tk.E, padx=10, pady=12)

    def _view_my_requests(self) -> None:
        run_async(
            self,
            lambda: self.client.request(ACTIONS.LIST_MY_REQUESTS, {}),
            lambda r: self._show_request_list(r.get("items", [])),
        )

    def _show_request_list(self, items: list[dict[str, Any]]) -> None:
        dlg = tk.Toplevel(self)
        dlg.title("Yêu cầu thi của tôi")
        dlg.geometry("780x420")
        dlg.grab_set()
        tree = ttk.Treeview(dlg, columns=("id", "title", "subject", "status", "semester", "reason"), show="headings")
        for column, label, width in (
            ("id", "ID", 45),
            ("title", "Tên yêu cầu", 220),
            ("subject", "Học phần", 150),
            ("status", "Trạng thái", 150),
            ("semester", "Học kỳ", 80),
            ("reason", "Lý do", 180),
        ):
            tree.heading(column, text=label)
            tree.column(column, width=width)
        tree.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        for item in items:
            tree.insert("", tk.END, values=(
                item["id"],
                item["title"],
                item.get("subject_name", ""),
                item["status"],
                item.get("semester", ""),
                item.get("reject_reason", ""),
            ))
        ttk.Button(dlg, text="Đóng", command=dlg.destroy).pack(pady=6)

    def _approve_pending_request(self) -> None:
        run_async(
            self,
            lambda: self.client.request(ACTIONS.LIST_PENDING_EXAMS, {"status": "DA_DUYET"}),
            lambda r: self._pick_request_and_act(
                r.get("items", []),
                "Duyệt yêu cầu kỳ thi",
                lambda request_id: self.client.request(
                    ACTIONS.APPROVE_EXAM,
                    {"request_id": request_id},
                ),
            ),
        )

    def _generate_workflow_papers(self) -> None:
        run_async(
            self,
            lambda: self.client.request(ACTIONS.LIST_PENDING_EXAMS, {}),
            lambda r: self._pick_request_and_act(
                [x for x in r.get("items", []) if x["status"] in ("DA_DUYET", "DA_TAO_DE")],
                "Sinh đề cho yêu cầu",
                lambda request_id: self.client.request(
                    ACTIONS.GENERATE_PAPERS,
                    {
                        "request_id": request_id,
                        "so_cau": DEFAULT_EXAM_QUESTIONS,
                        "so_de": DEFAULT_PAPER_COUNT,
                        "max_overlap": MAX_PAPER_OVERLAP,
                    },
                ),
            ),
        )

    def _send_workflow_request(self) -> None:
        run_async(
            self,
            lambda: self.client.request(ACTIONS.LIST_PENDING_EXAMS, {"status": "DA_TAO_DE"}),
            lambda r: self._pick_request_and_act(
                r.get("items", []),
                "Chuyển đề sang Khảo thí",
                lambda request_id: self.client.request(
                    ACTIONS.SEND_TO_KHAOTHI,
                    {"request_id": request_id},
                ),
            ),
        )

    def _submit_papers_for_approval(self) -> None:
        run_async(
            self,
            lambda: self.client.request(ACTIONS.LIST_PENDING_EXAMS, {"status": "DA_TAO_DE"}),
            lambda r: self._pick_request_and_act(
                r.get("items", []),
                "Trình đề cho Trưởng Khoa",
                lambda request_id: self.client.request(
                    ACTIONS.SUBMIT_PAPERS_FOR_APPROVAL,
                    {"request_id": request_id},
                ),
            ),
        )

    def _process_papers_for_approval(self) -> None:
        run_async(
            self,
            lambda: self.client.request(ACTIONS.LIST_PENDING_EXAMS, {"status": "DA_TAO_DE"}),
            lambda r: self._pick_head_approval_request(r.get("items", [])),
        )

    def _pick_head_approval_request(self, items: list[dict[str, Any]]) -> None:
        if not items:
            messagebox.showinfo("Đề chờ phê duyệt", "Không có đề đang chờ Trưởng Khoa duyệt")
            return
        opts = [f"{row['id']} - {row['title']}" for row in items]
        chosen = tk.StringVar(value=opts[0])
        dlg = tk.Toplevel(self)
        dlg.title("Xem và xử lý đề")
        dlg.geometry("560x180")
        dlg.grab_set()
        tk.Label(dlg, text="Yêu cầu đề thi:").grid(row=0, column=0, sticky=tk.W, padx=10, pady=10)
        ttk.Combobox(dlg, textvariable=chosen, values=opts, state="readonly", width=58).grid(row=0, column=1, padx=8, pady=10)

        def _act(action: str) -> None:
            request_id = int(chosen.get().split(" - ")[0])
            reason = ""
            if action == "RETURN":
                reason = simpledialog.askstring("Trả đề", "Lý do trả đề:", parent=dlg) or ""
                if not reason:
                    return
            protocol_action = ACTIONS.APPROVE_PAPERS if action == "APPROVE" else ACTIONS.RETURN_PAPERS
            payload = {"request_id": request_id}
            if action == "APPROVE":
                payload["comment"] = "Trưởng Khoa đã duyệt"
            else:
                payload["reason"] = reason
            run_async(
                dlg,
                lambda: self.client.request(protocol_action, payload),
                lambda _: (dlg.destroy(), messagebox.showinfo("Đã xử lý", "Đã cập nhật trạng thái đề"), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Duyệt đề", command=lambda: _act("APPROVE")).grid(row=1, column=0, padx=10, pady=14)
        ttk.Button(dlg, text="Trả đề", command=lambda: _act("RETURN")).grid(row=1, column=1, sticky=tk.W, padx=10, pady=14)

    def _pick_request_and_act(
        self,
        items: list[dict[str, Any]],
        title: str,
        action,
    ) -> None:
        if not items:
            messagebox.showinfo(title, "Không có yêu cầu ở trạng thái phù hợp")
            return
        opts = [f"{r['id']} - {r['title']} [{r['status']}]" for r in items]
        chosen = tk.StringVar(value=opts[0])
        dlg = tk.Toplevel(self)
        dlg.title(title)
        dlg.geometry("520x150")
        dlg.grab_set()
        tk.Label(dlg, text="Yêu cầu:").grid(row=0, column=0, sticky=tk.W, padx=10, pady=10)
        ttk.Combobox(dlg, textvariable=chosen, values=opts, state="readonly", width=55).grid(row=0, column=1, padx=8, pady=10)

        def _submit() -> None:
            request_id = int(chosen.get().split(" - ")[0])
            run_async(
                dlg,
                lambda: action(request_id),
                lambda r: (
                    dlg.destroy(),
                    messagebox.showinfo(title, "Thao tác thành công"),
                    self.refresh(),
                ),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Thực hiện", command=_submit).grid(row=1, column=1, sticky=tk.E, padx=10, pady=12)

    def _create_exam_dialog(self) -> None:
        if not self._subjects:
            messagebox.showwarning("Chú ý", "Chưa có học phần")
            return
        dlg = tk.Toplevel(self)
        dlg.title("Tạo đề thi tự động (50/30/20)")
        dlg.geometry("450x240")
        dlg.grab_set()

        opts = [f"{s['id']} - {s['code']} ({s['name']})" for s in self._subjects]
        v_subj = tk.StringVar(value=opts[0])
        v_title = tk.StringVar(value="Đề thi giữa kỳ")
        v_total = tk.StringVar(value="50")
        v_dur = tk.StringVar(value="60")
        lbl_preview = tk.Label(dlg, text="", fg="#0369A1")

        def _update_preview(*_: object) -> None:
            try:
                n = int(v_total.get())
                q = calc_quota(n)
                lbl_preview.configure(text=f"Cơ cấu tự động: {q['de']} Dễ · {q['tb']} TB · {q['kho']} Khó")
            except Exception:
                lbl_preview.configure(text="")

        v_total.trace_add("write", _update_preview)
        _update_preview()

        tk.Label(dlg, text="Học phần:").grid(row=0, column=0, sticky=tk.W, padx=10, pady=6)
        ttk.Combobox(dlg, textvariable=v_subj, values=opts, state="readonly", width=31).grid(row=0, column=1, padx=8, pady=6)
        tk.Label(dlg, text="Tiêu đề đề:").grid(row=1, column=0, sticky=tk.W, padx=10, pady=6)
        ttk.Entry(dlg, textvariable=v_title, width=34).grid(row=1, column=1, padx=8, pady=6)
        tk.Label(dlg, text="Tổng số câu:").grid(row=2, column=0, sticky=tk.W, padx=10, pady=6)
        ttk.Entry(dlg, textvariable=v_total, width=34).grid(row=2, column=1, padx=8, pady=6)
        tk.Label(dlg, text="Thời lượng (phút):").grid(row=3, column=0, sticky=tk.W, padx=10, pady=6)
        ttk.Entry(dlg, textvariable=v_dur, width=34).grid(row=3, column=1, padx=8, pady=6)
        lbl_preview.grid(row=4, column=1, sticky=tk.W, padx=8)

        def _ok() -> None:
            sid = int(v_subj.get().split(" - ")[0])
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.EXAM_CREATE, {
                    "subject_id": sid,
                    "title": v_title.get().strip(),
                    "total_questions": int(v_total.get()),
                    "duration_minutes": int(v_dur.get()),
                }),
                lambda _: (dlg.destroy(), self.refresh()),
                lambda e: messagebox.showerror("Lỗi tạo đề", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Sinh đề", command=_ok).grid(row=5, column=1, sticky=tk.E, padx=10, pady=12)

    def _view_detail(self) -> None:
        eid = self._selected_exam_id()
        if not eid:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.EXAM_DETAIL, {"exam_id": eid}),
            lambda d: self._show_text_modal(
                f"Chi tiết đề #{eid}: {d['title']}",
                "\n".join(f"{q['position']}. [{q['difficulty']}] {q['content']} ({q['points']}đ)" for q in d.get("questions", [])),
            ),
        )

    def _view_versions(self) -> None:
        eid = self._selected_exam_id()
        if not eid:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.EXAM_VERSIONS, {"exam_id": eid}),
            lambda r: self._show_text_modal(
                f"Lịch sử phiên bản đề #{eid}",
                "\n\n".join(f"v{v['version_no']} ({v['created_at']}) - {v.get('changed_by_name', '')}: {v['change_note']}" for v in r.get("items", [])),
            ),
        )

    def _show_text_modal(self, title: str, body: str) -> None:
        dlg = tk.Toplevel(self)
        dlg.title(title)
        dlg.geometry("700x460")
        txt = tk.Text(dlg, wrap=tk.WORD)
        txt.insert("1.0", body)
        txt.configure(state=tk.DISABLED)
        txt.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

    def _edit_exam(self) -> None:
        eid = self._selected_exam_id()
        if not eid:
            return
        title = simpledialog.askstring("Sửa đề", "Tiêu đề mới:", parent=self)
        if not title:
            return
        dur = simpledialog.askinteger("Sửa đề", "Thời lượng (phút):", initialvalue=60, minvalue=5, maxvalue=300, parent=self) or 60
        run_async(
            self,
            lambda: self.client.request(ACTIONS.EXAM_UPDATE, {"exam_id": eid, "title": title, "duration_minutes": dur, "change_note": "Sửa từ UI"}),
            lambda _: self.refresh(),
        )

    def _submit_review(self) -> None:
        eid = self._selected_exam_id()
        if not eid:
            return
        run_async(self, lambda: self.client.request(ACTIONS.EXAM_SUBMIT_REVIEW, {"exam_id": eid}), lambda _: self.refresh())

    def _approve_exam(self) -> None:
        eid = self._selected_exam_id()
        if not eid:
            return
        run_async(self, lambda: self.client.request(ACTIONS.EXAM_APPROVE, {"exam_id": eid, "note": "Trưởng Khoa phê duyệt"}), lambda _: self.refresh())

    def _reject_exam(self) -> None:
        eid = self._selected_exam_id()
        if not eid:
            return
        note = simpledialog.askstring("Từ chối đề", "Lý do yêu cầu sửa:", parent=self)
        if not note:
            return
        run_async(self, lambda: self.client.request(ACTIONS.EXAM_REJECT, {"exam_id": eid, "note": note}), lambda _: self.refresh())
