"""Giao diện phòng thi Sinh viên (tự động lưu từng câu) & Bảng giám sát Giám thị."""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any

from common.protocol import ACTIONS
from common.utils import now_vn_hms
from client.local_queue import PendingAnswerQueue
from client.socket_client import SocketClient
from client.ui.helpers import (
    BG_APP,
    BG_HEADER,
    BG_MUTED,
    BG_SURFACE,
    BORDER_COLOR,
    build_treeview,
    format_err,
    make_button,
    run_async,
)


class StudentExamPortal(ttk.Frame):
    """Cổng vào thi cho Sinh viên: danh sách ca thi + phòng làm bài trực tuyến."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._exams: list[dict[str, Any]] = []
        self._active_room: _ExamRoomView | None = None

        self._portal_frame = ttk.Frame(self)
        self._portal_frame.pack(fill=tk.BOTH, expand=True)
        self._build_portal()
        self.refresh()

    def _build_portal(self) -> None:
        bar = tk.Frame(self._portal_frame, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)
        tk.Label(bar, text="Chọn môn thi, lịch thi & phòng thi", font=("Segoe UI", 11, "bold"), fg=BG_HEADER, bg=BG_APP).pack(side=tk.LEFT)
        make_button(bar, "Kiểm tra / Vào thi", self._enter_selected_exam, variant="success", padx=14, pady=5).pack(side=tk.RIGHT)
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT, padx=6)

        flt = tk.Frame(self._portal_frame, bg=BG_APP, padx=10, pady=4)
        flt.pack(fill=tk.X)

        tk.Label(flt, text="Môn thi:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_subj = tk.StringVar(value="Tất cả")
        self.cb_subj = ttk.Combobox(flt, textvariable=self.var_subj, state="readonly", width=22)
        self.cb_subj.pack(side=tk.LEFT, padx=(4, 10))
        self.cb_subj.bind("<<ComboboxSelected>>", lambda *_: self._apply_filters())

        tk.Label(flt, text="Lịch thi:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_plan = tk.StringVar(value="Tất cả")
        self.cb_plan = ttk.Combobox(flt, textvariable=self.var_plan, state="readonly", width=24)
        self.cb_plan.pack(side=tk.LEFT, padx=(4, 10))
        self.cb_plan.bind("<<ComboboxSelected>>", lambda *_: self._apply_filters())

        tk.Label(flt, text="Phòng thi:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_room = tk.StringVar(value="Tất cả")
        self.cb_room = ttk.Combobox(flt, textvariable=self.var_room, state="readonly", width=16)
        self.cb_room.pack(side=tk.LEFT, padx=(4, 0))
        self.cb_room.bind("<<ComboboxSelected>>", lambda *_: self._apply_filters())

        self.tree = build_treeview(
            self._portal_frame,
            [
                ("sid", "Mã ca", 50),
                ("subject", "Môn thi", 170),
                ("plan", "Lịch thi / Kỳ thi", 190),
                ("time", "Ngày giờ thi", 135),
                ("room", "Phòng thi", 105),
                ("sbd", "SBD", 95),
                ("dur", "Phút", 50),
                ("state", "Trạng thái", 100),
                ("score", "Điểm", 60),
            ],
            padx=10,
            pady=(4, 10),
        )
        self.tree.bind("<Double-1>", lambda *_: self._enter_selected_exam())

    def refresh(self) -> None:
        if self._active_room is not None:
            return
        run_async(self, lambda: self.client.request(ACTIONS.LIST_MY_EXAMS, {}), self._render_exams)

    def _render_exams(self, res: dict[str, Any]) -> None:
        self._exams = res.get("items", [])
        subjects = ["Tất cả"] + sorted({e["subject_name"] for e in self._exams if e.get("subject_name")})
        plans = ["Tất cả"] + sorted({e.get("plan_name") or e.get("session_name") for e in self._exams})
        rooms = ["Tất cả"] + sorted({e["room_name"] for e in self._exams if e.get("room_name")})
        self.cb_subj.configure(values=subjects)
        self.cb_plan.configure(values=plans)
        self.cb_room.configure(values=rooms)
        if self.var_subj.get() not in subjects:
            self.var_subj.set("Tất cả")
        if self.var_plan.get() not in plans:
            self.var_plan.set("Tất cả")
        if self.var_room.get() not in rooms:
            self.var_room.set("Tất cả")
        self._apply_filters()

    def _apply_filters(self) -> None:
        for it in self.tree.get_children():
            self.tree.delete(it)
        f_subj = self.var_subj.get()
        f_plan = self.var_plan.get()
        f_room = self.var_room.get()
        first_iid: str | None = None
        for e in self._exams:
            plan_label = e.get("plan_name") or e.get("session_name")
            if f_subj != "Tất cả" and e.get("subject_name") != f_subj:
                continue
            if f_plan != "Tất cả" and plan_label != f_plan:
                continue
            if f_room != "Tất cả" and e.get("room_name") != f_room:
                continue
            sc = f"{e['score']}" if e.get("score") is not None else "-"
            status_txt = e.get("submission_status") or {
                "PENDING": "Chờ giám thị",
                "OPEN": "Được phép thi",
            }.get(e["session_status"], e["session_status"])
            iid = str(e["exam_session_id"])
            if first_iid is None:
                first_iid = iid
            self.tree.insert(
                "",
                tk.END,
                iid=iid,
                values=(
                    e["exam_session_id"],
                    e["subject_name"],
                    plan_label,
                    e.get("scheduled_at") or "-",
                    e["room_name"],
                    e.get("student_code") or e["seat_no"],
                    e.get("duration_minutes", 0),
                    status_txt,
                    sc,
                ),
            )
        if first_iid:
            self.tree.selection_set(first_iid)

    def _enter_selected_exam(self) -> None:
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Vui lòng chọn môn thi / phòng thi trước khi vào thi")
            return
        self._start_exam_session(int(sel[0]))

    def _start_exam_session(self, session_id: int) -> None:
        def _check_waiting_and_join() -> tuple[dict[str, Any], tuple[dict[str, Any], dict[str, Any]] | None]:
            waiting = self.client.request(ACTIONS.JOIN_WAITING_ROOM, {"exam_session_id": session_id})
            if not waiting.get("can_start"):
                return waiting, None
            join_res = self.client.request(ACTIONS.JOIN_EXAM, {"exam_session_id": session_id})
            paper_res = self.client.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": session_id})
            return waiting, (join_res, paper_res)

        def _on_ready(
            result: tuple[dict[str, Any], tuple[dict[str, Any], dict[str, Any]] | None],
        ) -> None:
            waiting, pair = result
            if pair is None:
                status = waiting.get("status")
                if status in ("CLOSED", "ARCHIVED"):
                    message = "Ca thi đã kết thúc."
                elif status != "OPEN":
                    message = "Ca thi chưa được mở. Bạn chỉ có thể bắt đầu khi giám thị cho phép."
                else:
                    message = "Ca thi đã hết thời gian làm bài."
                messagebox.showinfo(
                    "Trạng thái ca thi",
                    message,
                    parent=self,
                )
                self.refresh()
                return
            join_res, paper_res = pair
            self._portal_frame.pack_forget()
            self._active_room = _ExamRoomView(
                self,
                self.client,
                join_res,
                paper_res,
                on_exit=self._exit_exam_room,
            )
            self._active_room.pack(fill=tk.BOTH, expand=True)

        run_async(self, _check_waiting_and_join, _on_ready)

    def _exit_exam_room(self) -> None:
        if self._active_room is not None:
            self._active_room.destroy()
            self._active_room = None
        self._portal_frame.pack(fill=tk.BOTH, expand=True)
        self.refresh()

    def handle_push(self, action: str, data: dict[str, Any]) -> None:
        if self._active_room is not None:
            self._active_room.handle_push(action, data)

    def handle_reconnected(self) -> None:
        if self._active_room is not None:
            self._active_room.on_reconnected()


class _ExamRoomView(ttk.Frame):
    """Phòng làm bài thi tối giản, tập trung vào câu hỏi với đồng hồ chuẩn Server."""

    def __init__(
        self,
        parent: tk.Misc,
        client: SocketClient,
        join_info: dict[str, Any],
        paper_info: dict[str, Any],
        on_exit: Any,
    ) -> None:
        super().__init__(parent)
        self.client = client
        self.join_info = join_info
        self.paper_info = paper_info
        self.on_exit = on_exit
        self.session_id = int(join_info["exam_session_id"])
        self.questions: list[dict[str, Any]] = paper_info.get("questions", [])
        self.current_idx = 0
        self._closed = False
        self._shortcut_top = self.winfo_toplevel()
        self._shortcut_bindings: list[tuple[str, str]] = []

        self._base_remaining = int(paper_info.get("remaining_sec", join_info.get("remaining_sec", 0)))
        self._base_mono = time.monotonic()

        self._answers: dict[int, dict[str, Any]] = {}
        for q in self.questions:
            self._answers[q["question_id"]] = {"option_id": None, "is_flagged": False, "acked": False}

        for sa in paper_info.get("saved_answers", []):
            qid = int(sa["question_id"])
            if qid in self._answers:
                self._answers[qid] = {
                    "option_id": sa.get("option_id"),
                    "is_flagged": bool(sa.get("is_flagged")),
                    "acked": sa.get("option_id") is not None or bool(sa.get("is_flagged")),
                }

        username = (client.user or {}).get("username", "student")
        self.queue = PendingAnswerQueue(
            client=client,
            username=username,
            session_id=self.session_id,
            initial_seq=int(paper_info.get("last_seq", 0)),
            on_status_change=self._on_queue_status,
            on_answer_acked=self._on_answer_acked,
            on_server_time_sync=self._sync_timer,
            on_server_merge=self._merge_from_server,
        )

        for pending_it in self.queue.get_pending_snapshot():
            pqid = int(pending_it["question_id"])
            if pqid in self._answers:
                self._answers[pqid]["option_id"] = pending_it.get("option_id")
                if pending_it.get("is_flagged") is not None:
                    self._answers[pqid]["is_flagged"] = bool(pending_it.get("is_flagged"))
                self._answers[pqid]["acked"] = False

        self._nav_buttons: dict[int, tk.Button] = {}
        self.var_choice = tk.IntVar(value=-1)
        self.var_flag = tk.BooleanVar(value=False)

        self._build_ui()
        self._bind_shortcuts()
        self._render_question(self._find_initial_index())
        self.queue.start()
        if self.queue.pending_count() > 0:
            self.queue.trigger_flush_and_sync()
        elif join_info.get("resumed"):
            self.lbl_save_status.configure(text=f"✔ Đã khôi phục bài làm lúc {now_vn_hms()}", fg="#15803D")

        self.after(250, self._tick_timer)

    def _find_initial_index(self) -> int:
        for idx, q in enumerate(self.questions):
            if self._answers[q["question_id"]]["option_id"] is None:
                return idx
        return 0

    def _build_ui(self) -> None:
        # ---- Thanh đầu phòng thi (tối giản: Thông tin + Đồng hồ + Nộp bài) ----
        top = tk.Frame(self, bg=BG_HEADER, padx=14, pady=10)
        top.pack(fill=tk.X)

        info_txt = f"{self.join_info.get('subject_name', '')}  |  {self.join_info.get('session_name', '')}  |  Mã đề: {self.join_info.get('exam_code', '')}"
        tk.Label(top, text=info_txt, font=("Segoe UI", 10, "bold"), fg="white", bg=BG_HEADER).pack(side=tk.LEFT)

        make_button(top, "Nộp bài thi", self._submit_clicked, variant="danger", padx=14, pady=5).pack(side=tk.RIGHT, padx=(12, 0))

        self.lbl_timer = tk.Label(
            top,
            text="Còn lại: --:--",
            font=("Segoe UI", 13, "bold"),
            fg="#FACC15",
            bg=BG_HEADER,
        )
        self.lbl_timer.pack(side=tk.RIGHT, padx=10)

        # ---- Thanh trạng thái lưu bài ----
        save_bar = tk.Frame(self, bg=BG_MUTED, padx=14, pady=6, highlightbackground=BORDER_COLOR, highlightthickness=1)
        save_bar.pack(fill=tk.X)
        self.lbl_save_status = tk.Label(
            save_bar,
            text="✔ Tự động lưu ngay khi chọn đáp án",
            font=("Segoe UI", 9, "bold"),
            fg="#15803D",
            bg=BG_MUTED,
        )
        self.lbl_save_status.pack(side=tk.LEFT)

        self.lbl_progress = tk.Label(save_bar, text="", font=("Segoe UI", 9, "bold"), fg="#334155", bg=BG_MUTED)
        self.lbl_progress.pack(side=tk.RIGHT, padx=(8, 0))

        self.btn_sync_mini = make_button(
            save_bar,
            "Đồng bộ",
            lambda: run_async(self, self.queue.sync_now),
            padx=8,
            pady=2,
        )
        self.btn_sync_mini.pack(side=tk.RIGHT, padx=(0, 8))

        # ---- Thân phòng thi: Lưới câu hỏi (trái) + Nội dung câu hỏi (phải) ----
        body = tk.Frame(self, bg=BG_SURFACE)
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        left = ttk.LabelFrame(body, text="Câu hỏi")
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))

        nav_canvas = tk.Canvas(left, width=225, highlightthickness=0, bg=BG_APP)
        nav_scroll = ttk.Scrollbar(left, orient=tk.VERTICAL, command=nav_canvas.yview)
        nav_inner = tk.Frame(nav_canvas, bg=BG_APP)
        nav_inner.bind("<Configure>", lambda _e: nav_canvas.configure(scrollregion=nav_canvas.bbox("all")))
        nav_canvas.create_window((0, 0), window=nav_inner, anchor="nw")
        nav_canvas.configure(yscrollcommand=nav_scroll.set)
        nav_canvas.pack(side=tk.LEFT, fill=tk.Y, expand=True, padx=4, pady=4)
        nav_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        for idx, q in enumerate(self.questions):
            btn = tk.Button(
                nav_inner,
                text=str(idx + 1),
                width=4,
                height=1,
                font=("Segoe UI", 9, "bold"),
                command=lambda i=idx: self._render_question(i),
            )
            btn.grid(row=idx // 5, column=idx % 5, padx=3, pady=3)
            self._nav_buttons[q["question_id"]] = btn

        legend = tk.Frame(left, pady=6, bg=BG_APP)
        legend.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Label(legend, text="■ Xanh: Đã lưu   ■ Vàng: Chờ lưu   ⚑ Phân vân", font=("Segoe UI", 8), fg="#475569", bg=BG_APP).pack()

        right = tk.Frame(body, bg=BG_SURFACE, padx=20, pady=14)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.lbl_q_header = tk.Label(right, text="", font=("Segoe UI", 11, "bold"), fg="#0F172A", bg=BG_SURFACE, anchor="w")
        self.lbl_q_header.pack(fill=tk.X, pady=(0, 8))

        self.lbl_q_content = tk.Label(
            right,
            text="",
            font=("Segoe UI", 12),
            fg="#1E293B",
            bg=BG_SURFACE,
            justify=tk.LEFT,
            anchor="w",
            wraplength=680,
        )
        self.lbl_q_content.pack(fill=tk.X, pady=(0, 16))
        right.bind("<Configure>", lambda e: self.lbl_q_content.configure(wraplength=max(320, e.width - 60)))

        self.opt_frame = tk.Frame(right, bg=BG_SURFACE)
        self.opt_frame.pack(fill=tk.X, pady=6)
        self.opt_radios: list[tk.Radiobutton] = []
        for _ in range(4):
            rb = tk.Radiobutton(
                self.opt_frame,
                text="",
                variable=self.var_choice,
                value=-1,
                font=("Segoe UI", 11),
                bg=BG_MUTED,
                activebackground="#E0F2FE",
                selectcolor="#DBEAFE",
                anchor="w",
                justify=tk.LEFT,
                wraplength=640,
                padx=14,
                pady=10,
                indicatoron=True,
                cursor="hand2",
                command=self._on_option_selected,
            )
            rb.pack(fill=tk.X, pady=5)
            self.opt_radios.append(rb)

        ctrl_q = tk.Frame(right, bg=BG_SURFACE, pady=14)
        ctrl_q.pack(fill=tk.X, side=tk.BOTTOM)

        tk.Checkbutton(
            ctrl_q,
            text="⚑ Đánh dấu phân vân",
            variable=self.var_flag,
            command=self._on_flag_toggled,
            font=("Segoe UI", 10, "bold"),
            fg="#B45309",
            bg=BG_SURFACE,
            cursor="hand2",
        ).pack(side=tk.LEFT)

        make_button(ctrl_q, "Câu tiếp →", self._next_q, variant="primary").pack(side=tk.RIGHT, padx=(4, 0))
        make_button(ctrl_q, "← Câu trước", self._prev_q).pack(side=tk.RIGHT, padx=4)

    def _bind_shortcuts(self) -> None:
        top = self._shortcut_top
        for sequence, callback in (
            ("<Left>", self._key_prev),
            ("<Right>", self._key_next),
        ):
            binding_id = top.bind(sequence, callback, add="+")
            if binding_id:
                self._shortcut_bindings.append((sequence, binding_id))
        for idx in range(4):
            sequence = str(idx + 1)
            binding_id = top.bind(
                sequence,
                lambda _e, i=idx: self._select_option_index(i),
                add="+",
            )
            if binding_id:
                self._shortcut_bindings.append((sequence, binding_id))

    def _is_ui_active(self) -> bool:
        if self._closed:
            return False
        try:
            return bool(self.winfo_exists())
        except (tk.TclError, RuntimeError):
            return False

    def _unbind_shortcuts(self) -> None:
        for sequence, binding_id in self._shortcut_bindings:
            try:
                self._shortcut_top.unbind(sequence, binding_id)
            except (tk.TclError, RuntimeError):
                pass
        self._shortcut_bindings.clear()

    def destroy(self) -> None:
        self._closed = True
        self._unbind_shortcuts()
        if hasattr(self, "queue"):
            self.queue.stop()
        super().destroy()

    def _key_prev(self, _event: tk.Event) -> None:
        if self._is_ui_active() and self.winfo_ismapped():
            self._prev_q()

    def _key_next(self, _event: tk.Event) -> None:
        if self._is_ui_active() and self.winfo_ismapped():
            self._next_q()

    def _select_option_index(self, opt_idx: int) -> None:
        if not self._is_ui_active() or not self.winfo_ismapped() or not self.questions:
            return
        opts = self.questions[self.current_idx].get("options", [])
        if 0 <= opt_idx < len(opts):
            self.var_choice.set(opts[opt_idx]["option_id"])
            self._on_option_selected()

    def _render_question(self, idx: int) -> None:
        if not self._is_ui_active() or not self.questions:
            return
        idx = max(0, min(idx, len(self.questions) - 1))
        self.current_idx = idx
        q = self.questions[idx]
        qid = q["question_id"]
        st = self._answers[qid]

        self.lbl_q_header.configure(text=f"Câu {idx + 1} / {len(self.questions)}   (Chủ đề: {q.get('topic', '')} · {q.get('points', 0)} điểm)")
        self.lbl_q_content.configure(text=q["content"])

        opts = q.get("options", [])
        self.var_choice.set(st["option_id"] if st["option_id"] is not None else -1)
        self.var_flag.set(bool(st["is_flagged"]))

        for i, rb in enumerate(self.opt_radios):
            if i < len(opts):
                o = opts[i]
                rb.configure(text=f"{o['label']}. {o['content']}", value=o["option_id"])
                rb.pack(fill=tk.X, pady=5)
            else:
                rb.pack_forget()

        self._refresh_nav_styles()

    def _refresh_nav_styles(self) -> None:
        if not self._is_ui_active():
            return
        answered = 0
        for idx, q in enumerate(self.questions):
            qid = q["question_id"]
            st = self._answers[qid]
            btn = self._nav_buttons[qid]
            if st["option_id"] is not None:
                answered += 1

            prefix = "⚑" if st["is_flagged"] else ""
            btn.configure(text=f"{idx + 1}{prefix}")

            if idx == self.current_idx:
                btn.configure(relief=tk.SOLID, bd=2)
            else:
                btn.configure(relief=tk.RAISED, bd=1)

            if st["option_id"] is not None:
                if st["acked"]:
                    btn.configure(bg="#22C55E", fg="white")
                else:
                    btn.configure(bg="#FACC15", fg="black")
            elif st["is_flagged"]:
                btn.configure(bg="#FDBA74", fg="black")
            else:
                btn.configure(bg="#E2E8F0", fg="#0F172A")

        self.lbl_progress.configure(text=f"Đã làm: {answered}/{len(self.questions)}")

    def _on_option_selected(self) -> None:
        if not self._is_ui_active() or not self.questions:
            return
        q = self.questions[self.current_idx]
        qid = q["question_id"]
        opt_id = self.var_choice.get()
        if opt_id <= 0:
            return
        self._answers[qid]["option_id"] = opt_id
        self._answers[qid]["acked"] = False
        self._refresh_nav_styles()
        self.queue.enqueue_answer(qid, opt_id, self.var_flag.get())

    def _on_flag_toggled(self) -> None:
        if not self._is_ui_active() or not self.questions:
            return
        q = self.questions[self.current_idx]
        qid = q["question_id"]
        flagged = bool(self.var_flag.get())
        self._answers[qid]["is_flagged"] = flagged
        self._answers[qid]["acked"] = False
        self._refresh_nav_styles()
        self.queue.enqueue_flag(qid, flagged, self._answers[qid]["option_id"])

    def _prev_q(self) -> None:
        self._render_question(self.current_idx - 1)

    def _next_q(self) -> None:
        self._render_question(self.current_idx + 1)

    def _on_queue_status(self, code: str, text: str, _pending: int) -> None:
        color = {"SAVED": "#15803D", "SAVING": "#B45309", "OFFLINE": "#DC2626"}.get(code, "#334155")

        def _update() -> None:
            if self._is_ui_active():
                self.lbl_save_status.configure(text=text, fg=color)

        try:
            self.after(0, _update)
        except (tk.TclError, RuntimeError):
            pass

    def _on_answer_acked(self, qid: int, _seq: int) -> None:
        def _upd() -> None:
            if self._is_ui_active() and qid in self._answers:
                self._answers[qid]["acked"] = True
                self._refresh_nav_styles()
        try:
            self.after(0, _upd)
        except (tk.TclError, RuntimeError):
            pass

    def _sync_timer(self, remaining_sec: int) -> None:
        self._base_remaining = max(0, int(remaining_sec))
        self._base_mono = time.monotonic()

    def _merge_from_server(self, sync_res: dict[str, Any]) -> None:
        def _apply() -> None:
            if not self._is_ui_active():
                return
            for item in sync_res.get("answers", []):
                qid = int(item["question_id"])
                if qid in self._answers:
                    self._answers[qid]["option_id"] = item.get("option_id")
                    self._answers[qid]["is_flagged"] = bool(item.get("is_flagged"))
                    self._answers[qid]["acked"] = True
            self._render_question(self.current_idx)
        try:
            self.after(0, _apply)
        except (tk.TclError, RuntimeError):
            pass

    def _tick_timer(self) -> None:
        if not self._is_ui_active():
            return
        elapsed = time.monotonic() - self._base_mono
        rem = max(0, int(self._base_remaining - elapsed))
        mins, secs = divmod(rem, 60)
        hrs, mins = divmod(mins, 60)
        txt = f"Còn lại: {hrs:02d}:{mins:02d}:{secs:02d}" if hrs else f"Còn lại: {mins:02d}:{secs:02d}"
        fg = "#EF4444" if rem <= 60 else "#FACC15"
        self.lbl_timer.configure(text=txt, fg=fg)
        self.after(500, self._tick_timer)

    def on_reconnected(self) -> None:
        self.queue.trigger_flush_and_sync()

    def _submit_clicked(self) -> None:
        answered = sum(1 for v in self._answers.values() if v["option_id"] is not None)
        if not messagebox.askyesno(
            "Xác nhận nộp bài",
            f"Bạn đã trả lời {answered}/{len(self.questions)} câu.\nBạn có chắc chắn muốn nộp bài ngay?",
        ):
            return
        self._do_submit()

    def _do_submit(self) -> None:
        pending = self.queue.get_pending_snapshot()

        def _work() -> dict[str, Any]:
            return self.client.request(
                ACTIONS.SUBMIT_EXAM,
                {"exam_session_id": self.session_id, "answers": pending},
                timeout=15.0,
            )

        def _done(res: dict[str, Any]) -> None:
            if not self._is_ui_active():
                return
            self._closed = True
            self.queue.stop(remove_file=True)
            msg = f"Đã nộp bài thành công!\nTrạng thái: {res.get('status')}"
            if res.get("published") and res.get("score") is not None:
                msg += f"\nSố câu đúng: {res['correct_count']}/{res['total_questions']}\nĐiểm số: {res['score']}"
            else:
                msg += "\nĐiểm sẽ được công bố sau khi kết thúc chấm."
            messagebox.showinfo("Hoàn thành bài thi", msg)
            self.on_exit()

        run_async(self, _work, _done)

    def handle_push(self, action: str, data: dict[str, Any]) -> None:
        if (
            action == ACTIONS.FORCE_SUBMIT
            and int(data.get("exam_session_id", 0)) == self.session_id
            and self._is_ui_active()
        ):
            self._closed = True
            self.queue.stop(remove_file=True)
            msg = "Đã hết giờ làm bài! Server đã tự động thu bài của bạn từ các đáp án đã lưu."
            if data.get("published") and data.get("score") is not None:
                msg += f"\nĐiểm số: {data['score']}"
            messagebox.showinfo("Hết giờ thi", msg)
            self.on_exit()


class ProctorDashboardFrame(ttk.Frame):
    """Màn hình Giám thị coi thi: mở/đóng ca, theo dõi thí sinh thời gian thực, ghi sự cố, xuất biên bản."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._sessions: list[dict[str, Any]] = []
        self._build_ui()
        self._load_sessions()
        self.after(2500, self._auto_poll)

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)

        tk.Label(bar, text="Ca thi:", font=("Segoe UI", 9, "bold"), bg=BG_APP).pack(side=tk.LEFT)
        self.var_sess = tk.StringVar()
        self.cb_sess = ttk.Combobox(bar, textvariable=self.var_sess, state="readonly", width=38)
        self.cb_sess.pack(side=tk.LEFT, padx=(6, 6))
        self.cb_sess.bind("<<ComboboxSelected>>", lambda *_: self.refresh_status())

        make_button(bar, "↻", self._load_sessions, padx=8, pady=4).pack(side=tk.LEFT, padx=(0, 8))
        self.btn_open = make_button(bar, "▶ Bắt đầu ca", self._open_session, variant="success")
        self.btn_open.pack(side=tk.LEFT, padx=3)
        self.btn_close = make_button(bar, "■ Đóng ca & Thu bài", self._close_session, variant="danger")
        self.btn_close.pack(side=tk.LEFT, padx=3)

        make_button(bar, "Xuất biên bản", self._export_proctor_report).pack(side=tk.RIGHT, padx=(4, 0))
        make_button(bar, "Ghi sự cố", self._log_incident, variant="warning").pack(side=tk.RIGHT, padx=4)

        self.lbl_info = tk.Label(self, text="Chọn ca thi để giám sát", font=("Segoe UI", 10, "bold"), fg=BG_HEADER, bg=BG_APP, anchor="w", padx=10)
        self.lbl_info.pack(fill=tk.X)

        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=(4, 10))

        f1 = ttk.LabelFrame(pane, text="Danh sách thí sinh (tự cập nhật mỗi 2.5 giây)")
        pane.add(f1, weight=3)
        self.tree = build_treeview(
            f1,
            [
                ("seat", "SBD", 50),
                ("code", "Mã SV", 110),
                ("name", "Họ và tên", 190),
                ("exam_code", "Mã đề", 65),
                ("state", "Trạng thái", 155),
                ("done", "Đã làm", 80),
                ("saved", "Lưu lần cuối", 150),
                ("submitted", "Giờ nộp", 150),
            ],
            padx=6,
            pady=6,
        )

        f2 = ttk.LabelFrame(pane, text="Nhật ký sự cố phòng thi")
        pane.add(f2, weight=1)
        self.tree_inc = build_treeview(
            f2,
            [
                ("id", "ID", 45),
                ("sev", "Mức", 80),
                ("sv", "Thí sinh", 130),
                ("desc", "Mô tả sự cố", 460),
                ("time", "Thời gian", 160),
            ],
            height=4,
            padx=6,
            pady=6,
        )

    def _selected_session_id(self) -> int | None:
        raw = self.var_sess.get().strip()
        if not raw:
            return None
        return int(raw.split(" - ")[0])

    def _load_sessions(self) -> None:
        uid = (self.client.user or {}).get("id")
        run_async(self, lambda: self.client.request(ACTIONS.SESSION_LIST, {"proctor_id": uid}), self._on_sessions)

    def _on_sessions(self, res: dict[str, Any]) -> None:
        self._sessions = res.get("items", [])
        vals = [f"{s['id']} - {s['session_name']} ({s['room_name']}) [{s['status']}]" for s in self._sessions]
        self.cb_sess.configure(values=vals)
        if vals and self.var_sess.get() not in vals:
            self.var_sess.set(vals[0])
        self.refresh_status()

    def refresh_status(self) -> None:
        sid = self._selected_session_id()
        if not sid or not self.client.is_connected:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.SESSION_STATUS, {"exam_session_id": sid}),
            self._render_status,
            lambda _e: None,
        )

    def _render_status(self, res: dict[str, Any]) -> None:
        sess = res.get("session", {})
        status = sess.get("status", "")
        self.btn_open.configure(state=tk.NORMAL if status in ("PENDING", "WAITING") else tk.DISABLED)
        self.btn_close.configure(state=tk.NORMAL if status == "OPEN" else tk.DISABLED)

        rem = int(sess.get("remaining_sec", 0))
        m, s = divmod(rem, 60)
        self.lbl_info.configure(
            text=f"Trạng thái: {status}  |  Học phần: {sess.get('subject_name')}  |  Bắt đầu: {sess.get('started_at') or '-'}  |  Còn lại: {m:02d}:{s:02d}"
        )
        for it in self.tree.get_children():
            self.tree.delete(it)
        for c in res.get("candidates", []):
            self.tree.insert("", tk.END, values=(
                c["seat_no"],
                c.get("student_code") or c["username"],
                c["full_name"],
                c.get("exam_code") or "-",
                c["live_state"],
                f"{c['answered_count']}/{c['total_questions']}",
                c.get("saved_at") or "-",
                c.get("submitted_at") or "-",
            ))

        for it in self.tree_inc.get_children():
            self.tree_inc.delete(it)
        for inc in res.get("incidents", []):
            self.tree_inc.insert("", tk.END, values=(
                inc["id"], inc["severity"], inc.get("student_name") or "Chung", inc["description"], inc["created_at"]
            ))

    def _auto_poll(self) -> None:
        try:
            if self.winfo_ismapped():
                self.refresh_status()
            self.after(2500, self._auto_poll)
        except tk.TclError:
            pass

    def _open_session(self) -> None:
        sid = self._selected_session_id()
        if not sid:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.SESSION_OPEN, {"exam_session_id": sid}),
            lambda r: (messagebox.showinfo("Đã mở ca thi", f"Ca thi #{sid} đã bắt đầu!\nKết thúc dự kiến: {r['end_at']}"), self._load_sessions()),
        )

    def _close_session(self) -> None:
        sid = self._selected_session_id()
        if not sid:
            return
        if not messagebox.askyesno("Xác nhận", "Đóng ca thi và thu toàn bộ bài đang làm?"):
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.SESSION_CLOSE, {"exam_session_id": sid}),
            lambda r: (messagebox.showinfo("Đã đóng ca", f"Đã tự thu {r['auto_submitted']} bài."), self._load_sessions()),
        )

    def _log_incident(self) -> None:
        sid = self._selected_session_id()
        if not sid:
            return
        dlg = tk.Toplevel(self)
        dlg.title("Ghi nhận sự cố phòng thi")
        dlg.geometry("440x210")
        dlg.grab_set()

        v_sev = tk.StringVar(value="MEDIUM")
        tk.Label(dlg, text="Mức độ:").grid(row=0, column=0, sticky=tk.W, padx=12, pady=8)
        ttk.Combobox(dlg, textvariable=v_sev, values=["LOW", "MEDIUM", "HIGH"], state="readonly", width=14).grid(
            row=0, column=1, sticky=tk.W, padx=8, pady=8
        )
        tk.Label(dlg, text="Mô tả sự cố:").grid(row=1, column=0, sticky=tk.NW, padx=12, pady=6)
        txt = tk.Text(dlg, height=4, width=36)
        txt.grid(row=1, column=1, padx=8, pady=6)

        def _submit() -> None:
            desc = txt.get("1.0", tk.END).strip()
            if not desc:
                messagebox.showwarning("Thiếu thông tin", "Vui lòng nhập mô tả sự cố.", parent=dlg)
                return
            severity = v_sev.get()
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.INCIDENT_LOG, {"exam_session_id": sid, "severity": severity, "description": desc}),
                lambda _: (dlg.destroy(), self.refresh_status()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Lưu sự cố", command=_submit).grid(row=2, column=1, sticky=tk.E, padx=8, pady=10)

    def _export_proctor_report(self) -> None:
        sid = self._selected_session_id()
        if not sid:
            return
        save_to = filedialog.asksaveasfilename(defaultextension=".csv", initialfile=f"bien_ban_ca_{sid}.csv")
        if not save_to:
            return
        run_async(
            self,
            lambda: self.client.download_report(ACTIONS.PROCTOR_REPORT_EXPORT, {"exam_session_id": sid}, save_to),
            lambda p: messagebox.showinfo("Thành công", f"Đã lưu biên bản coi thi qua socket về:\n{p}"),
        )
