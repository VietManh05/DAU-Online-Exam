"""Giao diện phòng thi Sinh viên (làm đến đâu lưu đến đấy) & Bảng giám sát Giám thị (SUB-06)."""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

from common.protocol import ACTIONS
from common.utils import now_vn_hms
from client.local_queue import PendingAnswerQueue
from client.socket_client import SocketClient
from client.ui.helpers import format_err, run_async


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
        bar = tk.Frame(self._portal_frame, pady=8, padx=10)
        bar.pack(fill=tk.X)
        tk.Label(bar, text="Danh sách ca thi của bạn", font=("Segoe UI", 12, "bold")).pack(side=tk.LEFT)
        ttk.Button(bar, text="Làm mới", command=self.refresh).pack(side=tk.LEFT, padx=12)
        tk.Button(
            bar,
            text="Vào thi / Tiếp tục làm bài",
            command=self._enter_selected_exam,
            bg="#16A34A",
            fg="white",
            font=("Segoe UI", 10, "bold"),
            padx=12,
            pady=4,
            relief=tk.FLAT,
        ).pack(side=tk.RIGHT)

        cols = ("sid", "subject", "session", "room", "seat", "code", "state", "sub_status", "score")
        self.tree = ttk.Treeview(self._portal_frame, columns=cols, show="headings")
        for c, t, w in [
            ("sid", "Mã ca", 55),
            ("subject", "Học phần", 180),
            ("session", "Tên ca thi", 210),
            ("room", "Phòng", 110),
            ("seat", "SBD", 50),
            ("code", "Mã đề", 65),
            ("state", "Trạng thái ca", 95),
            ("sub_status", "Bài làm", 115),
            ("score", "Điểm", 65),
        ]:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        self.tree.bind("<Double-1>", lambda *_: self._enter_selected_exam())

    def refresh(self) -> None:
        if self._active_room is not None:
            return
        run_async(self, lambda: self.client.request(ACTIONS.LIST_MY_EXAMS, {}), self._render_exams)

    def _render_exams(self, res: dict[str, Any]) -> None:
        self._exams = res.get("items", [])
        for it in self.tree.get_children():
            self.tree.delete(it)
        for e in self._exams:
            sc = f"{e['score']}" if e.get("score") is not None else "-"
            self.tree.insert(
                "",
                tk.END,
                iid=str(e["exam_session_id"]),
                values=(
                    e["exam_session_id"],
                    e["subject_name"],
                    e["session_name"],
                    e["room_name"],
                    e["seat_no"],
                    e.get("exam_code") or "-",
                    e["session_status"],
                    e.get("submission_status") or "Chưa vào",
                    sc,
                ),
            )

    def _open_waiting_room(self, session_id: int) -> None:
        dlg = tk.Toplevel(self)
        dlg.title("Phòng chờ kỳ thi")
        dlg.geometry("520x230")
        dlg.grab_set()
        tk.Label(
            dlg,
            text="Bạn đang ở phòng chờ.\nChưa thể tải đề hoặc bắt đầu khi Giám thị chưa mở ca.",
            font=("Segoe UI", 12),
            justify=tk.CENTER,
        ).pack(pady=24)
        lbl = tk.Label(dlg, text="Đang chờ Giám thị mở ca...", font=("Segoe UI", 11, "bold"), fg="#2563EB")
        lbl.pack(pady=8)
        ttk.Button(dlg, text="Thoát phòng chờ", command=dlg.destroy).pack(pady=12)

        def poll() -> None:
            if not dlg.winfo_exists():
                return
            try:
                waiting = self.client.request(ACTIONS.JOIN_WAITING_ROOM, {"exam_session_id": session_id})
            except Exception:
                dlg.after(2000, poll)
                return
            if waiting.get("status") == "OPEN":
                lbl.configure(text="Giám thị đã mở ca. Đang vào bài thi...", fg="#15803D")
                dlg.after(300, dlg.destroy)
                self.after(350, self._enter_selected_exam_after_waiting)
                return
            lbl.configure(text="Đang chờ Giám thị mở ca...")
            dlg.after(2000, poll)

        def stop_on_close() -> None:
            dlg.destroy()

        dlg.protocol("WM_DELETE_WINDOW", stop_on_close)
        poll()

    def _enter_selected_exam_after_waiting(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        session_id = int(sel[0])

        def _join_and_fetch() -> tuple[dict[str, Any], dict[str, Any]]:
            join_res = self.client.request(ACTIONS.JOIN_EXAM, {"exam_session_id": session_id})
            paper_res = self.client.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": session_id})
            return join_res, paper_res

        def _on_ready(pair: tuple[dict[str, Any], dict[str, Any]]) -> None:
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

        run_async(self, _join_and_fetch, _on_ready)

    def _enter_selected_exam(self) -> None:
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Vui lòng chọn một ca thi")
            return
        session_id = int(sel[0])
        row = next((item for item in self._exams if item["exam_session_id"] == session_id), None)
        if row and row.get("session_status") in ("PENDING", "WAITING"):
            self._open_waiting_room(session_id)
            return

        def _join_and_fetch() -> tuple[dict[str, Any], dict[str, Any]]:
            join_res = self.client.request(ACTIONS.JOIN_EXAM, {"exam_session_id": session_id})
            paper_res = self.client.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": session_id})
            return join_res, paper_res

        def _on_ready(pair: tuple[dict[str, Any], dict[str, Any]]) -> None:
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

        run_async(self, _join_and_fetch, _on_ready)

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
    """Phòng làm bài thi trực tuyến với đồng hồ chuẩn Server và lưu từng câu ngay khi chọn."""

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

        # Đồng hồ đếm ngược neo theo time.monotonic() dựa trên remaining_sec của Server
        self._base_remaining = int(paper_info.get("remaining_sec", join_info.get("remaining_sec", 0)))
        self._base_mono = time.monotonic()

        # Trạng thái cục bộ từng câu: {question_id: {"option_id": ..., "is_flagged": bool, "acked": bool}}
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

        # Áp dụng lại các câu chưa ack còn lưu trong pending file (nếu vừa khôi phục sau khi crash)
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
        self._render_question(self._find_initial_index())
        self.queue.start()
        if self.queue.pending_count() > 0:
            self.queue.trigger_flush_and_sync()
        elif join_info.get("resumed"):
            self.lbl_save_status.configure(text=f"✔ Đã khôi phục bài làm lúc {now_vn_hms()}", fg="#15803D")

        self.after(250, self._tick_timer)

    def _find_initial_index(self) -> int:
        # Khôi phục tới câu chưa trả lời đầu tiên (hoặc câu cuối đã làm)
        for idx, q in enumerate(self.questions):
            if self._answers[q["question_id"]]["option_id"] is None:
                return idx
        return 0

    def _build_ui(self) -> None:
        # ---- Thanh đầu phòng thi ----
        top = tk.Frame(self, bg="#0F2942", padx=14, pady=10)
        top.pack(fill=tk.X)

        info_txt = f"{self.join_info.get('subject_name', '')}  |  {self.join_info.get('session_name', '')}  |  Mã đề: {self.join_info.get('exam_code', '')}"
        tk.Label(top, text=info_txt, font=("Segoe UI", 11, "bold"), fg="white", bg="#0F2942").pack(side=tk.LEFT)

        tk.Button(
            top,
            text="Nộp bài thi",
            command=self._submit_clicked,
            bg="#DC2626",
            fg="white",
            font=("Segoe UI", 10, "bold"),
            padx=14,
            pady=4,
            relief=tk.FLAT,
        ).pack(side=tk.RIGHT, padx=(10, 0))

        tk.Button(
            top,
            text="Đồng bộ ngay",
            command=lambda: run_async(self, self.queue.sync_now),
            bg="#2563EB",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=4,
            relief=tk.FLAT,
        ).pack(side=tk.RIGHT, padx=6)

        self.lbl_timer = tk.Label(
            top,
            text="Còn lại: --:--",
            font=("Segoe UI", 14, "bold"),
            fg="#FACC15",
            bg="#0F2942",
        )
        self.lbl_timer.pack(side=tk.RIGHT, padx=16)

        # ---- Thanh trạng thái lưu bài ----
        save_bar = tk.Frame(self, bg="#F8FAFC", padx=14, pady=6, highlightbackground="#CBD5E1", highlightthickness=1)
        save_bar.pack(fill=tk.X)
        self.lbl_save_status = tk.Label(
            save_bar,
            text="✔ Sẵn sàng — chọn đáp án sẽ lưu ngay lên Server",
            font=("Segoe UI", 10, "bold"),
            fg="#15803D",
            bg="#F8FAFC",
        )
        self.lbl_save_status.pack(side=tk.LEFT)
        self.lbl_progress = tk.Label(save_bar, text="", font=("Segoe UI", 10), fg="#334155", bg="#F8FAFC")
        self.lbl_progress.pack(side=tk.RIGHT)

        # ---- Thân phòng thi: Lưới câu hỏi (trái) + Nội dung câu hỏi (phải) ----
        body = tk.Frame(self, bg="#FFFFFF")
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        left = ttk.LabelFrame(body, text="Danh sách câu hỏi")
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))

        nav_canvas = tk.Canvas(left, width=230, highlightthickness=0)
        nav_scroll = ttk.Scrollbar(left, orient=tk.VERTICAL, command=nav_canvas.yview)
        nav_inner = tk.Frame(nav_canvas)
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

        legend = tk.Frame(left, pady=6)
        legend.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Label(legend, text="■ Xanh: Đã lưu   ■ Vàng: Chờ lưu   ⚑ Phân vân", font=("Segoe UI", 8), fg="#475569").pack()

        # Khu vực câu hỏi bên phải
        right = tk.Frame(body, bg="#FFFFFF", padx=18, pady=12)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.lbl_q_header = tk.Label(right, text="", font=("Segoe UI", 12, "bold"), fg="#0F172A", bg="#FFFFFF", anchor="w")
        self.lbl_q_header.pack(fill=tk.X, pady=(0, 8))

        self.lbl_q_content = tk.Label(
            right,
            text="",
            font=("Segoe UI", 12),
            fg="#1E293B",
            bg="#FFFFFF",
            justify=tk.LEFT,
            anchor="w",
            wraplength=680,
        )
        self.lbl_q_content.pack(fill=tk.X, pady=(0, 16))
        right.bind("<Configure>", lambda e: self.lbl_q_content.configure(wraplength=max(320, e.width - 60)))

        self.opt_frame = tk.Frame(right, bg="#FFFFFF")
        self.opt_frame.pack(fill=tk.X, pady=6)
        self.opt_radios: list[tk.Radiobutton] = []
        for _ in range(4):
            rb = tk.Radiobutton(
                self.opt_frame,
                text="",
                variable=self.var_choice,
                value=-1,
                font=("Segoe UI", 11),
                bg="#F8FAFC",
                activebackground="#E0F2FE",
                anchor="w",
                justify=tk.LEFT,
                wraplength=640,
                padx=12,
                pady=10,
                indicatoron=True,
                command=self._on_option_selected,
            )
            rb.pack(fill=tk.X, pady=5)
            self.opt_radios.append(rb)

        ctrl_q = tk.Frame(right, bg="#FFFFFF", pady=16)
        ctrl_q.pack(fill=tk.X, side=tk.BOTTOM)

        tk.Checkbutton(
            ctrl_q,
            text="⚑ Đánh dấu phân vân",
            variable=self.var_flag,
            command=self._on_flag_toggled,
            font=("Segoe UI", 10, "bold"),
            fg="#B45309",
            bg="#FFFFFF",
        ).pack(side=tk.LEFT)

        ttk.Button(ctrl_q, text="Câu tiếp theo →", command=self._next_q).pack(side=tk.RIGHT, padx=4)
        ttk.Button(ctrl_q, text="← Câu trước", command=self._prev_q).pack(side=tk.RIGHT, padx=4)

    def _render_question(self, idx: int) -> None:
        if not self.questions:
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

        self.lbl_progress.configure(text=f"Đã làm: {answered}/{len(self.questions)} câu")

    def _on_option_selected(self) -> None:
        if self._closed or not self.questions:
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
        if self._closed or not self.questions:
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
        try:
            self.after(0, lambda: self.lbl_save_status.configure(text=text, fg=color))
        except tk.TclError:
            pass

    def _on_answer_acked(self, qid: int, _seq: int) -> None:
        def _upd() -> None:
            if qid in self._answers:
                self._answers[qid]["acked"] = True
                self._refresh_nav_styles()
        try:
            self.after(0, _upd)
        except tk.TclError:
            pass

    def _sync_timer(self, remaining_sec: int) -> None:
        self._base_remaining = max(0, int(remaining_sec))
        self._base_mono = time.monotonic()

    def _merge_from_server(self, sync_res: dict[str, Any]) -> None:
        def _apply() -> None:
            for item in sync_res.get("answers", []):
                qid = int(item["question_id"])
                if qid in self._answers:
                    self._answers[qid]["option_id"] = item.get("option_id")
                    self._answers[qid]["is_flagged"] = bool(item.get("is_flagged"))
                    self._answers[qid]["acked"] = True
            self._render_question(self.current_idx)
        try:
            self.after(0, _apply)
        except tk.TclError:
            pass

    def _tick_timer(self) -> None:
        if self._closed:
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
        if action == ACTIONS.FORCE_SUBMIT and int(data.get("exam_session_id", 0)) == self.session_id and not self._closed:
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
        bar = tk.Frame(self, pady=8, padx=10)
        bar.pack(fill=tk.X)

        tk.Label(bar, text="Ca thi:", font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT)
        self.var_sess = tk.StringVar()
        self.cb_sess = ttk.Combobox(bar, textvariable=self.var_sess, state="readonly", width=42)
        self.cb_sess.pack(side=tk.LEFT, padx=8)
        self.cb_sess.bind("<<ComboboxSelected>>", lambda *_: self.refresh_status())

        ttk.Button(bar, text="Tải lại DS", command=self._load_sessions).pack(side=tk.LEFT, padx=2)
        tk.Button(bar, text="▶ Bắt đầu ca thi", command=self._open_session, bg="#16A34A", fg="white", font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=10, pady=4).pack(side=tk.LEFT, padx=6)
        tk.Button(bar, text="■ Đóng ca & Thu bài", command=self._close_session, bg="#DC2626", fg="white", font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=10, pady=4).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Ghi nhận sự cố", command=self._log_incident).pack(side=tk.RIGHT, padx=4)
        ttk.Button(bar, text="Xuất biên bản (.csv)", command=self._export_proctor_report).pack(side=tk.RIGHT, padx=4)

        self.lbl_info = tk.Label(self, text="Chọn ca thi để giám sát", font=("Segoe UI", 10, "bold"), fg="#0F2942", anchor="w", padx=10)
        self.lbl_info.pack(fill=tk.X)

        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)

        f1 = ttk.LabelFrame(pane, text="Danh sách thí sinh (tự cập nhật mỗi 2.5 giây)")
        pane.add(f1, weight=3)
        cols = ("seat", "code", "name", "exam_code", "state", "done", "saved", "submitted")
        self.tree = ttk.Treeview(f1, columns=cols, show="headings")
        for c, t, w in [
            ("seat", "SBD", 50),
            ("code", "Mã SV", 110),
            ("name", "Họ và tên", 190),
            ("exam_code", "Mã đề", 65),
            ("state", "Trạng thái", 155),
            ("done", "Đã làm", 80),
            ("saved", "Lưu lần cuối", 150),
            ("submitted", "Giờ nộp", 150),
        ]:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill=tk.BOTH, expand=True)

        f2 = ttk.LabelFrame(pane, text="Nhật ký sự cố phòng thi")
        pane.add(f2, weight=1)
        self.tree_inc = ttk.Treeview(f2, columns=("id", "sev", "sv", "desc", "time"), show="headings", height=4)
        for c, t, w in [("id", "ID", 45), ("sev", "Mức", 80), ("sv", "Thí sinh", 130), ("desc", "Mô tả sự cố", 460), ("time", "Thời gian", 160)]:
            self.tree_inc.heading(c, text=t)
            self.tree_inc.column(c, width=w)
        self.tree_inc.pack(fill=tk.BOTH, expand=True)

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
        if vals and not self.var_sess.get():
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
        rem = int(sess.get("remaining_sec", 0))
        m, s = divmod(rem, 60)
        self.lbl_info.configure(
            text=f"Trạng thái: {sess.get('status')}  |  Học phần: {sess.get('subject_name')}  |  Bắt đầu: {sess.get('started_at') or '-'}  |  Còn lại: {m:02d}:{s:02d}"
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
        desc = simpledialog.askstring("Ghi nhận sự cố", "Mô tả sự cố phòng thi:", parent=self)
        if not desc:
            return
        sev = simpledialog.askstring("Mức độ", "Nhập mức độ (LOW / MEDIUM / HIGH):", initialvalue="MEDIUM", parent=self) or "MEDIUM"
        run_async(
            self,
            lambda: self.client.request(ACTIONS.INCIDENT_LOG, {"exam_session_id": sid, "severity": sev.upper(), "description": desc}),
            lambda _: self.refresh_status(),
        )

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
