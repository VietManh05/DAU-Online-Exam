"""Giao diện Kết quả, Thống kê, Phúc khảo (SUB-07) và Báo cáo, Lưu trữ, Nhật ký (SUB-08)."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

from common.protocol import ACTIONS
from client.socket_client import SocketClient
from client.ui.helpers import (
    BG_APP,
    BG_HEADER,
    build_treeview,
    format_err,
    make_button,
    run_async,
    show_text_modal,
)


class StudentResultFrame(ttk.Frame):
    """Sinh viên xem điểm đã công bố, chi tiết bài làm và gửi yêu cầu phúc khảo."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._results: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)
        tk.Label(bar, text="Kết quả thi & Phúc khảo", font=("Segoe UI", 11, "bold"), fg=BG_HEADER, bg=BG_APP).pack(side=tk.LEFT)
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT, padx=(4, 0))
        make_button(bar, "Gửi phúc khảo", self._send_review, variant="warning").pack(side=tk.RIGHT, padx=4)
        make_button(bar, "Xem bài làm", self._view_detail, variant="primary").pack(side=tk.RIGHT, padx=4)

        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        f1 = ttk.LabelFrame(pane, text="Điểm các ca thi đã công bố (nhấp đúp để xem chi tiết)")
        pane.add(f1, weight=2)
        self.tree = build_treeview(
            f1,
            [
                ("id", "ID KQ", 55),
                ("sid", "Mã ca", 55),
                ("subj", "Học phần", 180),
                ("sess", "Ca thi", 210),
                ("code", "Mã đề", 65),
                ("correct", "Số câu đúng", 95),
                ("score", "Điểm", 75),
                ("time", "Giờ chấm", 160),
            ],
            padx=6,
            pady=6,
        )
        self.tree.bind("<Double-1>", lambda *_: self._view_detail())

        f2 = ttk.LabelFrame(pane, text="Yêu cầu phúc khảo đã gửi")
        pane.add(f2, weight=1)
        self.tree_rev = build_treeview(
            f2,
            [
                ("id", "ID", 45),
                ("sess", "Ca thi", 200),
                ("score", "Điểm hiện tại", 95),
                ("reason", "Lý do phúc khảo", 260),
                ("status", "Trạng thái", 105),
                ("note", "Phản hồi", 220),
            ],
            height=5,
            padx=6,
            pady=6,
        )

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.GET_RESULT, {}), self._render_results)
        run_async(self, lambda: self.client.request(ACTIONS.REVIEW_LIST, {}), self._render_reviews)

    def _render_results(self, res: dict[str, Any]) -> None:
        self._results = res.get("items", [])
        for it in self.tree.get_children():
            self.tree.delete(it)
        for r in self._results:
            self.tree.insert("", tk.END, iid=str(r["id"]), values=(
                r["id"], r["exam_session_id"], r["subject_name"], r["session_name"],
                r["exam_code"], f"{r['correct_count']}/{r['total_questions']}", r["score"], r["graded_at"]
            ))

    def _render_reviews(self, res: dict[str, Any]) -> None:
        for it in self.tree_rev.get_children():
            self.tree_rev.delete(it)
        for rv in res.get("items", []):
            self.tree_rev.insert("", tk.END, values=(
                rv["id"], rv["session_name"], rv["score"], rv["reason"], rv["status"], rv.get("resolution_note", "")
            ))

    def _view_detail(self) -> None:
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Vui lòng chọn 1 kết quả thi để xem")
            return
        rid = int(sel[0])
        row = next((x for x in self._results if x["id"] == rid), None)
        if not row:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.GET_RESULT, {"exam_session_id": row["exam_session_id"]}),
            self._show_detail_modal,
        )

    def _show_detail_modal(self, res: dict[str, Any]) -> None:
        lines = [
            f"Ca thi: {res.get('session_name')}  |  Mã đề: {res.get('exam_code')}  |  Điểm: {res.get('score')}",
            "=" * 70,
        ]
        for d in res.get("details", []):
            mark = "✔ ĐÚNG" if d["is_correct"] else ("✘ SAI" if d["selected_option_id"] else "○ Bỏ trống")
            lines.append(f"Câu {d['display_order']}: {mark} ({d['points']}đ) — {d['content']}")
        show_text_modal(self, f"Chi tiết bài làm - Điểm: {res.get('score')}", "\n".join(lines), "760x500")

    def _send_review(self) -> None:
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Chọn 1 kết quả thi để phúc khảo")
            return
        rid = int(sel[0])
        reason = simpledialog.askstring("Yêu cầu phúc khảo", "Nhập lý do phúc khảo:", parent=self)
        if not reason:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.REVIEW_REQUEST, {"result_id": rid, "reason": reason}),
            lambda _: (messagebox.showinfo("Đã gửi", "Yêu cầu phúc khảo đã được ghi nhận."), self.refresh()),
        )


class StaffResultFrame(ttk.Frame):
    """Phòng Khảo thí: Duyệt điểm, Công bố/Ẩn điểm, Thống kê, Xuất bảng điểm & Xử lý phúc khảo."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._sessions: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)

        tk.Label(bar, text="Ca thi:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_sess = tk.StringVar()
        self.cb_sess = ttk.Combobox(bar, textvariable=self.var_sess, state="readonly", width=36)
        self.cb_sess.pack(side=tk.LEFT, padx=(6, 10))
        self.cb_sess.bind("<<ComboboxSelected>>", lambda *_: self._on_session_changed())

        make_button(bar, "Duyệt điểm", self._approve_results, variant="primary").pack(side=tk.LEFT, padx=3)
        self.btn_publish = make_button(bar, "Công bố điểm", self._toggle_publish, variant="success")
        self.btn_publish.pack(side=tk.LEFT, padx=3)
        make_button(bar, "Xuất CSV", lambda: self._export("csv")).pack(side=tk.LEFT, padx=(10, 3))
        make_button(bar, "Xuất XLSX", lambda: self._export("xlsx")).pack(side=tk.LEFT, padx=3)
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT)

        self.lbl_stats = tk.Label(self, text="Chọn ca thi để xem thống kê điểm", font=("Segoe UI", 10, "bold"), fg=BG_HEADER, bg=BG_APP, anchor="w", padx=10)
        self.lbl_stats.pack(fill=tk.X, pady=(0, 4))

        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        f1 = ttk.LabelFrame(pane, text="Bảng điểm thí sinh trong ca")
        pane.add(f1, weight=1)
        self.tree_scores = build_treeview(
            f1,
            [
                ("user", "TK", 90),
                ("code", "Mã SV", 110),
                ("name", "Họ tên", 200),
                ("exam_code", "Mã đề", 65),
                ("correct", "Đúng", 75),
                ("score", "Điểm", 70),
                ("status", "Trạng thái", 120),
            ],
            height=6,
            padx=6,
            pady=6,
        )

        f2 = ttk.LabelFrame(pane, text="Danh sách yêu cầu phúc khảo")
        pane.add(f2, weight=1)
        rb = tk.Frame(f2, bg=BG_APP, padx=6, pady=4)
        rb.pack(fill=tk.X)
        make_button(rb, "Chấp nhận & Điều chỉnh điểm", lambda: self._process_review("APPROVED"), variant="success").pack(side=tk.LEFT, padx=(0, 4))
        make_button(rb, "Từ chối phúc khảo", lambda: self._process_review("REJECTED"), variant="danger").pack(side=tk.LEFT, padx=4)

        self.tree_rev = build_treeview(
            f2,
            [
                ("id", "ID", 45),
                ("sv", "Sinh viên", 170),
                ("sess", "Ca thi", 180),
                ("score", "Điểm", 65),
                ("reason", "Lý do", 220),
                ("status", "Trạng thái", 95),
                ("note", "Ghi chú", 160),
            ],
            height=5,
            padx=6,
            pady=(0, 6),
        )

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.SESSION_LIST, {}), self._on_sessions)
        run_async(self, lambda: self.client.request(ACTIONS.REVIEW_LIST, {}), self._render_reviews)

    def _selected_session(self) -> dict[str, Any] | None:
        raw = self.var_sess.get().strip()
        if not raw:
            return None
        sid = int(raw.split(" - ")[0])
        return next((s for s in self._sessions if s["id"] == sid), None)

    def _on_sessions(self, res: dict[str, Any]) -> None:
        self._sessions = res.get("items", [])
        vals = [f"{s['id']} - {s['session_name']} [{s['status']}]" for s in self._sessions]
        self.cb_sess.configure(values=vals)
        if vals and self.var_sess.get() not in vals:
            self.var_sess.set(vals[0])
        self._on_session_changed()

    def _on_session_changed(self) -> None:
        sess = self._selected_session()
        if sess and sess.get("results_published"):
            self.btn_publish.configure(text="Ẩn điểm", bg="#D97706")
        else:
            self.btn_publish.configure(text="Công bố điểm", bg="#16A34A")
        self._load_session_stats()

    def _load_session_stats(self) -> None:
        sess = self._selected_session()
        if not sess:
            return
        sid = sess["id"]
        run_async(self, lambda: self.client.request(ACTIONS.STATS_SCORE, {"exam_session_id": sid}), self._render_stats)
        run_async(self, lambda: self.client.request(ACTIONS.GET_RESULT, {"exam_session_id": sid}), self._render_scores)

    def _render_stats(self, st: dict[str, Any]) -> None:
        dist = "  ".join(f"{k}:{v}" for k, v in st.get("distribution", {}).items())
        self.lbl_stats.configure(
            text=(
                f"Dự thi: {st['attended']}/{st['registered']} (Vắng: {st['absent']})  |  "
                f"TB: {st['avg_score']}  |  Cao nhất: {st['max_score']}  |  Thấp nhất: {st['min_score']}  |  Phổ điểm: [{dist}]"
            )
        )

    def _render_scores(self, res: dict[str, Any]) -> None:
        for it in self.tree_scores.get_children():
            self.tree_scores.delete(it)
        for r in res.get("items", []):
            self.tree_scores.insert("", tk.END, values=(
                r["username"], r.get("student_code") or "", r["full_name"],
                r["exam_code"], f"{r['correct_count']}/{r['total_questions']}", r["score"], r["submission_status"]
            ))

    def _render_reviews(self, res: dict[str, Any]) -> None:
        for it in self.tree_rev.get_children():
            self.tree_rev.delete(it)
        for rv in res.get("items", []):
            self.tree_rev.insert("", tk.END, iid=str(rv["id"]), values=(
                rv["id"], f"{rv['username']} - {rv['full_name']}", rv["session_name"],
                rv["score"], rv["reason"], rv["status"], rv.get("resolution_note", "")
            ))

    def _approve_results(self) -> None:
        sess = self._selected_session()
        if not sess:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.APPROVE_RESULTS, {"exam_session_id": sess["id"]}),
            lambda _: (messagebox.showinfo("Thành công", "Đã duyệt kết quả ca thi."), self.refresh()),
        )

    def _toggle_publish(self) -> None:
        sess = self._selected_session()
        if not sess:
            return
        target = not bool(sess.get("results_published"))
        run_async(
            self,
            lambda: self.client.request(ACTIONS.PUBLISH_RESULTS, {"exam_session_id": sess["id"], "publish": target}),
            lambda _: self.refresh(),
        )

    def _export(self, fmt: str) -> None:
        sess = self._selected_session()
        if not sess:
            return
        sid = sess["id"]
        save_to = filedialog.asksaveasfilename(defaultextension=f".{fmt}", initialfile=f"bang_diem_ca_{sid}.{fmt}")
        if not save_to:
            return
        run_async(
            self,
            lambda: self.client.download_report(ACTIONS.REPORT_EXPORT, {"exam_session_id": sid, "format": fmt}, save_to),
            lambda p: messagebox.showinfo("Xuất file thành công", f"Đã tải bảng điểm về:\n{p}"),
        )

    def _process_review(self, decision: str) -> None:
        sel = self.tree_rev.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Chọn 1 yêu cầu phúc khảo trong bảng")
            return
        rid = int(sel[0])
        new_score = None
        if decision == "APPROVED":
            new_score = simpledialog.askfloat("Điều chỉnh điểm", "Nhập điểm mới (0 - 10):", minvalue=0.0, maxvalue=10.0, parent=self)
            if new_score is None:
                return
        note = simpledialog.askstring("Xử lý phúc khảo", "Ghi chú kết quả phúc khảo:", parent=self) or ""
        run_async(
            self,
            lambda: self.client.request(ACTIONS.REVIEW_PROCESS, {
                "review_request_id": rid, "decision": decision, "new_score": new_score, "resolution_note": note
            }),
            lambda _: self.refresh(),
        )


class AuditLogFrame(ttk.Frame):
    """Màn hình Nhật ký hệ thống (Audit Log) gọn nhẹ cho Admin hoặc tab con."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        ab = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        ab.pack(fill=tk.X)
        tk.Label(ab, text="Tài khoản:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_au_user = tk.StringVar()
        eu = ttk.Entry(ab, textvariable=self.var_au_user, width=16)
        eu.pack(side=tk.LEFT, padx=(4, 10))
        eu.bind("<Return>", lambda *_: self.refresh())

        tk.Label(ab, text="Hành động:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_au_act = tk.StringVar()
        ea = ttk.Entry(ab, textvariable=self.var_au_act, width=20)
        ea.pack(side=tk.LEFT, padx=(4, 10))
        ea.bind("<Return>", lambda *_: self.refresh())

        make_button(ab, "Lọc", self.refresh, variant="primary").pack(side=tk.LEFT)

        self.tree_audit = build_treeview(
            self,
            [
                ("id", "ID", 50),
                ("time", "Thời gian", 155),
                ("user", "Tài khoản", 110),
                ("ip", "IP", 110),
                ("action", "Hành động", 150),
                ("target", "Đối tượng", 110),
                ("detail", "Chi tiết", 300),
            ],
            padx=10,
            pady=(0, 10),
        )

    def refresh(self) -> None:
        username = self.var_au_user.get().strip()
        action = self.var_au_act.get().strip()
        run_async(
            self,
            lambda: self.client.request(ACTIONS.AUDIT_LIST, {
                "username": username,
                "action": action,
                "limit": 200,
            }),
            self._render_audits,
        )

    def _render_audits(self, res: dict[str, Any]) -> None:
        for it in self.tree_audit.get_children():
            self.tree_audit.delete(it)
        for a in res.get("items", []):
            self.tree_audit.insert("", tk.END, values=(
                a["id"], a["created_at"], a["username"], a["ip_addr"],
                a["action"], f"{a['target_type']}:{a['target_id']}", a["detail"],
            ))


class ReportAuditFrame(ttk.Frame):
    """Đào tạo & Khảo thí: Lưu trữ hồ sơ (.ZIP), Xuất báo cáo & Nhật ký hệ thống."""

    def __init__(self, parent: tk.Misc, client: SocketClient, show_export: bool = True) -> None:
        super().__init__(parent)
        self.client = client
        self._show_export = show_export
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # Khối trên: Lưu trữ & Xuất báo cáo
        f1 = ttk.LabelFrame(pane, text="Lịch sử ca thi & Đóng gói lưu trữ")
        pane.add(f1, weight=1)

        top = tk.Frame(f1, bg=BG_APP, padx=6, pady=6)
        top.pack(fill=tk.X)
        tk.Label(top, text="Ca thi:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_sess = tk.StringVar()
        self.cb_sess = ttk.Combobox(top, textvariable=self.var_sess, state="readonly", width=36)
        self.cb_sess.pack(side=tk.LEFT, padx=8)
        make_button(top, "Đóng gói hồ sơ (.ZIP)", self._archive, variant="primary").pack(side=tk.LEFT, padx=4)
        if self._show_export:
            make_button(top, "Xuất CSV", lambda: self._export("csv")).pack(side=tk.LEFT, padx=4)
            make_button(top, "Xuất XLSX", lambda: self._export("xlsx")).pack(side=tk.LEFT, padx=4)
        make_button(top, "Làm mới", self.refresh).pack(side=tk.RIGHT)

        self.tree_hist = build_treeview(
            f1,
            [
                ("id", "ID", 50),
                ("name", "Ca thi (đã đóng/lưu trữ)", 240),
                ("subj", "Học phần", 170),
                ("room", "Phòng", 110),
                ("status", "Trạng thái", 100),
                ("cnt", "Số bài", 70),
                ("avg", "Điểm TB", 75),
            ],
            height=6,
            padx=6,
            pady=(0, 6),
        )

        # Khối dưới: Audit Log
        f2 = ttk.LabelFrame(pane, text="Nhật ký hệ thống (Audit Log)")
        pane.add(f2, weight=1)
        self.audit_view = AuditLogFrame(f2, self.client)
        self.audit_view.pack(fill=tk.BOTH, expand=True)

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.SESSION_LIST, {}), self._on_sessions)
        run_async(self, lambda: self.client.request(ACTIONS.EXAM_HISTORY_LIST, {}), self._render_history)
        self.audit_view.refresh()

    def _on_sessions(self, res: dict[str, Any]) -> None:
        vals = [f"{s['id']} - {s['session_name']} [{s['status']}]" for s in res.get("items", [])]
        self.cb_sess.configure(values=vals)
        if vals and not self.var_sess.get():
            self.var_sess.set(vals[0])

    def _render_history(self, res: dict[str, Any]) -> None:
        for it in self.tree_hist.get_children():
            self.tree_hist.delete(it)
        for h in res.get("items", []):
            self.tree_hist.insert("", tk.END, values=(
                h["id"], h["session_name"], h["subject_name"], h["room_name"],
                h["status"], h["result_count"], h.get("avg_score") or "-",
            ))

    def _selected_session_id(self) -> int | None:
        raw = self.var_sess.get().strip()
        return int(raw.split(" - ")[0]) if raw else None

    def _export(self, fmt: str) -> None:
        sid = self._selected_session_id()
        if not sid:
            return
        save_to = filedialog.asksaveasfilename(defaultextension=f".{fmt}", initialfile=f"bang_diem_ca_{sid}.{fmt}")
        if not save_to:
            return
        run_async(
            self,
            lambda: self.client.download_report(ACTIONS.REPORT_EXPORT, {"exam_session_id": sid, "format": fmt}, save_to),
            lambda p: messagebox.showinfo("Xuất file thành công", f"Đã lưu bảng điểm tại:\n{p}"),
        )

    def _archive(self) -> None:
        sid = self._selected_session_id()
        if not sid:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.ARCHIVE_BUILD, {"exam_session_id": sid}),
            lambda r: (messagebox.showinfo("Đóng gói hồ sơ", f"Đã lưu trữ: {r['archive_name']}\nSHA-256: {r['sha256']}"), self.refresh()),
        )
