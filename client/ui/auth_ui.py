"""Màn hình đăng nhập gọn nhẹ, thanh trạng thái chung và điều hướng tinh gọn theo vai trò."""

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
    ROLE_KHAO_THI,
    ROLE_KHOA,
    ROLE_SINH_VIEN,
    ROLE_TRUONG_KHOA,
)
from common.protocol import ACTIONS
from client.socket_client import SocketClient, load_client_config, save_client_config
from client.ui.admin_manager_ui import (
    AdminUsersFrame,
    ClientServerMonitorFrame,
    ExamOfficeFrame,
    TrainingAccountsFrame,
)
from client.ui.exam_room_ui import ProctorDashboardFrame, StudentExamPortal
from client.ui.helpers import (
    BG_APP,
    BG_HEADER,
    BG_SUBHEADER,
    BG_SURFACE,
    BORDER_COLOR,
    TEXT_SECONDARY,
    build_treeview,
    configure_ttk_theme,
    format_err,
    make_button,
    run_async,
)
from client.ui.question_exam_ui import (
    FacultyWorkflowFrame,
    HeadApprovalFrame,
    LecturerRequestsFrame,
    QuestionBankFrame,
    TrainingRequestApprovalFrame,
)
from client.ui.result_report_ui import AuditLogFrame, ReportAuditFrame, StaffResultFrame, StudentResultFrame


class ClientMainApp:
    """Ứng dụng Client Tkinter tinh gọn với thanh trạng thái kết nối và phân luồng theo vai trò."""

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("DAU Online Exam — Hệ thống Thi Trắc Nghiệm Trực Tuyến")
        self.root.geometry("1160x760")
        self.root.minsize(920, 620)
        self.root.configure(bg=BG_APP)
        configure_ttk_theme(self.root)

        self.client = SocketClient(
            on_connection_change=self._on_conn_change,
            on_ping_update=self._on_ping_update,
            on_push=self._on_push,
            on_reconnected=self._on_reconnected,
            on_session_expired=self._on_session_expired,
        )

        self._student_portal: StudentExamPortal | None = None
        self._build_layout()
        self._show_auth_screen()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_layout(self) -> None:
        # Thanh đầu ứng dụng
        self.header = tk.Frame(self.root, bg=BG_HEADER, padx=16, pady=9)
        self.header.pack(fill=tk.X)

        tk.Label(
            self.header,
            text="DAU ONLINE EXAM",
            font=("Segoe UI", 12, "bold"),
            fg="white",
            bg=BG_HEADER,
        ).pack(side=tk.LEFT)

        self.user_bar = tk.Frame(self.header, bg=BG_HEADER)
        self.user_bar.pack(side=tk.RIGHT)

        self.lbl_user = tk.Label(
            self.user_bar,
            text="",
            font=("Segoe UI", 9, "bold"),
            fg="#BFDBFE",
            bg=BG_HEADER,
        )
        self.btn_notifications = make_button(self.user_bar, "Thông báo", self._open_notifications, variant="dark", padx=9, pady=3)
        self.btn_chpw = make_button(self.user_bar, "Đổi mật khẩu", self._change_password, variant="dark", padx=9, pady=3)
        self.btn_logout = make_button(self.user_bar, "Đăng xuất", self._logout, variant="danger", padx=10, pady=3)

        # Vùng nội dung chính
        self.main_area = tk.Frame(self.root, bg=BG_APP)
        self.main_area.pack(fill=tk.BOTH, expand=True)

        # Thanh trạng thái dưới cùng
        self.status_bar = tk.Frame(self.root, bg=BG_SUBHEADER, padx=14, pady=5)
        self.status_bar.pack(fill=tk.X, side=tk.BOTTOM)

        self.lbl_conn_badge = tk.Label(
            self.status_bar,
            text="● Chưa kết nối Server",
            font=("Segoe UI", 9, "bold"),
            fg="#FCA5A5",
            bg=BG_SUBHEADER,
        )
        self.lbl_conn_badge.pack(side=tk.LEFT)

        self.lbl_status_info = tk.Label(
            self.status_bar,
            text="Ping: - ms  |  Giờ Server: -",
            font=("Segoe UI", 9),
            fg="#CBD5E1",
            bg=BG_SUBHEADER,
        )
        self.lbl_status_info.pack(side=tk.RIGHT)

    def _clear_main(self) -> None:
        self._student_portal = None
        for w in self.main_area.winfo_children():
            w.destroy()

    def _show_auth_screen(self) -> None:
        self._clear_main()
        for w in (self.lbl_user, self.btn_notifications, self.btn_chpw, self.btn_logout):
            w.pack_forget()

        cfg = load_client_config()
        self.var_host = tk.StringVar(value=str(cfg.get("host", "127.0.0.1")))
        self.var_port = tk.StringVar(value=str(cfg.get("port", PORT)))
        self.var_user = tk.StringVar()
        self.var_pass = tk.StringVar()
        self._show_server_cfg = False

        card = tk.Frame(
            self.main_area,
            bg=BG_SURFACE,
            padx=34,
            pady=28,
            highlightbackground=BORDER_COLOR,
            highlightthickness=1,
        )
        card.place(relx=0.5, rely=0.5, anchor=tk.CENTER)

        tk.Label(card, text="ĐĂNG NHẬP HỆ THỐNG", font=("Segoe UI", 14, "bold"), fg=BG_HEADER, bg=BG_SURFACE).pack(
            anchor=tk.W, pady=(0, 4)
        )
        tk.Label(card, text="Hệ thống thi trắc nghiệm trực tuyến DAU", font=("Segoe UI", 9), fg=TEXT_SECONDARY, bg=BG_SURFACE).pack(
            anchor=tk.W, pady=(0, 16)
        )

        tk.Label(card, text="Tên đăng nhập / Số báo danh (SV)", font=("Segoe UI", 9, "bold"), bg=BG_SURFACE).pack(anchor=tk.W, pady=(0, 4))
        ent_u = ttk.Entry(card, textvariable=self.var_user, width=34)
        ent_u.pack(fill=tk.X, pady=(0, 10))
        ent_u.focus_set()

        tk.Label(card, text="Mật khẩu", font=("Segoe UI", 9, "bold"), bg=BG_SURFACE).pack(anchor=tk.W, pady=(0, 4))
        ent_p = ttk.Entry(card, textvariable=self.var_pass, show="*", width=34)
        ent_p.pack(fill=tk.X, pady=(0, 14))
        ent_p.bind("<Return>", lambda *_: self._login_clicked())

        self.btn_login = make_button(card, "Đăng nhập", self._login_clicked, variant="primary", padx=16, pady=7)
        self.btn_login.pack(fill=tk.X)

        self.lbl_auth_msg = tk.Label(card, text="", font=("Segoe UI", 9), fg="#DC2626", bg=BG_SURFACE)
        self.lbl_auth_msg.pack(anchor=tk.W, pady=(8, 0))

        # Thanh cấu hình Server thu gọn
        ttk.Separator(card, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=12)

        srv_row = tk.Frame(card, bg=BG_SURFACE)
        srv_row.pack(fill=tk.X)
        self.lbl_srv_summary = tk.Label(
            srv_row,
            text=f"Server: {self.var_host.get()}:{self.var_port.get()}",
            font=("Segoe UI", 9),
            fg=TEXT_SECONDARY,
            bg=BG_SURFACE,
        )
        self.lbl_srv_summary.pack(side=tk.LEFT)
        self.btn_toggle_srv = make_button(srv_row, "Cấu hình", self._toggle_server_fields, padx=8, pady=2)
        self.btn_toggle_srv.pack(side=tk.RIGHT)

        self.srv_fields = tk.Frame(card, bg=BG_SURFACE, pady=8)
        tk.Label(self.srv_fields, text="IP:", bg=BG_SURFACE).grid(row=0, column=0, sticky=tk.W, padx=(0, 4))
        ttk.Entry(self.srv_fields, textvariable=self.var_host, width=18).grid(row=0, column=1, padx=(0, 10))
        tk.Label(self.srv_fields, text="Cổng:", bg=BG_SURFACE).grid(row=0, column=2, sticky=tk.W, padx=(0, 4))
        ttk.Entry(self.srv_fields, textvariable=self.var_port, width=7).grid(row=0, column=3)

        tk.Label(
            card,
            text="TK mẫu: admin · daotao01 · khoa01 · truongkhoa01 · khaothi01 · gv01 · gt01 · sv001 (mật khẩu: xem README mục 3)",
            font=("Segoe UI", 8),
            fg="#64748B",
            bg=BG_SURFACE,
        ).pack(anchor=tk.W, pady=(10, 0))

    def _toggle_server_fields(self) -> None:
        self._show_server_cfg = not self._show_server_cfg
        if self._show_server_cfg:
            self.srv_fields.pack(fill=tk.X)
            self.btn_toggle_srv.configure(text="Thu gọn")
        else:
            self.srv_fields.pack_forget()
            self.btn_toggle_srv.configure(text="Cấu hình")
            self.lbl_srv_summary.configure(text=f"Server: {self.var_host.get().strip()}:{self.var_port.get().strip()}")

    def _login_clicked(self) -> None:
        uname = self.var_user.get().strip()
        pw = self.var_pass.get()
        if not uname or not pw:
            self.lbl_auth_msg.configure(text="Vui lòng nhập tên đăng nhập và mật khẩu.", fg="#DC2626")
            return

        host = self.var_host.get().strip()
        try:
            port = int(self.var_port.get().strip())
        except ValueError:
            self.lbl_auth_msg.configure(text="Cổng TCP phải là số nguyên.", fg="#DC2626")
            return

        self.btn_login.configure(state=tk.DISABLED, text="Đang kết nối & đăng nhập...")
        self.lbl_auth_msg.configure(text=f"Đang kết nối tới {host}:{port}...", fg="#B45309")

        def _work() -> dict[str, Any]:
            if not self.client.is_connected or self.client.host != host or self.client.port != port:
                self.client.connect(host, port, timeout=CONNECT_TIMEOUT_SEC)
                save_client_config(host, port)
            return self.client.login(uname, pw)

        def _ok(res: dict[str, Any]) -> None:
            self._open_role_workspace()
            if res.get("must_change_password"):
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
            self.btn_login.configure(state=tk.NORMAL, text="Đăng nhập")
            err_msg = format_err(exc)
            self.lbl_auth_msg.configure(text=err_msg, fg="#DC2626")
            messagebox.showerror("Đăng nhập thất bại", err_msg)

        run_async(self.root, _work, _ok, _err)

    def _open_role_workspace(self) -> None:
        """Mở đúng màn hình/tab theo quyền của từng vai trò, loại bỏ tab dư thừa."""
        self._clear_main()
        user = self.client.user or {}
        role = user.get("role", "")

        self.lbl_user.configure(text=f"{user.get('full_name')} · {role}")
        self.btn_notifications.pack(side=tk.LEFT, padx=(0, 8))
        self.lbl_user.pack(side=tk.LEFT, padx=(0, 10))
        self.btn_chpw.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_logout.pack(side=tk.LEFT)
        self._update_status_bar()
        self._refresh_notification_badge()

        if role == ROLE_TRUONG_KHOA:
            HeadApprovalFrame(self.main_area, self.client).pack(fill=tk.BOTH, expand=True)
            return
        if role == ROLE_GIAM_THI:
            ProctorDashboardFrame(self.main_area, self.client).pack(fill=tk.BOTH, expand=True)
            return

        nb = ttk.Notebook(self.main_area)
        nb.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        if role == ROLE_ADMIN:
            nb.add(AdminUsersFrame(nb, self.client), text="Quản lý Tài khoản")
            nb.add(ClientServerMonitorFrame(nb, self.client), text="Giám sát Client - Server")
            nb.add(AuditLogFrame(nb, self.client), text="Nhật ký hệ thống")
        elif role == ROLE_DAO_TAO:
            nb.add(TrainingRequestApprovalFrame(nb, self.client), text="Duyệt đăng ký kỳ thi")
            nb.add(TrainingAccountsFrame(nb, self.client, ROLE_GIANG_VIEN), text="Quản lý Giảng viên")
            nb.add(TrainingAccountsFrame(nb, self.client, ROLE_SINH_VIEN), text="Quản lý Sinh viên")
        elif role == ROLE_KHOA:
            nb.add(FacultyWorkflowFrame(nb, self.client), text="Tạo và trình duyệt bộ đề")
            nb.add(QuestionBankFrame(nb, self.client, role=role), text="Ngân hàng câu hỏi & AI")
        elif role == ROLE_KHAO_THI:
            nb.add(ExamOfficeFrame(nb, self.client), text="Phân bổ lịch, phòng, giám thị & đề")
            nb.add(StaffResultFrame(nb, self.client), text="Điểm thi & Phúc khảo")
            nb.add(ReportAuditFrame(nb, self.client, show_export=False), text="Lưu trữ & Nhật ký")
        elif role == ROLE_GIANG_VIEN:
            nb.add(QuestionBankFrame(nb, self.client, role=role), text="Ngân hàng câu hỏi")
            nb.add(LecturerRequestsFrame(nb, self.client), text="Đăng ký kỳ thi")
        elif role == ROLE_SINH_VIEN:
            portal = StudentExamPortal(nb, self.client)
            self._student_portal = portal
            nb.add(portal, text="Chọn thi & Phòng thi")
            nb.add(StudentResultFrame(nb, self.client), text="Kết quả & Phúc khảo")
        else:
            tk.Label(nb, text=f"Vai trò chưa hỗ trợ: {role}", bg=BG_APP).pack(pady=40)

    def _open_notifications(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Thông báo")
        dlg.geometry("640x420")
        dlg.grab_set()

        tree = build_treeview(
            dlg,
            [
                ("id", "ID", 45),
                ("title", "Tiêu đề", 180),
                ("message", "Nội dung", 250),
                ("time", "Thời gian", 120),
                ("read", "Trạng thái", 80),
            ],
            padx=8,
            pady=8,
        )

        def load() -> None:
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.NOTIFICATION_LIST, {}),
                lambda r: (render(r.get("items", [])), self._set_notification_badge(r.get("items", []))),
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

        actions = tk.Frame(dlg, pady=6)
        actions.pack(fill=tk.X, padx=8)
        ttk.Button(actions, text="Làm mới", command=load).pack(side=tk.LEFT, padx=4)
        ttk.Button(actions, text="Đánh dấu đã đọc", command=mark_read).pack(side=tk.LEFT, padx=4)
        ttk.Button(actions, text="Đóng", command=dlg.destroy).pack(side=tk.RIGHT, padx=4)
        load()

    def _refresh_notification_badge(self) -> None:
        if not self.client.is_connected or not self.client.user:
            return
        run_async(
            self.root,
            lambda: self.client.request(ACTIONS.NOTIFICATION_LIST, {}),
            lambda response: self._set_notification_badge(response.get("items", [])),
            lambda _error: None,
        )

    def _set_notification_badge(self, items: list[dict[str, Any]]) -> None:
        unread = sum(not bool(item.get("is_read")) for item in items)
        label = "Thông báo" if unread == 0 else f"Thông báo ({unread})"
        try:
            self.btn_notifications.configure(text=label)
        except (tk.TclError, RuntimeError):
            pass

    def _change_password(self) -> None:
        old_pw = simpledialog.askstring("Đổi mật khẩu", "Mật khẩu hiện tại:", show="*", parent=self.root)
        if not old_pw:
            return
        new_pw = simpledialog.askstring("Đổi mật khẩu", "Mật khẩu mới (>= 8 ký tự):", show="*", parent=self.root)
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
                self.lbl_conn_badge.configure(text=f"● Đã kết nối ({detail})", fg="#4ADE80")
            else:
                self.lbl_conn_badge.configure(text=f"● {detail}", fg="#FCA5A5")
            self._update_status_bar()
        try:
            self.root.after(0, _upd)
        except (tk.TclError, RuntimeError):
            pass

    def _on_ping_update(self, _rtt_ms: int | None, _server_time: str) -> None:
        try:
            self.root.after(0, self._update_status_bar)
        except (tk.TclError, RuntimeError):
            pass

    def _update_status_bar(self) -> None:
        ping = f"{self.client.last_ping_ms}" if self.client.last_ping_ms is not None else "-"
        stime = self.client.last_server_time or "-"
        self.lbl_status_info.configure(text=f"Ping: {ping} ms  |  Giờ Server: {stime}")

    def _on_reconnected(self, resumed: bool) -> None:
        def _upd() -> None:
            self._update_status_bar()
            if resumed and self._student_portal is not None:
                self._student_portal.handle_reconnected()
        try:
            self.root.after(0, _upd)
        except (tk.TclError, RuntimeError):
            pass

    def _on_session_expired(self, reason: str) -> None:
        def _upd() -> None:
            messagebox.showwarning("Phiên hết hạn", f"Phiên đăng nhập không còn hợp lệ: {reason}\nVui lòng đăng nhập lại.")
            self._show_auth_screen()
        try:
            self.root.after(0, _upd)
        except (tk.TclError, RuntimeError):
            pass

    def _on_push(self, action: str, data: dict[str, Any]) -> None:
        def _handle() -> None:
            if action == "SESSION_KICKED":
                messagebox.showwarning("Đăng nhập nơi khác", data.get("reason", "Tài khoản đã đăng nhập ở máy khác."))
                self._show_auth_screen()
            elif action == ACTIONS.SERVER_SHUTDOWN:
                self.lbl_conn_badge.configure(text="● Server đã tắt — đang chờ kết nối lại...", fg="#FCA5A5")
            elif action == ACTIONS.FORCE_SUBMIT and self._student_portal is not None:
                self._student_portal.handle_push(action, data)
        try:
            self.root.after(0, _handle)
        except (tk.TclError, RuntimeError):
            pass

    def _on_close(self) -> None:
        self.client.disconnect()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
