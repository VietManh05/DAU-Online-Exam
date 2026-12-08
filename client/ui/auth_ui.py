"""Màn hình kết nối Server, đăng nhập, thanh trạng thái chung và điều hướng theo 6 vai trò."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Any

from common.constants import (
    CONNECT_TIMEOUT_SEC,
    PORT,
    ROLE_ADMIN,
    ROLE_DAO_TAO,
    ROLE_GIAM_THI,
    ROLE_GIANG_VIEN,
    ROLE_KHOA,
    ROLE_TRUONG_KHOA,
    ROLE_KHAO_THI,
    ROLE_SINH_VIEN,
)
from common.protocol import ACTIONS
from client.socket_client import SocketClient, load_client_config, save_client_config
from client.ui.admin_manager_ui import AdminUsersFrame, ExamOfficeFrame, TrainingOrganizationFrame
from client.ui.exam_room_ui import ProctorDashboardFrame, StudentExamPortal
from client.ui.helpers import format_err, run_async
from client.ui.question_exam_ui import ExamBuilderFrame, QuestionBankFrame
from client.ui.result_report_ui import ReportAuditFrame, StaffResultFrame, StudentResultFrame


class ClientMainApp:
    """Ứng dụng Client Tkinter hoàn chỉnh với thanh trạng thái kết nối và phân luồng 6 vai trò."""

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("DAU Online Exam — Hệ thống Thi Trắc Nghiệm Trực Tuyến (Client)")
        self.root.geometry("1160x760")
        self.root.minsize(920, 620)
        self.root.configure(bg="#F1F5F9")

        try:
            ttk.Style().theme_use("clam")
        except tk.TclError:
            pass

        self.client = SocketClient(
            on_connection_change=self._on_conn_change,
            on_ping_update=self._on_ping_update,
            on_push=self._on_push,
            on_reconnected=self._on_reconnected,
            on_session_expired=self._on_session_expired,
        )

        self._student_portal: StudentExamPortal | None = None
        self._content_frame: tk.Frame | None = None

        self._build_layout()
        self._show_auth_screen()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_layout(self) -> None:
        # Thanh đầu ứng dụng
        self.header = tk.Frame(self.root, bg="#0F2942", padx=14, pady=8)
        self.header.pack(fill=tk.X)

        tk.Label(
            self.header,
            text="DAU ONLINE EXAM — CLIENT (TCP SOCKET)",
            font=("Segoe UI", 12, "bold"),
            fg="white",
            bg="#0F2942",
        ).pack(side=tk.LEFT)

        self.user_bar = tk.Frame(self.header, bg="#0F2942")
        self.user_bar.pack(side=tk.RIGHT)
        self.btn_notifications = tk.Button(
            self.user_bar,
            text="Thông báo",
            command=self._open_notifications,
            bg="#334155",
            fg="white",
            font=("Segoe UI", 9),
            relief=tk.FLAT,
            padx=8,
            pady=3,
        )
        self.btn_notifications.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_notifications.pack_forget()
        self.lbl_user = tk.Label(self.user_bar, text="Chưa đăng nhập", font=("Segoe UI", 10, "bold"), fg="#93C5FD", bg="#0F2942")
        self.lbl_user.pack(side=tk.LEFT, padx=(0, 12))

        self.btn_chpw = tk.Button(
            self.user_bar, text="Đổi mật khẩu", command=self._change_password,
            bg="#334155", fg="white", font=("Segoe UI", 9), relief=tk.FLAT, padx=8, pady=3,
        )
        self.btn_logout = tk.Button(
            self.user_bar, text="Đăng xuất", command=self._logout,
            bg="#DC2626", fg="white", font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=10, pady=3,
        )

        # Vùng nội dung chính
        self.main_area = tk.Frame(self.root, bg="#F1F5F9")
        self.main_area.pack(fill=tk.BOTH, expand=True)

        # Thanh trạng thái chung (Task 6.6)
        self.status_bar = tk.Frame(self.root, bg="#1E293B", padx=12, pady=5)
        self.status_bar.pack(fill=tk.X, side=tk.BOTTOM)

        self.lbl_conn_badge = tk.Label(
            self.status_bar,
            text="🔴 Chưa kết nối Server",
            font=("Segoe UI", 9, "bold"),
            fg="#FCA5A5",
            bg="#1E293B",
        )
        self.lbl_conn_badge.pack(side=tk.LEFT)

        self.lbl_status_info = tk.Label(
            self.status_bar,
            text="Server: -  |  Ping: - ms  |  Tài khoản: -  |  Giờ Server: -",
            font=("Segoe UI", 9),
            fg="#CBD5E1",
            bg="#1E293B",
        )
        self.lbl_status_info.pack(side=tk.RIGHT)

    def _clear_main(self) -> None:
        self._student_portal = None
        for w in self.main_area.winfo_children():
            w.destroy()

    def _show_auth_screen(self) -> None:
        self._clear_main()
        self.btn_chpw.pack_forget()
        self.btn_logout.pack_forget()
        self.btn_notifications.pack_forget()
        self.lbl_user.configure(text="Chưa đăng nhập")

        cfg = load_client_config()
        card = tk.Frame(self.main_area, bg="white", padx=32, pady=28, highlightbackground="#CBD5E1", highlightthickness=1)
        card.place(relx=0.5, rely=0.5, anchor=tk.CENTER)

        tk.Label(card, text="KẾT NỐI SERVER & ĐĂNG NHẬP", font=("Segoe UI", 14, "bold"), fg="#0F2942", bg="white").grid(
            row=0, column=0, columnspan=2, pady=(0, 14)
        )

        # Kết nối Server
        tk.Label(card, text="IP Server:", font=("Segoe UI", 10), bg="white").grid(row=1, column=0, sticky=tk.W, pady=5)
        self.var_host = tk.StringVar(value=str(cfg.get("host", "127.0.0.1")))
        ttk.Entry(card, textvariable=self.var_host, width=28).grid(row=1, column=1, padx=8, pady=5)

        tk.Label(card, text="Cổng TCP:", font=("Segoe UI", 10), bg="white").grid(row=2, column=0, sticky=tk.W, pady=5)
        self.var_port = tk.StringVar(value=str(cfg.get("port", PORT)))
        ttk.Entry(card, textvariable=self.var_port, width=28).grid(row=2, column=1, padx=8, pady=5)

        self.btn_connect = tk.Button(
            card,
            text="Kiểm tra / Kết nối TCP",
            command=self._connect_clicked,
            bg="#2563EB",
            fg="white",
            font=("Segoe UI", 10, "bold"),
            relief=tk.FLAT,
            padx=12,
            pady=5,
        )
        self.btn_connect.grid(row=3, column=1, sticky=tk.E, padx=8, pady=(4, 12))

        self.lbl_conn_msg = tk.Label(
            card,
            text=("✔ Đã sẵn sàng kết nối tới " + f"{self.client.host}:{self.client.port}") if self.client.is_connected else "Chưa kết nối tới Server",
            font=("Segoe UI", 9),
            fg="#15803D" if self.client.is_connected else "#64748B",
            bg="white",
        )
        self.lbl_conn_msg.grid(row=4, column=0, columnspan=2, pady=(0, 10))

        ttk.Separator(card, orient=tk.HORIZONTAL).grid(row=5, column=0, columnspan=2, sticky="ew", pady=8)

        # Đăng nhập
        tk.Label(card, text="Tên đăng nhập:", font=("Segoe UI", 10), bg="white").grid(row=6, column=0, sticky=tk.W, pady=5)
        self.var_user = tk.StringVar()
        ent_u = ttk.Entry(card, textvariable=self.var_user, width=28)
        ent_u.grid(row=6, column=1, padx=8, pady=5)

        tk.Label(card, text="Mật khẩu:", font=("Segoe UI", 10), bg="white").grid(row=7, column=0, sticky=tk.W, pady=5)
        self.var_pass = tk.StringVar()
        ent_p = ttk.Entry(card, textvariable=self.var_pass, show="*", width=28)
        ent_p.grid(row=7, column=1, padx=8, pady=5)
        ent_p.bind("<Return>", lambda *_: self._login_clicked())

        self.btn_login = tk.Button(
            card,
            text="Đăng nhập hệ thống",
            command=self._login_clicked,
            bg="#16A34A",
            fg="white",
            font=("Segoe UI", 10, "bold"),
            relief=tk.FLAT,
            padx=14,
            pady=6,
        )
        self.btn_login.grid(row=8, column=1, sticky=tk.E, padx=8, pady=(10, 6))

        tk.Label(
            card,
            text="Tài khoản mẫu (MK: 123456): admin · daotao01 · khaothi01 · gv01 · gt01 · sv001..sv030",
            font=("Segoe UI", 8),
            fg="#64748B",
            bg="white",
        ).grid(row=9, column=0, columnspan=2, pady=(8, 0))

    def _connect_clicked(self) -> None:
        host = self.var_host.get().strip()
        try:
            port = int(self.var_port.get().strip())
        except ValueError:
            messagebox.showerror("Lỗi", "Cổng TCP phải là số nguyên")
            return
        if not host:
            messagebox.showerror("Lỗi", "Vui lòng nhập địa chỉ IP Server")
            return

        self.btn_connect.configure(state=tk.DISABLED, text="Đang kết nối...")
        self.lbl_conn_msg.configure(text=f"Đang kết nối tới {host}:{port}...", fg="#B45309")

        def _work() -> dict[str, Any]:
            return self.client.connect(host, port, timeout=CONNECT_TIMEOUT_SEC)

        def _ok(info: dict[str, Any]) -> None:
            save_client_config(host, port)
            self.btn_connect.configure(state=tk.NORMAL, text="Kiểm tra / Kết nối TCP")
            self.lbl_conn_msg.configure(
                text=f"✔ Đã kết nối tới {host}:{port} (Server IP: {info.get('server_ip')})",
                fg="#15803D",
            )
            self._update_status_bar()

        def _err(exc: Exception) -> None:
            self.btn_connect.configure(state=tk.NORMAL, text="Kiểm tra / Kết nối TCP")
            self.lbl_conn_msg.configure(text=f"✘ Kết nối thất bại: {exc}", fg="#DC2626")
            messagebox.showerror("Lỗi kết nối", f"Không kết nối được tới {host}:{port}\n{exc}")

        run_async(self.root, _work, _ok, _err)

    def _login_clicked(self) -> None:
        uname = self.var_user.get().strip()
        pw = self.var_pass.get()
        if not uname or not pw:
            messagebox.showwarning("Thiếu thông tin", "Vui lòng nhập tên đăng nhập và mật khẩu")
            return

        host = self.var_host.get().strip()
        try:
            port = int(self.var_port.get().strip())
        except ValueError:
            messagebox.showerror("Lỗi", "Cổng TCP không hợp lệ")
            return

        self.btn_login.configure(state=tk.DISABLED, text="Đang đăng nhập...")

        def _work() -> dict[str, Any]:
            if not self.client.is_connected or self.client.host != host or self.client.port != port:
                self.client.connect(host, port, timeout=CONNECT_TIMEOUT_SEC)
                save_client_config(host, port)
            return self.client.login(uname, pw)

        def _ok(_res: dict[str, Any]) -> None:
            self._open_role_workspace()
            if _res.get("must_change_password"):
                self.root.after(
                    50,
                    lambda: messagebox.showinfo(
                        "Đổi mật khẩu bắt buộc",
                        "Tài khoản đang dùng mật khẩu mặc định. Vui lòng đổi ngay.",
                        parent=self.root,
                    ),
                )
                self.root.after(100, self._change_password)

        def _err(exc: Exception) -> None:
            self.btn_login.configure(state=tk.NORMAL, text="Đăng nhập hệ thống")
            messagebox.showerror("Đăng nhập thất bại", format_err(exc))

        run_async(self.root, _work, _ok, _err)

    def _open_role_workspace(self) -> None:
        """Mở giao diện đúng theo 1 trong 6 vai trò (Task 7.1)."""
        self._clear_main()
        user = self.client.user or {}
        role = user.get("role", "")
        head_tag = ""
        self.lbl_user.configure(text=f"{user.get('full_name')} ({user.get('username')} · {role}{head_tag})")
        self.btn_chpw.pack(side=tk.LEFT, padx=6)
        self.btn_logout.pack(side=tk.LEFT)
        self.btn_notifications.pack(side=tk.LEFT, padx=(0, 6))
        self._update_status_bar()

        nb = ttk.Notebook(self.main_area)
        nb.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        if role == ROLE_ADMIN:
            nb.add(AdminUsersFrame(nb, self.client), text="Quản trị Tài khoản & Phân quyền")
            nb.add(ReportAuditFrame(nb, self.client), text="Nhật ký hệ thống & Báo cáo")
        elif role == ROLE_DAO_TAO:
            nb.add(TrainingOrganizationFrame(nb, self.client), text="Học phần, Kế hoạch & Phòng thi")
            nb.add(ExamBuilderFrame(nb, self.client), text="Phòng Đào tạo - Duyệt yêu cầu kỳ thi")
            nb.add(ReportAuditFrame(nb, self.client), text="Báo cáo & Lưu trữ")
        elif role == ROLE_KHOA:
            nb.add(ExamBuilderFrame(nb, self.client), text="Khoa - Tạo đề & Chuyển Khảo thí")
            nb.add(ReportAuditFrame(nb, self.client), text="Báo cáo & Audit")
        elif role == ROLE_TRUONG_KHOA:
            nb.add(ExamBuilderFrame(nb, self.client), text="Trưởng Khoa - Duyệt đề")
            nb.add(ReportAuditFrame(nb, self.client), text="Audit phê duyệt")
        elif role == ROLE_KHAO_THI:
            nb.add(ExamOfficeFrame(nb, self.client), text="Bàn giao đề, Mã đề & Công bố")
            nb.add(StaffResultFrame(nb, self.client), text="Thống kê điểm & Phúc khảo")
            nb.add(ReportAuditFrame(nb, self.client), text="Xuất báo cáo, Lưu trữ & Audit")
        elif role == ROLE_GIANG_VIEN:
            nb.add(QuestionBankFrame(nb, self.client), text="Ngân hàng Câu hỏi & Nhập File")
            nb.add(ExamBuilderFrame(nb, self.client), text="Đề thi & Phê duyệt đề")
            nb.add(StaffResultFrame(nb, self.client), text="Thống kê & Xử lý Phúc khảo")
        elif role == ROLE_GIAM_THI:
            nb.add(ProctorDashboardFrame(nb, self.client), text="Phòng Coi Thi Trực Tiếp")
        elif role == ROLE_SINH_VIEN:
            portal = StudentExamPortal(nb, self.client)
            self._student_portal = portal
            nb.add(portal, text="Kỳ thi & Làm bài trực tuyến")
            nb.add(StudentResultFrame(nb, self.client), text="Kết quả & Phúc khảo")
        else:
            tk.Label(nb, text=f"Vai trò chưa hỗ trợ: {role}").pack(pady=40)

    def _open_notifications(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Thông báo")
        dlg.geometry("620x420")
        dlg.grab_set()
        tree = ttk.Treeview(dlg, columns=("id", "title", "message", "time", "read"), show="headings")
        for column, label, width in (
            ("id", "ID", 45),
            ("title", "Tiêu đề", 180),
            ("message", "Nội dung", 250),
            ("time", "Thời gian", 120),
            ("read", "Trạng thái", 80),
        ):
            tree.heading(column, text=label)
            tree.column(column, width=width)
        tree.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        def load() -> None:
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.NOTIFICATION_LIST, {}),
                lambda r: render(r.get("items", [])),
            )

        def render(items: list[dict[str, Any]]) -> None:
            for item in tree.get_children():
                tree.delete(item)
            for item in items:
                tree.insert(
                    "",
                    tk.END,
                    iid=str(item["id"]),
                    values=(
                        item["id"],
                        item["title"],
                        item.get("message", ""),
                        item["created_at"],
                        "Đã đọc" if item["is_read"] else "Chưa đọc",
                    ),
                )

        def mark_read() -> None:
            selection = tree.selection()
            if not selection:
                return
            notification_id = int(selection[0])
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.NOTIFICATION_READ, {"notification_id": notification_id}),
                lambda _: load(),
            )

        actions = tk.Frame(dlg)
        actions.pack(fill=tk.X, padx=8, pady=6)
        ttk.Button(actions, text="Làm mới", command=load).pack(side=tk.LEFT, padx=4)
        ttk.Button(actions, text="Đánh dấu đã đọc", command=mark_read).pack(side=tk.LEFT, padx=4)
        load()

    def _change_password(self) -> None:
        old_pw = simpledialog.askstring("Đổi mật khẩu", "Mật khẩu hiện tại:", show="*", parent=self.root)
        if not old_pw:
            return
        new_pw = simpledialog.askstring("Đổi mật khẩu", "Mật khẩu mới (>= 4 ký tự):", show="*", parent=self.root)
        if not new_pw:
            return
        run_async(
            self.root,
            lambda: self.client.request(ACTIONS.CHANGE_PASSWORD, {"old_password": old_pw, "new_password": new_pw}),
            lambda _: messagebox.showinfo("Thành công", "Đã đổi mật khẩu thành công"),
        )

    def _logout(self) -> None:
        self.client.logout()
        self._show_auth_screen()
        self._update_status_bar()

    def _on_conn_change(self, connected: bool, detail: str) -> None:
        def _upd() -> None:
            if connected:
                self.lbl_conn_badge.configure(text=f"🟢 Kết nối ({detail})", fg="#4ADE80")
            else:
                self.lbl_conn_badge.configure(text=f"🔴 {detail}", fg="#FCA5A5")
            self._update_status_bar()
        try:
            self.root.after(0, _upd)
        except tk.TclError:
            pass

    def _on_ping_update(self, rtt_ms: int | None, server_time: str) -> None:
        try:
            self.root.after(0, self._update_status_bar)
        except tk.TclError:
            pass

    def _update_status_bar(self) -> None:
        addr = f"{self.client.host}:{self.client.port}" if self.client.is_connected else "-"
        ping = f"{self.client.last_ping_ms}" if self.client.last_ping_ms is not None else "-"
        uname = (self.client.user or {}).get("username", "-")
        stime = self.client.last_server_time or "-"
        self.lbl_status_info.configure(
            text=f"Server: {addr}  |  Ping: {ping} ms  |  Tài khoản: {uname}  |  Giờ Server: {stime}"
        )

    def _on_reconnected(self, resumed: bool) -> None:
        def _upd() -> None:
            self._update_status_bar()
            if resumed and self._student_portal is not None:
                self._student_portal.handle_reconnected()
        try:
            self.root.after(0, _upd)
        except tk.TclError:
            pass

    def _on_session_expired(self, reason: str) -> None:
        def _upd() -> None:
            messagebox.showwarning("Phiên hết hạn", f"Phiên đăng nhập không còn hợp lệ: {reason}\nVui lòng đăng nhập lại.")
            self._show_auth_screen()
        try:
            self.root.after(0, _upd)
        except tk.TclError:
            pass

    def _on_push(self, action: str, data: dict[str, Any]) -> None:
        def _handle() -> None:
            if action == "SESSION_KICKED":
                messagebox.showwarning("Đăng nhập nơi khác", data.get("reason", "Tài khoản đã đăng nhập ở máy khác."))
                self._show_auth_screen()
            elif action == ACTIONS.SERVER_SHUTDOWN:
                self.lbl_conn_badge.configure(text="🔴 Server đã tắt — đang chờ kết nối lại...", fg="#FCA5A5")
            elif action == ACTIONS.FORCE_SUBMIT and self._student_portal is not None:
                self._student_portal.handle_push(action, data)
        try:
            self.root.after(0, _handle)
        except tk.TclError:
            pass

    def _on_close(self) -> None:
        self.client.disconnect()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
