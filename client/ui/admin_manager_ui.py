"""Giao diện quản trị: Admin (tài khoản/phân quyền), Đào tạo (học phần/kế hoạch/phòng) và Khảo thí (bàn giao/mã đề/công bố)."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

from common.constants import ALL_ROLES, ROLE_GIAM_THI, ROLE_SINH_VIEN
from common.protocol import ACTIONS
from client.socket_client import SocketClient
from client.ui.helpers import format_err, run_async


class AdminUsersFrame(ttk.Frame):
    """Màn hình Quản trị tài khoản & phân quyền cho vai trò ADMIN."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._users: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        bar = tk.Frame(self, pady=6, padx=8)
        bar.pack(fill=tk.X)

        tk.Label(bar, text="Tìm kiếm:").pack(side=tk.LEFT)
        self.var_kw = tk.StringVar()
        ttk.Entry(bar, textvariable=self.var_kw, width=22).pack(side=tk.LEFT, padx=(4, 10))

        tk.Label(bar, text="Vai trò:").pack(side=tk.LEFT)
        self.var_role = tk.StringVar(value="")
        cb = ttk.Combobox(bar, textvariable=self.var_role, values=[""] + list(ALL_ROLES), width=14, state="readonly")
        cb.pack(side=tk.LEFT, padx=(4, 10))

        ttk.Button(bar, text="Lọc / Tải lại", command=self.refresh).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="+ Thêm tài khoản", command=self._open_create_dialog).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Sửa / Khóa TK", command=self._open_edit_dialog).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Gán vai trò", command=self._open_role_dialog).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Xóa TK", command=self._delete_selected).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Nhập SV từ CSV/XLSX", command=self._import_students_file).pack(side=tk.RIGHT, padx=4)

        cols = ("id", "username", "full_name", "role", "active", "code", "class_dept", "email")
        self.tree = ttk.Treeview(self, columns=cols, show="headings")
        hdrs = {
            "id": ("ID", 45),
            "username": ("Tài khoản", 110),
            "full_name": ("Họ tên", 190),
            "role": ("Vai trò", 105),
            "active": ("Hoạt động", 80),
            "code": ("Mã SV/GV", 110),
            "class_dept": ("Lớp / Bộ môn", 130),
            "email": ("Email", 170),
        }
        for c, (t, w) in hdrs.items():
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor=tk.W)

        sc = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sc.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0), pady=(0, 8))
        sc.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 8), pady=(0, 8))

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
                    "Mở" if u.get("is_active") else "Khóa",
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
        dlg = tk.Toplevel(self)
        dlg.title("Thêm tài khoản mới")
        dlg.geometry("420x360")
        dlg.grab_set()

        fields = {}
        for idx, (lbl, key, default) in enumerate([
            ("Tên đăng nhập:", "username", ""),
            ("Mật khẩu:", "password", "123456"),
            ("Họ và tên:", "full_name", ""),
            ("Email:", "email", ""),
            ("Mã SV/GV:", "code", ""),
            ("Lớp / Bộ môn:", "class_dept", ""),
        ]):
            tk.Label(dlg, text=lbl).grid(row=idx, column=0, sticky=tk.W, padx=12, pady=6)
            v = tk.StringVar(value=default)
            ttk.Entry(dlg, textvariable=v, width=30).grid(row=idx, column=1, padx=8, pady=6)
            fields[key] = v

        tk.Label(dlg, text="Vai trò:").grid(row=6, column=0, sticky=tk.W, padx=12, pady=6)
        v_role = tk.StringVar(value=ROLE_SINH_VIEN)
        ttk.Combobox(dlg, textvariable=v_role, values=list(ALL_ROLES), state="readonly", width=27).grid(row=6, column=1, padx=8, pady=6)

        v_head = tk.BooleanVar(value=False)

        def _submit() -> None:
            payload = {
                "username": fields["username"].get().strip(),
                "password": fields["password"].get(),
                "full_name": fields["full_name"].get().strip(),
                "email": fields["email"].get().strip(),
                "role": v_role.get(),
                "student_code": fields["code"].get().strip(),
                "lecturer_code": fields["code"].get().strip(),
                "class_name": fields["class_dept"].get().strip(),
                "department": fields["class_dept"].get().strip(),
            }
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.USER_CREATE, payload),
                lambda _: (dlg.destroy(), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Tạo tài khoản", command=_submit).grid(row=8, column=1, sticky=tk.E, padx=10, pady=14)

    def _open_edit_dialog(self) -> None:
        u = self._selected_user()
        if not u:
            return
        dlg = tk.Toplevel(self)
        dlg.title(f"Cập nhật: {u['username']}")
        dlg.geometry("420x340")
        dlg.grab_set()

        v_name = tk.StringVar(value=u["full_name"])
        v_email = tk.StringVar(value=u.get("email", ""))
        v_code = tk.StringVar(value=u.get("student_code") or u.get("lecturer_code") or "")
        v_cls = tk.StringVar(value=u.get("class_name") or u.get("department") or "")
        v_pw = tk.StringVar(value="")
        v_active = tk.BooleanVar(value=bool(u.get("is_active", 1)))

        for idx, (lbl, var) in enumerate([
            ("Họ và tên:", v_name),
            ("Email:", v_email),
            ("Mã SV/GV:", v_code),
            ("Lớp / Bộ môn:", v_cls),
            ("Đặt lại mật khẩu:", v_pw),
        ]):
            tk.Label(dlg, text=lbl).grid(row=idx, column=0, sticky=tk.W, padx=12, pady=6)
            ttk.Entry(dlg, textvariable=var, width=30).grid(row=idx, column=1, padx=8, pady=6)

        ttk.Checkbutton(dlg, text="Tài khoản đang hoạt động (bỏ chọn để khóa)", variable=v_active).grid(
            row=5, column=1, sticky=tk.W, padx=8, pady=6
        )

        def _save() -> None:
            payload = {
                "user_id": u["id"],
                "full_name": v_name.get().strip(),
                "email": v_email.get().strip(),
                "is_active": v_active.get(),
                "new_password": v_pw.get().strip(),
                "student_code": v_code.get().strip(),
                "lecturer_code": v_code.get().strip(),
                "class_name": v_cls.get().strip(),
                "department": v_cls.get().strip(),
            }
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.USER_UPDATE, payload),
                lambda _: (dlg.destroy(), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Lưu thay đổi", command=_save).grid(row=6, column=1, sticky=tk.E, padx=10, pady=12)

    def _open_role_dialog(self) -> None:
        u = self._selected_user()
        if not u:
            return
        dlg = tk.Toplevel(self)
        dlg.title(f"Phân quyền: {u['username']}")
        dlg.geometry("360x180")
        dlg.grab_set()

        v_role = tk.StringVar(value=u["role"])
        tk.Label(dlg, text="Vai trò mới:").pack(anchor=tk.W, padx=14, pady=(12, 4))
        ttk.Combobox(dlg, textvariable=v_role, values=list(ALL_ROLES), state="readonly", width=26).pack(padx=14, anchor=tk.W)

        def _ok() -> None:
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.ROLE_ASSIGN, {
                    "user_id": u["id"], "role": v_role.get(), "is_head_of_dept": False
                }),
                lambda _: (dlg.destroy(), self.refresh()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Áp dụng", command=_ok).pack(anchor=tk.E, padx=14, pady=8)

    def _delete_selected(self) -> None:
        u = self._selected_user()
        if not u:
            return
        if not messagebox.askyesno("Xác nhận", f"Xóa tài khoản '{u['username']}'?"):
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.USER_DELETE, {"user_id": u["id"]}),
            lambda _: self.refresh(),
        )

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


class TrainingOrganizationFrame(ttk.Frame):
    """Màn hình cho Phòng Đào tạo: Học phần, Kế hoạch thi, Phòng/Ca thi, Thí sinh & Giám thị."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._subjects: list[dict[str, Any]] = []
        self._plans: list[dict[str, Any]] = []
        self._sessions: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh_all()

    def _build_ui(self) -> None:
        nb = ttk.Notebook(self)
        nb.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        # Tab 1: Học phần
        tab_subj = ttk.Frame(nb)
        nb.add(tab_subj, text="Quản lý Học phần")

        s_bar = tk.Frame(tab_subj, pady=6)
        s_bar.pack(fill=tk.X, padx=6)
        ttk.Button(s_bar, text="Tải lại", command=self._load_subjects).pack(side=tk.LEFT, padx=2)
        ttk.Button(s_bar, text="+ Thêm học phần", command=self._add_subject).pack(side=tk.LEFT, padx=4)
        ttk.Button(s_bar, text="Xóa học phần", command=self._delete_subject).pack(side=tk.LEFT, padx=4)

        self.tree_subj = ttk.Treeview(tab_subj, columns=("id", "code", "name", "credits", "qcnt"), show="headings")
        for c, t, w in [("id", "ID", 50), ("code", "Mã HP", 100), ("name", "Tên học phần", 260), ("credits", "Tín chỉ", 70), ("qcnt", "Số câu hỏi", 90)]:
            self.tree_subj.heading(c, text=t)
            self.tree_subj.column(c, width=w)
        self.tree_subj.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        # Tab 2: Kế hoạch & Ca thi
        tab_plan = ttk.Frame(nb)
        nb.add(tab_plan, text="Kế hoạch, Phòng & Ca thi")

        p_bar = tk.Frame(tab_plan, pady=6)
        p_bar.pack(fill=tk.X, padx=6)
        ttk.Button(p_bar, text="Tải lại", command=self.refresh_all).pack(side=tk.LEFT, padx=2)
        ttk.Button(p_bar, text="Duyệt yêu cầu kỳ thi", command=self._approve_exam_request).pack(side=tk.LEFT, padx=4)
        ttk.Button(p_bar, text="Trả lại yêu cầu", command=self._return_exam_request).pack(side=tk.LEFT, padx=4)
        ttk.Button(p_bar, text="Từ chối yêu cầu kỳ thi", command=self._reject_exam_request).pack(side=tk.LEFT, padx=4)
        ttk.Button(p_bar, text="+ Lập kế hoạch thi", command=self._create_plan_dialog).pack(side=tk.LEFT, padx=4)
        ttk.Button(p_bar, text="+ Xếp phòng & Tạo ca", command=self._assign_room_dialog).pack(side=tk.LEFT, padx=4)
        ttk.Button(p_bar, text="Thêm thí sinh vào ca", command=self._import_candidates_dialog).pack(side=tk.LEFT, padx=4)
        ttk.Button(p_bar, text="Phân công Giám thị", command=self._assign_proctor_dialog).pack(side=tk.LEFT, padx=4)

        pane = ttk.PanedWindow(tab_plan, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        f1 = ttk.LabelFrame(pane, text="Danh sách Kế hoạch thi")
        pane.add(f1, weight=1)
        self.tree_plans = ttk.Treeview(f1, columns=("id", "name", "subj", "exam", "time", "dur"), show="headings", height=5)
        for c, t, w in [("id", "ID", 45), ("name", "Tên kế hoạch", 220), ("subj", "Học phần", 140), ("exam", "Đề gắn", 200), ("time", "Giờ dự kiến", 150), ("dur", "Phút", 60)]:
            self.tree_plans.heading(c, text=t)
            self.tree_plans.column(c, width=w)
        self.tree_plans.pack(fill=tk.BOTH, expand=True)

        f2 = ttk.LabelFrame(pane, text="Danh sách Phòng / Ca thi")
        pane.add(f2, weight=1)
        self.tree_sess = ttk.Treeview(f2, columns=("id", "name", "room", "subj", "proctor", "cand", "status", "locked"), show="headings", height=6)
        for c, t, w in [("id", "ID", 45), ("name", "Tên ca thi", 210), ("room", "Phòng", 110), ("subj", "Học phần", 130), ("proctor", "Giám thị", 140), ("cand", "Thí sinh", 70), ("status", "Trạng thái", 90), ("locked", "Khóa", 60)]:
            self.tree_sess.heading(c, text=t)
            self.tree_sess.column(c, width=w)
        self.tree_sess.pack(fill=tk.BOTH, expand=True)

    def refresh_all(self) -> None:
        self._load_subjects()
        self._load_plans_and_sessions()

    def _pick_pending_request(self, status: str, title: str, callback) -> None:
        run_async(
            self,
            lambda: self.client.request(ACTIONS.LIST_PENDING_EXAMS, {"status": status}),
            lambda r: self._render_pending_request_choice(r.get("items", []), title, callback),
        )

    def _render_pending_request_choice(self, items: list[dict[str, Any]], title: str, callback) -> None:
        if not items:
            messagebox.showinfo(title, "Không có yêu cầu ở trạng thái phù hợp")
            return
        opts = [f"{row['id']} - {row['title']}" for row in items]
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
                lambda: callback(request_id),
                lambda _: (dlg.destroy(), messagebox.showinfo(title, "Thao tác thành công"), self.refresh_all()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Thực hiện", command=_submit).grid(row=1, column=1, sticky=tk.E, padx=10, pady=12)

    def _return_exam_request(self) -> None:
        def _return(request_id: int) -> dict[str, Any]:
            reason = simpledialog.askstring("Trả lại yêu cầu", "Lý do trả để giảng viên chỉnh sửa:", parent=self)
            if not reason:
                raise ValueError("Phải nhập lý do trả lại")
            return self.client.request(ACTIONS.RETURN_EXAM_REQUEST, {"request_id": request_id, "reason": reason})

        self._pick_pending_request(
            "CHO_PDT_DUYET",
            "Trả lại yêu cầu kỳ thi",
            _return,
        )

    def _approve_exam_request(self) -> None:
        self._pick_pending_request(
            "CHO_PDT_DUYET",
            "Duyệt yêu cầu kỳ thi",
            lambda request_id: self.client.request(ACTIONS.APPROVE_EXAM, {"request_id": request_id}),
        )

    def _reject_exam_request(self) -> None:
        def _reject(request_id: int) -> dict[str, Any]:
            reason = simpledialog.askstring("Từ chối yêu cầu", "Lý do từ chối:", parent=self)
            if not reason:
                raise ValueError("Phải nhập lý do từ chối")
            return self.client.request(ACTIONS.REJECT_EXAM, {"request_id": request_id, "reason": reason})

        self._pick_pending_request(
            "CHO_PDT_DUYET",
            "Từ chối yêu cầu kỳ thi",
            _reject,
        )

    def _load_subjects(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_LIST, {}), self._render_subjects)

    def _render_subjects(self, res: dict[str, Any]) -> None:
        self._subjects = res.get("items", [])
        for it in self.tree_subj.get_children():
            self.tree_subj.delete(it)
        for s in self._subjects:
            self.tree_subj.insert("", tk.END, iid=str(s["id"]), values=(s["id"], s["code"], s["name"], s["credits"], s["question_count"]))

    def _load_plans_and_sessions(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.PLAN_LIST, {}), self._render_plans)
        run_async(self, lambda: self.client.request(ACTIONS.SESSION_LIST, {}), self._render_sessions)

    def _render_plans(self, res: dict[str, Any]) -> None:
        self._plans = res.get("items", [])
        for it in self.tree_plans.get_children():
            self.tree_plans.delete(it)
        for p in self._plans:
            self.tree_plans.insert("", tk.END, iid=str(p["id"]), values=(p["id"], p["name"], p["subject_name"], p.get("exam_title") or "(Chưa gắn)", p["scheduled_at"], p["duration_minutes"]))

    def _render_sessions(self, res: dict[str, Any]) -> None:
        self._sessions = res.get("items", [])
        for it in self.tree_sess.get_children():
            self.tree_sess.delete(it)
        for s in self._sessions:
            self.tree_sess.insert("", tk.END, iid=str(s["id"]), values=(
                s["id"], s["session_name"], s["room_name"], s["subject_name"],
                s.get("proctor_name") or "(Chưa gán)", s["candidate_count"], s["status"],
                "✔" if s["config_locked"] else "",
            ))

    def _add_subject(self) -> None:
        code = simpledialog.askstring("Học phần mới", "Mã học phần (VD: MMT):", parent=self)
        if not code:
            return
        name = simpledialog.askstring("Học phần mới", "Tên học phần:", parent=self)
        if not name:
            return
        credits = simpledialog.askinteger("Học phần mới", "Số tín chỉ:", initialvalue=3, minvalue=1, maxvalue=10, parent=self) or 3
        run_async(
            self,
            lambda: self.client.request(ACTIONS.SUBJECT_CREATE, {"code": code, "name": name, "credits": credits}),
            lambda _: self._load_subjects(),
        )

    def _delete_subject(self) -> None:
        sel = self.tree_subj.selection()
        if not sel:
            return
        sid = int(sel[0])
        run_async(self, lambda: self.client.request(ACTIONS.SUBJECT_DELETE, {"subject_id": sid}), lambda _: self._load_subjects())

    def _create_plan_dialog(self) -> None:
        if not self._subjects:
            messagebox.showwarning("Chú ý", "Chưa có học phần nào")
            return
        dlg = tk.Toplevel(self)
        dlg.title("Tạo kế hoạch thi")
        dlg.geometry("460x260")
        dlg.grab_set()

        v_name = tk.StringVar(value="Kỳ thi kết thúc học phần")
        subj_opts = [f"{s['id']} - {s['code']} ({s['name']})" for s in self._subjects]
        v_subj = tk.StringVar(value=subj_opts[0])
        v_exam_id = tk.StringVar(value="")
        v_dur = tk.StringVar(value="45")

        tk.Label(dlg, text="Tên kế hoạch:").grid(row=0, column=0, sticky=tk.W, padx=10, pady=6)
        ttk.Entry(dlg, textvariable=v_name, width=34).grid(row=0, column=1, padx=8, pady=6)
        tk.Label(dlg, text="Học phần:").grid(row=1, column=0, sticky=tk.W, padx=10, pady=6)
        ttk.Combobox(dlg, textvariable=v_subj, values=subj_opts, state="readonly", width=31).grid(row=1, column=1, padx=8, pady=6)
        tk.Label(dlg, text="ID Đề thi (đã duyệt):").grid(row=2, column=0, sticky=tk.W, padx=10, pady=6)
        ttk.Entry(dlg, textvariable=v_exam_id, width=34).grid(row=2, column=1, padx=8, pady=6)
        tk.Label(dlg, text="Thời lượng (phút):").grid(row=3, column=0, sticky=tk.W, padx=10, pady=6)
        ttk.Entry(dlg, textvariable=v_dur, width=34).grid(row=3, column=1, padx=8, pady=6)

        def _ok() -> None:
            sid = int(v_subj.get().split(" - ")[0])
            eid = int(v_exam_id.get().strip()) if v_exam_id.get().strip().isdigit() else None
            dur = int(v_dur.get().strip() or 45)
            run_async(
                dlg,
                lambda: self.client.request(ACTIONS.PLAN_CREATE, {
                    "name": v_name.get().strip(), "subject_id": sid, "exam_id": eid, "duration_minutes": dur
                }),
                lambda _: (dlg.destroy(), self._load_plans_and_sessions()),
                lambda e: messagebox.showerror("Lỗi", format_err(e), parent=dlg),
            )

        ttk.Button(dlg, text="Tạo kế hoạch", command=_ok).grid(row=4, column=1, sticky=tk.E, padx=10, pady=12)

    def _assign_room_dialog(self) -> None:
        sel = self.tree_plans.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Chọn 1 kế hoạch thi ở bảng trên trước")
            return
        plan_id = int(sel[0])
        room = simpledialog.askstring("Xếp phòng & Ca thi", "Tên phòng thi (VD: PM-302):", initialvalue="PM-302", parent=self)
        if not room:
            return
        sname = simpledialog.askstring("Xếp phòng & Ca thi", "Tên ca thi:", initialvalue=f"Ca thi - {room}", parent=self)
        if not sname:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.ROOM_ASSIGN, {"plan_id": plan_id, "room_name": room, "session_name": sname, "capacity": 40}),
            lambda _: self._load_plans_and_sessions(),
        )

    def _import_candidates_dialog(self) -> None:
        sel = self.tree_sess.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Chọn 1 ca thi ở bảng dưới trước")
            return
        session_id = int(sel[0])
        raw = simpledialog.askstring(
            "Thêm thí sinh",
            "Nhập danh sách tài khoản SV cách nhau bởi dấu phẩy (VD: sv001,sv002,sv003):",
            initialvalue="sv011,sv012,sv013",
            parent=self,
        )
        if not raw:
            return
        usernames = [x.strip() for x in raw.split(",") if x.strip()]
        run_async(
            self,
            lambda: self.client.request(ACTIONS.CANDIDATE_IMPORT, {"exam_session_id": session_id, "usernames": usernames}),
            lambda r: (messagebox.showinfo("Thành công", f"Đã thêm {r['added']} thí sinh vào ca thi."), self._load_plans_and_sessions()),
        )

    def _assign_proctor_dialog(self) -> None:
        sel = self.tree_sess.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Chọn 1 ca thi ở bảng dưới trước")
            return
        session_id = int(sel[0])

        def _load_and_pick() -> list[dict[str, Any]]:
            return self.client.request(ACTIONS.USER_LIST, {"role": ROLE_GIAM_THI}).get("items", [])

        def _show_pick(proctors: list[dict[str, Any]]) -> None:
            if not proctors:
                messagebox.showwarning("Chú ý", "Không có tài khoản Giám thị nào")
                return
            opts = [f"{p['id']} - {p['username']} ({p['full_name']})" for p in proctors]
            dlg = tk.Toplevel(self)
            dlg.title("Phân công Giám thị")
            dlg.geometry("360x130")
            dlg.grab_set()
            v = tk.StringVar(value=opts[0])
            ttk.Combobox(dlg, textvariable=v, values=opts, state="readonly", width=36).pack(padx=12, pady=14)
            ttk.Button(
                dlg,
                text="Gán Giám thị",
                command=lambda: run_async(
                    dlg,
                    lambda: self.client.request(ACTIONS.PROCTOR_ASSIGN, {
                        "exam_session_id": session_id,
                        "proctor_id": int(v.get().split(" - ")[0]),
                    }),
                    lambda _: (dlg.destroy(), self._load_plans_and_sessions()),
                ),
            ).pack(pady=4)

        run_async(self, _load_and_pick, _show_pick)


class ExamOfficeFrame(ttk.Frame):
    """Màn hình cho Phòng Khảo thí: Bàn giao đề, Sinh mã đề, Gán mã đề, Khóa cấu hình & Công bố điểm."""

    def __init__(self, parent: tk.Misc, client: SocketClient) -> None:
        super().__init__(parent)
        self.client = client
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        # Khối 1: Đề thi & Bàn giao & Sinh mã đề
        f1 = ttk.LabelFrame(pane, text="Đề thi đã duyệt / đã khóa & Sinh mã đề")
        pane.add(f1, weight=1)
        b1 = tk.Frame(f1, pady=4)
        b1.pack(fill=tk.X, padx=6)
        ttk.Button(b1, text="Tải lại", command=self.refresh).pack(side=tk.LEFT, padx=2)
        ttk.Button(b1, text="Xác nhận bàn giao & Khóa đề", command=self._handover_exam).pack(side=tk.LEFT, padx=4)
        ttk.Button(b1, text="Sinh mã đề trộn (4 mã)", command=self._generate_codes).pack(side=tk.LEFT, padx=4)

        self.tree_exams = ttk.Treeview(f1, columns=("id", "title", "subj", "q", "dur", "status", "codes"), show="headings", height=6)
        for c, t, w in [("id", "ID", 45), ("title", "Tiêu đề đề", 260), ("subj", "Học phần", 140), ("q", "Số câu", 65), ("dur", "Phút", 60), ("status", "Trạng thái", 110), ("codes", "Số mã đề", 75)]:
            self.tree_exams.heading(c, text=t)
            self.tree_exams.column(c, width=w)
        self.tree_exams.pack(fill=tk.BOTH, expand=True, padx=6, pady=4)

        # Khối 2: Ca thi & Gán mã đề & Công bố
        f2 = ttk.LabelFrame(pane, text="Ca thi: Gán mã đề, Khóa cấu hình & Công bố kết quả")
        pane.add(f2, weight=1)
        b2 = tk.Frame(f2, pady=4)
        b2.pack(fill=tk.X, padx=6)
        ttk.Button(b2, text="Gán mã đề cho thí sinh", command=self._assign_codes).pack(side=tk.LEFT, padx=4)
        ttk.Button(b2, text="Khóa cấu hình trước giờ thi", command=self._lock_session).pack(side=tk.LEFT, padx=4)
        ttk.Button(b2, text="Duyệt kết quả ca thi", command=self._approve_results).pack(side=tk.LEFT, padx=4)
        ttk.Button(b2, text="Công bố điểm ca thi", command=lambda: self._publish(True)).pack(side=tk.LEFT, padx=4)
        ttk.Button(b2, text="Ẩn điểm", command=lambda: self._publish(False)).pack(side=tk.LEFT, padx=4)

        self.tree_sess = ttk.Treeview(f2, columns=("id", "name", "room", "cand", "status", "locked", "pub"), show="headings", height=6)
        for c, t, w in [("id", "ID", 45), ("name", "Tên ca thi", 240), ("room", "Phòng", 120), ("cand", "Thí sinh", 75), ("status", "Trạng thái", 95), ("locked", "Đã khóa", 70), ("pub", "Công bố điểm", 95)]:
            self.tree_sess.heading(c, text=t)
            self.tree_sess.column(c, width=w)
        self.tree_sess.pack(fill=tk.BOTH, expand=True, padx=6, pady=4)

    def refresh(self) -> None:
        run_async(self, lambda: self.client.request(ACTIONS.EXAM_LIST, {}), self._render_exams)
        run_async(self, lambda: self.client.request(ACTIONS.SESSION_LIST, {}), self._render_sessions)

    def _render_exams(self, res: dict[str, Any]) -> None:
        for it in self.tree_exams.get_children():
            self.tree_exams.delete(it)
        for e in res.get("items", []):
            self.tree_exams.insert("", tk.END, iid=str(e["id"]), values=(
                e["id"], e["title"], e["subject_name"], e["total_questions"], e["duration_minutes"], e["status"], e["code_count"]
            ))

    def _render_sessions(self, res: dict[str, Any]) -> None:
        for it in self.tree_sess.get_children():
            self.tree_sess.delete(it)
        for s in res.get("items", []):
            self.tree_sess.insert("", tk.END, iid=str(s["id"]), values=(
                s["id"], s["session_name"], s["room_name"], s["candidate_count"], s["status"],
                "✔" if s["config_locked"] else "", "✔" if s["results_published"] else "Chưa",
            ))

    def _handover_exam(self) -> None:
        sel = self.tree_exams.selection()
        if not sel:
            return
        eid = int(sel[0])
        run_async(
            self,
            lambda: self.client.request(ACTIONS.HANDOVER_CONFIRM, {"exam_id": eid}),
            lambda _: (messagebox.showinfo("Thành công", f"Đã bàn giao & khóa đề ID={eid}"), self.refresh()),
        )

    def _generate_codes(self) -> None:
        sel = self.tree_exams.selection()
        if not sel:
            return
        eid = int(sel[0])
        cnt = simpledialog.askinteger("Sinh mã đề", "Số mã đề cần sinh:", initialvalue=4, minvalue=1, maxvalue=20, parent=self)
        if not cnt:
            return
        run_async(
            self,
            lambda: self.client.request(ACTIONS.GENERATE_CODES, {"exam_id": eid, "count": cnt}),
            lambda r: (messagebox.showinfo("Thành công", f"Đã sinh {len(r['codes'])} mã đề"), self.refresh()),
        )

    def _assign_codes(self) -> None:
        sel = self.tree_sess.selection()
        if not sel:
            return
        sid = int(sel[0])
        run_async(
            self,
            lambda: self.client.request(ACTIONS.ASSIGN_EXAM_CODES, {"exam_session_id": sid, "mode": "sequential"}),
            lambda r: (messagebox.showinfo("Thành công", f"Đã gán mã đề cho {r['assigned_count']} thí sinh"), self.refresh()),
        )

    def _lock_session(self) -> None:
        sel = self.tree_sess.selection()
        if not sel:
            return
        sid = int(sel[0])
        run_async(
            self,
            lambda: self.client.request(ACTIONS.LOCK_SESSION_CONFIG, {"exam_session_id": sid}),
            lambda _: (messagebox.showinfo("Thành công", "Đã khóa cấu hình ca thi"), self.refresh()),
        )

    def _approve_results(self) -> None:
        sel = self.tree_sess.selection()
        if not sel:
            messagebox.showwarning("Chú ý", "Chọn ca thi để duyệt kết quả")
            return
        sid = int(sel[0])
        run_async(
            self,
            lambda: self.client.request(ACTIONS.APPROVE_RESULTS, {"exam_session_id": sid}),
            lambda _: (messagebox.showinfo("Thành công", "Đã duyệt kết quả ca thi"), self.refresh()),
            lambda e: messagebox.showerror("Lỗi", format_err(e)),
        )

    def _publish(self, pub: bool) -> None:
        sel = self.tree_sess.selection()
        if not sel:
            return
        sid = int(sel[0])
        run_async(
            self,
            lambda: self.client.request(ACTIONS.PUBLISH_RESULTS, {"exam_session_id": sid, "publish": pub}),
            lambda _: self.refresh(),
        )
