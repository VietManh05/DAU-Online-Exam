"""Giao diện Quản trị (Tài khoản & Client-Server), Đào tạo (Quản lý GV/SV + Excel) và Phòng Khảo thí."""

from __future__ import annotations

from datetime import datetime, timezone
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

from common.constants import (
    ALL_ROLES,
    ROLE_GIAM_THI,
    ROLE_GIANG_VIEN,
    ROLE_SINH_VIEN,
    ROLE_TRUONG_KHOA,
)
from common.protocol import ACTIONS
from client.socket_client import SocketClient
from client.ui.helpers import (
    BG_APP,
    BG_HEADER,
    BG_SURFACE,
    BORDER_COLOR,
    build_treeview,
    format_err,
    make_button,
    run_async,
)


class AdminUsersFrame(ttk.Frame):
    """Màn hình Quản trị tài khoản & phân quyền cho vai trò ADMIN."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._users: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)

        tk.Label(bar, text="Tìm kiếm:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_kw = tk.StringVar()
        ent_kw = ttk.Entry(bar, textvariable=self.var_kw, width=22)
        ent_kw.pack(side=tk.LEFT, padx=(4, 10))
        ent_kw.bind("<Return>", lambda *_: self.refresh())

        tk.Label(bar, text="Vai trò:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_role = tk.StringVar(value="")
        cb = ttk.Combobox(bar, textvariable=self.var_role, values=[""] + list(ALL_ROLES), width=14, state="readonly")
        cb.pack(side=tk.LEFT, padx=(4, 6))
        cb.bind("<<ComboboxSelected>>", lambda *_: self.refresh())

        make_button(bar, "↻", self.refresh, padx=8, pady=4).pack(side=tk.LEFT, padx=(0, 10))

        make_button(bar, "Nhập SV", self._import_students_file, variant="primary").pack(side=tk.RIGHT, padx=(4, 0))
        make_button(bar, "Xóa", self._delete_selected, variant="danger").pack(side=tk.RIGHT, padx=4)
        make_button(bar, "Sửa", self._open_edit_dialog).pack(side=tk.RIGHT, padx=4)
        make_button(bar, "+ Thêm", self._open_create_dialog, variant="success").pack(side=tk.RIGHT, padx=4)

        self.tree = build_treeview(
            self,
            [
                ("id", "ID", 45),
                ("username", "Tài khoản", 110),
                ("full_name", "Họ tên", 190),
                ("role", "Vai trò", 110),
                ("active", "Trạng thái", 85),
                ("code", "Mã SV/GV", 110),
                ("class_dept", "Lớp / Bộ môn", 130),
                ("email", "Email", 170),
            ],
            padx=10,
            pady=(0, 10),
        )
        self.tree.bind("<Double-1>", lambda *_: self._open_edit_dialog())

    def refresh(self) -> None:
        kw = self.var_kw.get().strip()
        role = self.var_role.get().strip()
        run_async(
            self,
            lambda: self.client.request(ACTIONS.USER_LIST, {"keyword": kw, "role": role, "page_size": 200}),
            self._render_users,
        )

    def _render_users(self, res: dict[str, Any]) -> None:
        self._users = res.get("items", [])
        for it in self.tree.get_children():
            self.tree.delete(it)
        for u in self._users:
            code = u.get("student_code") or u.get("lecturer_code") or ""
            cls = u.get("class_name") or u.get("department") or ""
            self.tree.insert(
                "",
                tk.END,
                iid=str(u["id"]),
                values=(
                    u["id"],
                    u["username"],
                    u["full_name"],
                    u["role"],
                    "Hoạt động" if u.get("is_active") else "Đã khóa",
                    code,
                    cls,
                    u.get("email", ""),
                ),
            )

    def _selected_user(self) -> dict[str, Any] | None:
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Vui lòng chọn một tài khoản trong bảng")
            return None
        uid = int(sel[0])
        return next((u for u in self._users if u["id"] == uid), None)

    def _open_create_dialog(self) -> None:
        self._open_user_dialog(None)

    def _open_edit_dialog(self) -> None:
        u = self._selected_user()
        if u:
            self._open_user_dialog(u)

    def _open_user_dialog(self, u: dict[str, Any] | None) -> None:
        is_edit = u is not None
        dlg = tk.Toplevel(self)
        dlg.title(f"Cập nhật: {u['username']}" if is_edit else "Thêm tài khoản mới")
        dlg.geometry("450x420")
        dlg.grab_set()

        v_username = tk.StringVar(value=u["username"] if is_edit else "")
        v_password = tk.StringVar(value="" if is_edit else "123456")
        v_name = tk.StringVar(value=u["full_name"] if is_edit else "")
        v_email = tk.StringVar(value=u.get("email", "") if is_edit else "")
        v_role = tk.StringVar(value=u["role"] if is_edit else ROLE_SINH_VIEN)
        v_code = tk.StringVar(value=(u.get("student_code") or u.get("lecturer_code") or "") if is_edit else "")
        v_cls = tk.StringVar(value=(u.get("class_name") or u.get("department") or "") if is_edit else "")
        v_faculty = tk.StringVar(value=(u.get("student_faculty") or u.get("lecturer_faculty") or "") if is_edit else "")
        v_faculty_scope = tk.StringVar(value=(u.get("faculty_scope") or "") if is_edit else "")
        v_active = tk.BooleanVar(value=bool(u.get("is_active", 1)) if is_edit else True)

        form = tk.Frame(dlg, padx=14, pady=10)
        form.pack(fill=tk.BOTH, expand=True)

        row = 0
        if not is_edit:
            tk.Label(form, text="Tên đăng nhập:").grid(row=row, column=0, sticky=tk.W, pady=5)
            ttk.Entry(form, textvariable=v_username, width=30).grid(row=row, column=1, sticky=tk.EW, padx=(8, 0), pady=5)
            row += 1

        tk.Label(form, text="Họ và tên:").grid(row=row, column=0, sticky=tk.W, pady=5)
        ttk.Entry(form, textvariable=v_name, width=30).grid(row=row, column=1, sticky=tk.EW, padx=(8, 0), pady=5)
        row += 1

        tk.Label(form, text="Email:").grid(row=row, column=0, sticky=tk.W, pady=5)
        ttk.Entry(form, textvariable=v_email, width=30).grid(row=row, column=1, sticky=tk.EW, padx=(8, 0), pady=5)
        row += 1

        tk.Label(form, text="Vai trò:").grid(row=row, column=0, sticky=tk.W, pady=5)
        cb_role = ttk.Combobox(form, textvariable=v_role, values=list(ALL_ROLES), state="readonly", width=27)
        cb_role.grid(row=row, column=1, sticky=tk.EW, padx=(8, 0), pady=5)
        row += 1

        pw_label = "Đặt lại mật khẩu:" if is_edit else "Mật khẩu:"
        tk.Label(form, text=pw_label).grid(row=row, column=0, sticky=tk.W, pady=5)
        ttk.Entry(form, textvariable=v_password, width=30).grid(row=row, column=1, sticky=tk.EW, padx=(8, 0), pady=5)
        row += 1

        extra_frame = tk.Frame(form)
        extra_frame.grid(row=row, column=0, columnspan=2, sticky=tk.EW, pady=4)
        extra_frame.grid_columnconfigure(1, weight=1)
        row += 1

        lbl_code = tk.Label(extra_frame, text="Mã SV/GV:")
        ent_code = ttk.Entry(extra_frame, textvariable=v_code, width=30)
        lbl_cls = tk.Label(extra_frame, text="Lớp / Bộ môn:")
        ent_cls = ttk.Entry(extra_frame, textvariable=v_cls, width=30)
        lbl_fac = tk.Label(extra_frame, text="Khoa:")
        ent_fac = ttk.Entry(extra_frame, textvariable=v_faculty, width=30)
        lbl_scope = tk.Label(extra_frame, text="Khoa phụ trách:")
        ent_scope = ttk.Entry(extra_frame, textvariable=v_faculty_scope, width=30)

        def _sync_role_fields(*_: Any) -> None:
            for w in extra_frame.winfo_children():
                w.grid_forget()
            role = v_role.get()
            if role in (ROLE_SINH_VIEN, ROLE_GIANG_VIEN):
                lbl_code.configure(text="Số báo danh / Mã SV:" if role == ROLE_SINH_VIEN else "Mã giảng viên:")
                lbl_cls.configure(text="Lớp:" if role == ROLE_SINH_VIEN else "Bộ môn:")
                lbl_code.grid(row=0, column=0, sticky=tk.W, pady=4)
                ent_code.grid(row=0, column=1, sticky=tk.EW, padx=(8, 0), pady=4)
                lbl_cls.grid(row=1, column=0, sticky=tk.W, pady=4)
                ent_cls.grid(row=1, column=1, sticky=tk.EW, padx=(8, 0), pady=4)
                lbl_fac.grid(row=2, column=0, sticky=tk.W, pady=4)
                ent_fac.grid(row=2, column=1, sticky=tk.EW, padx=(8, 0), pady=4)
            elif role == ROLE_TRUONG_KHOA:
                lbl_scope.grid(row=0, column=0, sticky=tk.W, pady=4)
                ent_scope.grid(row=0, column=1, sticky=tk.EW, padx=(8, 0), pady=4)

        cb_role.bind("<<ComboboxSelected>>", _sync_role_fields)
        _sync_role_fields()

        if is_edit:
            ttk.Checkbutton(form, text="Tài khoản đang hoạt động (bỏ chọn để khóa)", variable=v_active).grid(
                row=row, column=1, sticky=tk.W, padx=(8, 0), pady=6
            )
            row += 1

        form.grid_columnconfigure(1, weight=1)

        def _save() -> None:
            new_role = v_role.get()
            if not is_edit:
                payload = {
                    "username": v_username.get().strip(),
                    "password": v_password.get(),
                    "full_name": v_name.get().strip(),
                    "email": v_email.get().strip(),
                    "role": new_role,
                    "student_code": v_code.get().strip(),
                    "lecturer_code": v_code.get().strip(),
                    "class_name": v_cls.get().strip(),
                    "department": v_cls.get().strip(),
                    "faculty": v_faculty.get().strip(),
                    "faculty_scope": v_faculty_scope.get().strip(),
                }
                run_async(
                    dlg,
                    lambda: self.client.request(ACTIONS.USER_CREATE, payload),
                    lambda _: (dlg.destroy(), self.refresh()),
                    lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
                )
            else:
                assert u is not None
                payload = {
                    "user_id": u["id"],
                    "full_name": v_name.get().strip(),
                    "email": v_email.get().strip(),
                    "is_active": v_active.get(),
                    "new_password": v_password.get().strip(),
                    "student_code": v_code.get().strip(),
                    "lecturer_code": v_code.get().strip(),
                    "class_name": v_cls.get().strip(),
                    "department": v_cls.get().strip(),
                    "faculty": v_faculty.get().strip(),
                    "faculty_scope": v_faculty_scope.get().strip(),
                }

                def _work() -> dict[str, Any]:
                    if new_role != u["role"]:
                        self.client.request(
                            ACTIONS.ROLE_ASSIGN,
                            {"user_id": u["id"], "role": new_role, "is_head_of_dept": False},
                        )
                    return self.client.request(ACTIONS.USER_UPDATE, payload)

                run_async(
                    dlg,
                    _work,
                    lambda _: (dlg.destroy(), self.refresh()),
                    lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
                )

        ttk.Button(form, text="Lưu thay đổi" if is_edit else "Tạo tài khoản", command=_save).grid(
            row=row, column=1, sticky=tk.E, pady=(10, 0)
        )

    def _delete_selected(self) -> None:
        u = self._selected_user()
        if not u:
            return
        if not messagebox.askyesno("Xác nhận", f"Xóa tài khoản '{u['username']}'?"):
            return
        run_async(self, lambda: self.client.request(ACTIONS.USER_DELETE, {"user_id": u["id"]}), lambda _: self.refresh())

    def _import_students_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Chọn file danh sách sinh viên (.csv hoặc .xlsx)",
            filetypes=[("Spreadsheet/CSV", "*.xlsx *.csv")],
        )
        if not path:
            return
        run_async(
            self,
            lambda: self.client.upload_file(path, purpose="STUDENT_IMPORT"),
            lambda r: (
                messagebox.showinfo(
                    "Kết quả nhập sinh viên",
                    f"Đã nhập: {r.get('imported', 0)} sinh viên\nSố lỗi: {r.get('error_count', 0)}"
                    + ("\n" + "\n".join(r.get("errors", [])[:10]) if r.get("errors") else ""),
                ),
                self.refresh(),
            ),
        )


class ClientServerMonitorFrame(ttk.Frame):
    """Màn hình giám sát kết nối Client - Server thời gian thực cho vai trò ADMIN."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._build_ui()
        self.refresh()
        self.after(2500, self._auto_poll)

    def _build_ui(self) -> None:
        banner = tk.Frame(self, bg=BG_HEADER, padx=14, pady=10)
        banner.pack(fill=tk.X, padx=10, pady=(10, 6))

        self.lbl_server_info = tk.Label(
            banner,
            text="Server TCP: Đang tải thông tin...",
            font=("Segoe UI", 11, "bold"),
            fg="#4ADE80",
            bg=BG_HEADER,
            anchor="w",
        )
        self.lbl_server_info.pack(side=tk.LEFT, fill=tk.X, expand=True)
        make_button(banner, "Làm mới", self.refresh, variant="primary").pack(side=tk.RIGHT)

        self.lbl_traffic = tk.Label(
            self,
            text="Client đang kết nối: 0  |  Tổng gói nhận: 0  |  Tổng gói gửi: 0",
            font=("Segoe UI", 10, "bold"),
            fg=BG_HEADER,
            bg=BG_APP,
            anchor="w",
            padx=12,
        )
        self.lbl_traffic.pack(fill=tk.X, pady=(0, 4))

        self.tree = build_treeview(
            self,
            [
                ("addr", "IP:Port Client", 160),
                ("username", "Tài khoản", 140),
                ("role", "Vai trò", 120),
                ("connected_at", "Giờ kết nối", 110),
                ("last_seen", "Hoạt động cuối", 110),
                ("status", "Trạng thái", 140),
                ("bytes", "Nhận / Gửi (bytes)", 160),
            ],
            padx=10,
            pady=(0, 10),
        )

    def refresh(self) -> None:
        if not self.client.is_connected:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.CLIENT_SERVER_STATUS, {}),
            self._render_status,
            lambda _e: None,
        )

    def _render_status(self, res: dict[str, Any]) -> None:
        self.lbl_server_info.configure(
            text=f"TCP Server: {res.get('server_ip', '-')}:{res.get('port', '-')}  |  Giờ Server: {res.get('server_time', '-')}"
        )
        self.lbl_traffic.configure(
            text=(
                f"Client đang kết nối: {res.get('client_count', 0)}  |  "
                f"Tổng gói nhận: {res.get('packets_in', 0):,}  |  "
                f"Tổng gói gửi: {res.get('packets_out', 0):,}"
            )
        )
        for it in self.tree.get_children():
            self.tree.delete(it)
        for c in res.get("clients", []):
            self.tree.insert("", tk.END, values=(
                c["addr"],
                c["username"],
                c["role"],
                c["connected_at"],
                c["last_seen"],
                c["status"],
                f"{c['bytes_in']:,} / {c['bytes_out']:,}",
            ))

    def _auto_poll(self) -> None:
        try:
            if self.winfo_ismapped():
                self.refresh()
            self.after(2500, self._auto_poll)
        except tk.TclError:
            pass


class TrainingSubjectsFrame(ttk.Frame):
    """Phòng Đào tạo quản lý danh mục học phần."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._subjects: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)
        make_button(bar, "Thêm học phần", self._add_subject, variant="success").pack(side=tk.LEFT, padx=4)
        make_button(bar, "Sửa học phần", self._edit_subject).pack(side=tk.LEFT, padx=4)
        make_button(bar, "Xóa học phần", self._delete_subject, variant="danger").pack(side=tk.LEFT, padx=4)
        make_button(bar, "Làm mới", self.refresh).pack(side=tk.RIGHT)
        self.tree = build_treeview(
            self,
            [
                ("id", "ID", 50),
                ("code", "Mã học phần", 120),
                ("name", "Tên học phần", 300),
                ("credits", "Tín chỉ", 80),
                ("questions", "Số câu hỏi", 100),
            ],
            padx=10,
            pady=(0, 10),
        )

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_LIST, {}), self._render)

    def _render(self, res: dict[str, Any]) -> None:
        self._subjects = res.get("items", [])
        for item in self.tree.get_children():
            self.tree.delete(item)
        for subject in self._subjects:
            self.tree.insert(
                "", tk.END, iid=str(subject["id"]),
                values=(
                    subject["id"], subject["code"], subject["name"],
                    subject["credits"], subject.get("question_count", 0),
                ),
            )

    def _selected(self) -> dict[str, Any] | None:
        selection = self.tree.selection()
        if not selection:
            return None
        subject_id = int(selection[0])
        return next((item for item in self._subjects if item["id"] == subject_id), None)

    def _add_subject(self) -> None:
        code = simpledialog.askstring("Thêm học phần", "Mã học phần:", parent=self)
        if not code:
            return
        name = simpledialog.askstring("Thêm học phần", "Tên học phần:", parent=self)
        if not name:
            return
        credits = simpledialog.askinteger("Thêm học phần", "Số tín chỉ:", initialvalue=3, minvalue=1, parent=self)
        if credits is None:
            return
        payload = {"code": code.strip(), "name": name.strip(), "credits": credits}
        run_async(
            self,
            lambda: self.client.request(ACTIONS.SUBJECT_CREATE, payload),
            lambda _: self.refresh(),
            lambda exc: messagebox.showerror("Lỗi", format_err(exc), parent=self),
        )

    def _edit_subject(self) -> None:
        subject = self._selected()
        if not subject:
            messagebox.showwarning("Chú ý", "Chọn học phần cần sửa.", parent=self)
            return
        code = simpledialog.askstring("Sửa học phần", "Mã học phần:", initialvalue=subject["code"], parent=self)
        if code is None:
            return
        name = simpledialog.askstring("Sửa học phần", "Tên học phần:", initialvalue=subject["name"], parent=self)
        if name is None:
            return
        credits = simpledialog.askinteger(
            "Sửa học phần", "Số tín chỉ:", initialvalue=subject["credits"], minvalue=1, parent=self
        )
        if credits is None:
            return
        payload = {"subject_id": subject["id"], "code": code.strip(), "name": name.strip(), "credits": credits}
        run_async(
            self,
            lambda: self.client.request(ACTIONS.SUBJECT_UPDATE, payload),
            lambda _: self.refresh(),
            lambda exc: messagebox.showerror("Lỗi", format_err(exc), parent=self),
        )

    def _delete_subject(self) -> None:
        subject = self._selected()
        if not subject:
            messagebox.showwarning("Chú ý", "Chọn học phần cần xóa.", parent=self)
            return
        if not messagebox.askyesno("Xác nhận", f"Xóa học phần {subject['code']} - {subject['name']}?", parent=self):
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.SUBJECT_DELETE, {"subject_id": subject["id"]}),
            lambda _: self.refresh(),
            lambda exc: messagebox.showerror("Lỗi", format_err(exc), parent=self),
        )


class TrainingAccountsFrame(ttk.Frame):
    """Phòng Đào tạo: Quản lý tài khoản Giảng viên hoặc Sinh viên kèm file Excel mẫu cho từng module."""

    def __init__(self, parent: tk.Misc, client: SocketClient, target_role: str) -> None:
        super().__init__(parent)
        self.client = client
        self.target_role = target_role
        self._is_lecturer = target_role == ROLE_GIANG_VIEN
        self._users: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        entity = "giảng viên" if self._is_lecturer else "sinh viên"
        sample_file = "giang_vien_mau.xlsx" if self._is_lecturer else "sinh_vien_mau.xlsx"

        bar = tk.Frame(self, bg=BG_APP, padx=10, pady=8)
        bar.pack(fill=tk.X)

        tk.Label(bar, text="Tìm kiếm:", bg=BG_APP).pack(side=tk.LEFT)
        self.var_kw = tk.StringVar()
        ent_kw = ttk.Entry(bar, textvariable=self.var_kw, width=22)
        ent_kw.pack(side=tk.LEFT, padx=(4, 6))
        ent_kw.bind("<Return>", lambda *_: self.refresh())
        make_button(bar, "↻", self.refresh, padx=8, pady=4).pack(side=tk.LEFT, padx=(0, 10))

        make_button(bar, f"Nhập Excel {entity}", self._import_excel, variant="primary").pack(side=tk.RIGHT, padx=(4, 0))
        make_button(bar, "Tải Excel mẫu", lambda: self._download_sample(sample_file)).pack(side=tk.RIGHT, padx=4)
        make_button(bar, "Xóa", self._delete_selected, variant="danger").pack(side=tk.RIGHT, padx=4)
        make_button(bar, "Sửa", self._edit_selected).pack(side=tk.RIGHT, padx=4)
        make_button(bar, f"+ Thêm {entity}", self._add_user, variant="success").pack(side=tk.RIGHT, padx=4)

        code_hdr = "Mã GV" if self._is_lecturer else "Số báo danh / Mã SV"
        dept_hdr = "Bộ môn" if self._is_lecturer else "Lớp"
        self.tree = build_treeview(
            self,
            [
                ("id", "ID", 45),
                ("username", "Tài khoản", 110),
                ("code", code_hdr, 125),
                ("full_name", "Họ và tên", 200),
                ("dept_cls", dept_hdr, 130),
                ("faculty", "Khoa", 160),
                ("email", "Email", 170),
                ("active", "Trạng thái", 85),
            ],
            padx=10,
            pady=(0, 10),
        )
        self.tree.bind("<Double-1>", lambda *_: self._edit_selected())

    def refresh(self) -> None:
        kw = self.var_kw.get().strip()
        run_async(
            self,
            lambda: self.client.request(ACTIONS.USER_LIST, {"keyword": kw, "role": self.target_role, "page_size": 200}),
            self._render_users,
        )

    def _render_users(self, res: dict[str, Any]) -> None:
        self._users = res.get("items", [])
        for it in self.tree.get_children():
            self.tree.delete(it)
        for u in self._users:
            code = u.get("lecturer_code") if self._is_lecturer else u.get("student_code")
            dept_cls = u.get("department") if self._is_lecturer else u.get("class_name")
            fac = u.get("lecturer_faculty") if self._is_lecturer else u.get("student_faculty")
            self.tree.insert(
                "",
                tk.END,
                iid=str(u["id"]),
                values=(
                    u["id"],
                    u["username"],
                    code or "",
                    u["full_name"],
                    dept_cls or "",
                    fac or "",
                    u.get("email", ""),
                    "Hoạt động" if u.get("is_active") else "Đã khóa",
                ),
            )

    def _selected(self) -> dict[str, Any] | None:
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Vui lòng chọn một tài khoản trong bảng")
            return None
        uid = int(sel[0])
        return next((u for u in self._users if u["id"] == uid), None)

    def _add_user(self) -> None:
        self._open_dialog(None)

    def _edit_selected(self) -> None:
        u = self._selected()
        if u:
            self._open_dialog(u)

    def _open_dialog(self, u: dict[str, Any] | None) -> None:
        is_edit = u is not None
        entity = "Giảng viên" if self._is_lecturer else "Sinh viên"
        dlg = tk.Toplevel(self)
        dlg.title(f"Sửa {entity}: {u['username']}" if is_edit else f"Thêm {entity} mới")
        dlg.geometry("440x360")
        dlg.grab_set()

        v_username = tk.StringVar(value=u["username"] if is_edit else "")
        v_password = tk.StringVar(value="" if is_edit else "123456")
        v_name = tk.StringVar(value=u["full_name"] if is_edit else "")
        v_code = tk.StringVar(
            value=((u.get("lecturer_code") if self._is_lecturer else u.get("student_code")) or "") if is_edit else ""
        )
        v_cls = tk.StringVar(
            value=((u.get("department") if self._is_lecturer else u.get("class_name")) or "") if is_edit else ""
        )
        v_faculty = tk.StringVar(
            value=((u.get("lecturer_faculty") if self._is_lecturer else u.get("student_faculty")) or "Công nghệ thông tin") if is_edit else "Công nghệ thông tin"
        )
        v_email = tk.StringVar(value=u.get("email", "") if is_edit else "")
        v_active = tk.BooleanVar(value=bool(u.get("is_active", 1)) if is_edit else True)

        form = tk.Frame(dlg, padx=14, pady=10)
        form.pack(fill=tk.BOTH, expand=True)

        rows_spec = []
        if not is_edit:
            rows_spec.append(("Tên đăng nhập:", v_username))
        rows_spec.extend([
            ("Mã GV:" if self._is_lecturer else "Số báo danh / Mã SV:", v_code),
            ("Họ và tên:", v_name),
            ("Bộ môn:" if self._is_lecturer else "Lớp:", v_cls),
            ("Khoa:", v_faculty),
            ("Email:", v_email),
            ("Đặt lại mật khẩu:" if is_edit else "Mật khẩu:", v_password),
        ])
        for idx, (lbl, var) in enumerate(rows_spec):
            tk.Label(form, text=lbl).grid(row=idx, column=0, sticky=tk.W, pady=5)
            ttk.Entry(form, textvariable=var, width=30).grid(row=idx, column=1, sticky=tk.EW, padx=(8, 0), pady=5)

        row_idx = len(rows_spec)
        if is_edit:
            ttk.Checkbutton(form, text="Đang hoạt động", variable=v_active).grid(
                row=row_idx, column=1, sticky=tk.W, padx=(8, 0), pady=4
            )
            row_idx += 1
        form.grid_columnconfigure(1, weight=1)

        def _save() -> None:
            if not is_edit:
                payload = {
                    "username": v_username.get().strip(),
                    "password": v_password.get(),
                    "full_name": v_name.get().strip(),
                    "email": v_email.get().strip(),
                    "role": self.target_role,
                    "student_code": v_code.get().strip(),
                    "lecturer_code": v_code.get().strip(),
                    "class_name": v_cls.get().strip(),
                    "department": v_cls.get().strip(),
                    "faculty": v_faculty.get().strip(),
                }
                fn = lambda: self.client.request(ACTIONS.USER_CREATE, payload)
            else:
                assert u is not None
                payload = {
                    "user_id": u["id"],
                    "full_name": v_name.get().strip(),
                    "email": v_email.get().strip(),
                    "is_active": v_active.get(),
                    "new_password": v_password.get().strip(),
                    "student_code": v_code.get().strip(),
                    "lecturer_code": v_code.get().strip(),
                    "class_name": v_cls.get().strip(),
                    "department": v_cls.get().strip(),
                    "faculty": v_faculty.get().strip(),
                }
                fn = lambda: self.client.request(ACTIONS.USER_UPDATE, payload)
            run_async(
                dlg,
                fn,
                lambda _: (dlg.destroy(), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(form, text="Lưu", command=_save).grid(row=row_idx, column=1, sticky=tk.E, pady=(10, 0))

    def _delete_selected(self) -> None:
        u = self._selected()
        if not u:
            return
        if not messagebox.askyesno("Xác nhận", f"Xóa tài khoản '{u['username']}'?"):
            return
        run_async(self, lambda: self.client.request(ACTIONS.USER_DELETE, {"user_id": u["id"]}), lambda _: self.refresh())

    def _import_excel(self) -> None:
        purpose = "LECTURER_IMPORT" if self._is_lecturer else "STUDENT_IMPORT"
        title = "Chọn file danh sách giảng viên (.xlsx/.csv)" if self._is_lecturer else "Chọn file danh sách sinh viên (.xlsx/.csv)"
        path = filedialog.askopenfilename(title=title, filetypes=[("Excel/CSV", "*.xlsx *.csv")])
        if not path:
            return
        run_async(
            self,
            lambda: self.client.upload_file(path, purpose=purpose),
            lambda r: (
                messagebox.showinfo(
                    "Kết quả nhập file",
                    f"Đã nhập thành công: {r.get('imported', 0)} tài khoản\nSố lỗi: {r.get('error_count', 0)}"
                    + ("\n" + "\n".join(r.get("errors", [])[:10]) if r.get("errors") else ""),
                ),
                self.refresh(),
            ),
        )

    def _download_sample(self, file_name: str) -> None:
        save_to = filedialog.asksaveasfilename(defaultextension=".xlsx", initialfile=file_name)
        if not save_to:
            return
        run_async(
            self,
            lambda: self.client.download_report(ACTIONS.DOWNLOAD_SAMPLE_FILE, {"file_name": file_name}, save_to),
            lambda p: messagebox.showinfo("Đã tải file mẫu", f"Đã lưu file Excel mẫu tại:\n{p}"),
        )


class ExamOfficeFrame(ttk.Frame):
    """Phòng Khảo thí: Phân bổ ngày thi, kỳ thi, lịch thi, phòng thi, giám thị, đề thi cho môn & thí sinh."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._plans: list[dict[str, Any]] = []
        self._sessions: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # Khối 1: Kỳ thi & Lịch thi đã phân bổ đề
        f1 = ttk.LabelFrame(pane, text="Bước 1: Lập lịch từ yêu cầu thi đã tiếp nhận")
        pane.add(f1, weight=1)
        b1 = tk.Frame(f1, bg=BG_APP, padx=6, pady=6)
        b1.pack(fill=tk.X)
        make_button(b1, "+ Lập lịch từ yêu cầu", self._create_plan_dialog, variant="primary").pack(side=tk.LEFT, padx=(0, 4))
        make_button(b1, "+ Tạo Phòng & Ca thi", self._assign_room_dialog, variant="success").pack(side=tk.LEFT, padx=4)
        make_button(b1, "Nhận bàn giao (nếu có)", self._accept_pending_handover).pack(side=tk.LEFT, padx=(10, 4))
        make_button(b1, "Làm mới", self.refresh).pack(side=tk.RIGHT)

        self.tree_plans = build_treeview(
            f1,
            [
                ("id", "ID", 45),
                ("name", "Kỳ thi / Lịch thi", 220),
                ("subj", "Môn học", 160),
                ("exam", "Đề thi được gắn", 230),
                ("time", "Ngày giờ thi", 150),
                ("dur", "Phút", 55),
                ("sess", "Số phòng/ca", 85),
            ],
            height=5,
            padx=6,
            pady=(0, 6),
        )

        # Khối 2: Phòng thi, Giám thị & Danh sách sinh viên
        f2 = ttk.LabelFrame(pane, text="Bước 2: Phòng thi, Giám thị & Thí sinh (mỗi SV vào thi sẽ tự động xáo ngẫu nhiên đề)")
        pane.add(f2, weight=1)
        b2 = tk.Frame(f2, bg=BG_APP, padx=6, pady=6)
        b2.pack(fill=tk.X)
        make_button(b2, "Phân công Giám thị", self._assign_proctor_dialog, variant="primary").pack(side=tk.LEFT, padx=(0, 4))
        make_button(b2, "Thêm cả Lớp / Tất cả SV", self._add_class_dialog, variant="success").pack(side=tk.LEFT, padx=4)
        make_button(b2, "Thêm SV theo SBD/TK", self._import_candidates_dialog).pack(side=tk.LEFT, padx=4)
        make_button(b2, "Khóa cấu hình", self._lock_session, variant="warning").pack(side=tk.LEFT, padx=(10, 4))

        self.tree_sess = build_treeview(
            f2,
            [
                ("id", "ID", 45),
                ("name", "Tên ca thi", 220),
                ("room", "Phòng thi", 110),
                ("proctor", "Giám thị", 145),
                ("cand", "Thí sinh", 75),
                ("status", "Trạng thái", 95),
                ("locked", "Khóa", 55),
                ("pub", "Công bố", 75),
            ],
            height=6,
            padx=6,
            pady=(0, 6),
        )

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.PLAN_LIST, {}), self._render_plans)
        run_async(self, lambda: self.client.request(ACTIONS.SESSION_LIST, {}), self._render_sessions)

    def _render_plans(self, res: dict[str, Any]) -> None:
        self._plans = res.get("items", [])
        for it in self.tree_plans.get_children():
            self.tree_plans.delete(it)
        for p in self._plans:
            self.tree_plans.insert("", tk.END, iid=str(p["id"]), values=(
                p["id"],
                p["name"],
                f"{p.get('subject_code', '')} - {p.get('subject_name', '')}",
                p.get("exam_title") or "(Chưa gắn đề)",
                p["scheduled_at"],
                p["duration_minutes"],
                p.get("session_count", 0),
            ))

    def _render_sessions(self, res: dict[str, Any]) -> None:
        self._sessions = res.get("items", [])
        for it in self.tree_sess.get_children():
            self.tree_sess.delete(it)
        for s in self._sessions:
            self.tree_sess.insert("", tk.END, iid=str(s["id"]), values=(
                s["id"],
                s["session_name"],
                s["room_name"],
                s.get("proctor_name") or "(Chưa phân công)",
                s["candidate_count"],
                s["status"],
                "✔" if s["config_locked"] else "",
                "✔" if s["results_published"] else "Chưa",
            ))

    def _create_plan_dialog(self) -> None:
        run_async(
            self,
            lambda: self.client.request(ACTIONS.SCHEDULABLE_PAPERS_LIST, {}).get("items", []),
            self._open_plan_dialog,
            lambda exc: messagebox.showerror("Lỗi", format_err(exc), parent=self),
        )

    def _open_plan_dialog(self, requests: list[dict[str, Any]]) -> None:
        if not requests:
            messagebox.showinfo("Lập lịch thi", "Chưa có bộ đề đã được duyệt, bàn giao và tiếp nhận để xếp lịch.", parent=self)
            return

        dlg = tk.Toplevel(self)
        dlg.title("Lập lịch từ yêu cầu đã tiếp nhận")
        dlg.geometry("650x270")
        dlg.grab_set()

        request_opts = [
            f"{item['request_id']} - [{item['subject_code']}] {item['request_title']} ({item['paper_count']} mã đề)"
            for item in requests
        ]
        v_request = tk.StringVar(value=request_opts[0])
        selected_request = requests[0]
        v_name = tk.StringVar(value=f"Kỳ thi {selected_request['request_title']}")
        v_date = tk.StringVar(value=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        v_time = tk.StringVar(value="08:00")
        v_duration = tk.StringVar(value=f"{selected_request['duration_minutes']} phút (theo yêu cầu)")

        tk.Label(dlg, text="Yêu cầu đã bàn giao:").grid(row=0, column=0, sticky=tk.W, padx=12, pady=8)
        cb_request = ttk.Combobox(dlg, textvariable=v_request, values=request_opts, state="readonly", width=62)
        cb_request.grid(row=0, column=1, padx=8, pady=8, sticky=tk.EW)

        def _on_request_change(*_: Any) -> None:
            request_id = int(v_request.get().split(" - ", 1)[0])
            item = next((row for row in requests if row["request_id"] == request_id), None)
            if item:
                v_name.set(f"Kỳ thi {item['request_title']}")
                v_duration.set(f"{item['duration_minutes']} phút (theo yêu cầu)")

        cb_request.bind("<<ComboboxSelected>>", _on_request_change)

        tk.Label(dlg, text="Tên kỳ thi / Lịch thi:").grid(row=1, column=0, sticky=tk.W, padx=12, pady=8)
        ttk.Entry(dlg, textvariable=v_name, width=48).grid(row=1, column=1, padx=8, pady=8, sticky=tk.EW)
        tk.Label(dlg, text="Ngày thi (YYYY-MM-DD):").grid(row=2, column=0, sticky=tk.W, padx=12, pady=8)
        ttk.Entry(dlg, textvariable=v_date, width=22).grid(row=2, column=1, padx=8, pady=8, sticky=tk.W)
        tk.Label(dlg, text="Giờ thi (HH:MM):").grid(row=3, column=0, sticky=tk.W, padx=12, pady=8)
        ttk.Entry(dlg, textvariable=v_time, width=12).grid(row=3, column=1, padx=8, pady=8, sticky=tk.W)
        tk.Label(dlg, text="Thời lượng:").grid(row=4, column=0, sticky=tk.W, padx=12, pady=8)
        tk.Label(dlg, textvariable=v_duration).grid(row=4, column=1, sticky=tk.W, padx=8, pady=8)

        def _save() -> None:
            request_id = int(v_request.get().split(" - ", 1)[0])
            item = next((row for row in requests if row["request_id"] == request_id), None)
            if item is None:
                return
            sched = f"{v_date.get().strip()}T{v_time.get().strip()}:00Z"
            run_async(
                dlg,
                lambda: self.client.request(
                    ACTIONS.PLAN_CREATE,
                    {
                        "name": v_name.get().strip(),
                        "subject_id": item["subject_id"],
                        "request_id": request_id,
                        "exam_id": item["exam_id"],
                        "scheduled_at": sched,
                        "duration_minutes": item["duration_minutes"],
                        "expected_candidates": item["expected_student_count"],
                    },
                ),
                lambda _: (dlg.destroy(), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Tạo lịch thi", command=_save).grid(row=5, column=1, sticky=tk.E, padx=10, pady=12)

    def _assign_room_dialog(self) -> None:
        if not self._plans:
            messagebox.showinfo("Xếp phòng", "Hãy tạo lịch thi trước khi tạo phòng / ca thi.", parent=self)
            return

        dlg = tk.Toplevel(self)
        dlg.title("Tạo phòng thi & Phân công giám thị")
        dlg.geometry("580x270")
        dlg.grab_set()

        sel_plan = self.tree_plans.selection()
        options = [f"{p['id']} - {p['name']} ({p['subject_name']}, {p['scheduled_at']})" for p in self._plans]
        default_opt = options[0]
        if sel_plan:
            default_opt = next((o for o in options if o.startswith(f"{sel_plan[0]} - ")), options[0])

        selected = tk.StringVar(value=default_opt)
        room_name = tk.StringVar(value="PM-302")
        session_name = tk.StringVar(value="Ca thi chính thức")
        capacity = tk.StringVar(value="40")

        tk.Label(dlg, text="Lịch thi:").grid(row=0, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Combobox(dlg, textvariable=selected, values=options, state="readonly", width=56).grid(row=0, column=1, padx=8, pady=7)
        tk.Label(dlg, text="Phòng thi:").grid(row=1, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Entry(dlg, textvariable=room_name, width=30).grid(row=1, column=1, sticky=tk.W, padx=8, pady=7)
        tk.Label(dlg, text="Tên ca thi:").grid(row=2, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Entry(dlg, textvariable=session_name, width=40).grid(row=2, column=1, sticky=tk.W, padx=8, pady=7)
        tk.Label(dlg, text="Sức chứa:").grid(row=3, column=0, sticky=tk.W, padx=12, pady=7)
        ttk.Entry(dlg, textvariable=capacity, width=12).grid(row=3, column=1, sticky=tk.W, padx=8, pady=7)

        def assign() -> None:
            try:
                plan_id = int(selected.get().split(" - ", 1)[0])
                room_capacity = int(capacity.get())
            except ValueError:
                messagebox.showerror("Lỗi", "Chọn lịch thi và nhập sức chứa hợp lệ.", parent=dlg)
                return
            payload: dict[str, Any] = {
                "plan_id": plan_id,
                "room_name": room_name.get().strip(),
                "session_name": session_name.get().strip(),
                "capacity": room_capacity,
            }
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.ROOM_ASSIGN, payload),
                lambda _: (dlg.destroy(), messagebox.showinfo("Thành công", "Đã tạo phòng và ca thi."), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Tạo phòng / Ca thi", command=assign).grid(row=5, column=1, sticky=tk.E, padx=10, pady=10)

    def _assign_proctor_dialog(self) -> None:
        selected = self.tree_sess.selection()
        if not selected:
            messagebox.showwarning("Chú ý", "Chọn 1 ca thi ở bảng dưới trước.")
            return
        session_id = int(selected[0])

        def show_proctors(proctors: list[dict[str, Any]]) -> None:
            if not proctors:
                messagebox.showwarning("Chú ý", "Chưa có tài khoản giám thị.")
                return
            options = [f"{item['id']} - {item['username']} ({item['full_name']})" for item in proctors]
            dlg = tk.Toplevel(self)
            dlg.title("Phân công giám thị xem thi")
            dlg.geometry("420x140")
            dlg.grab_set()
            selected_proctor = tk.StringVar(value=options[0])
            ttk.Combobox(dlg, textvariable=selected_proctor, values=options, state="readonly", width=48).pack(padx=14, pady=16)

            def assign() -> None:
                proctor_id = int(selected_proctor.get().split(" - ", 1)[0])
                run_async(
                    dlg,
                    lambda: self.client.request(ACTIONS.PROCTOR_ASSIGN, {"exam_session_id": session_id, "proctor_id": proctor_id}),
                    lambda _: (dlg.destroy(), messagebox.showinfo("Đã phân công", "Đã gán giám thị cho ca thi."), self.refresh()),
                    lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
                )

            ttk.Button(dlg, text="Gán giám thị", command=assign).pack(pady=4)

        run_async(
            self,
            lambda: self.client.request(ACTIONS.USER_LIST, {"role": ROLE_GIAM_THI}).get("items", []),
            show_proctors,
            lambda e: messagebox.showerror("Lỗi", format_err(e), parent=self),
        )

    def _add_class_dialog(self) -> None:
        selected = self.tree_sess.selection()
        if not selected:
            messagebox.showwarning("Chú ý", "Chọn 1 ca thi ở bảng dưới trước.")
            return
        session_id = int(selected[0])
        cls_name = simpledialog.askstring(
            "Thêm thí sinh theo lớp",
            "Nhập tên lớp (VD: 21CT1, 21CT2) hoặc nhập ALL để thêm tất cả sinh viên:",
            initialvalue="21CT1",
            parent=self,
        )
        if not cls_name:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.ADD_CLASS_CANDIDATES, {"exam_session_id": session_id, "class_name": cls_name.strip()}),
            lambda r: (messagebox.showinfo("Thành công", f"Đã thêm {r['added']} sinh viên vào ca thi."), self.refresh()),
        )

    def _import_candidates_dialog(self) -> None:
        selected = self.tree_sess.selection()
        if not selected:
            messagebox.showwarning("Chú ý", "Chọn 1 ca thi ở bảng dưới trước.")
            return
        session_id = int(selected[0])
        raw = simpledialog.askstring("Thêm thí sinh", "Nhập Số báo danh hoặc tài khoản SV (cách nhau bằng dấu phẩy):", parent=self)
        if raw is None:
            return
        usernames = [item.strip() for item in raw.split(",") if item.strip()]
        if not usernames:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.CANDIDATE_IMPORT, {"exam_session_id": session_id, "usernames": usernames}),
            lambda result: (messagebox.showinfo("Đã thêm", f"Đã thêm {result['added']} sinh viên."), self.refresh()),
            lambda e: messagebox.showerror("Lỗi", format_err(e), parent=self),
        )

    def _lock_session(self) -> None:
        sel = self.tree_sess.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Chọn ca thi trước.")
            return
        sid = int(sel[0])
        run_async(
            self,
            lambda: self.client.request(ACTIONS.LOCK_SESSION_CONFIG, {"exam_session_id": sid}),
            lambda _: (messagebox.showinfo("Thành công", "Đã khóa cấu hình ca thi"), self.refresh()),
        )

    def _accept_pending_handover(self) -> None:
        run_async(
            self,
            lambda: self.client.request(ACTIONS.HANDOVER_LIST, {}),
            self._show_pending_handovers,
        )

    def _show_pending_handovers(self, response: dict[str, Any]) -> None:
        items = response.get("items", [])
        if not items:
            messagebox.showinfo("Nhận đề bàn giao", "Không có bàn giao đang chờ xác nhận.", parent=self)
            return
        dlg = tk.Toplevel(self)
        dlg.title("Xác nhận nhận đề bàn giao")
        dlg.geometry("560x150")
        dlg.grab_set()
        options = [f"{item['request_id']} - {item['title']} ({item['paper_count']} đề)" for item in items]
        selected = tk.StringVar(value=options[0])
        ttk.Combobox(dlg, textvariable=selected, values=options, state="readonly", width=62).pack(padx=14, pady=16)

        def accept() -> None:
            request_id = int(selected.get().split(" - ", 1)[0])
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.HANDOVER_ACCEPT, {"request_id": request_id}),
                lambda _: (dlg.destroy(), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Xác nhận nhận", command=accept).pack(pady=4)


# Giữ alias tương thích
TrainingOrganizationFrame = TrainingSubjectsFrame
