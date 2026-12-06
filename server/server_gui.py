"""Server Dashboard (Tkinter): hiển thị nổi bật IP/Socket, bảng Client và log gói tin thời gian thực."""

from __future__ import annotations

import queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from common.constants import DEFAULT_HOST, PORT
from common.utils import get_local_ips, get_primary_lan_ip
from server.db_manager import DatabaseManager
from server.scheduler import ServerScheduler
from server.socket_server import SocketServer


class ServerDashboardApp:
    """Giao diện điều khiển & giám sát TCP Server."""

    def __init__(self, db: DatabaseManager, host: str = DEFAULT_HOST, port: int = PORT, auto_start: bool = True) -> None:
        self.db = db
        self.host = host
        self.port = port

        self._log_queue: queue.Queue[str] = queue.Queue(maxsize=2000)
        self._all_logs: list[str] = []

        self.server = SocketServer(
            db=db,
            host=host,
            port=port,
            on_packet_log=self._enqueue_log,
            on_state_change=lambda: None,
        )
        self.scheduler = ServerScheduler(self.server)

        self.root = tk.Tk()
        self.root.title("DAU Online Exam — TCP Server Dashboard")
        self.root.geometry("1120x740")
        self.root.minsize(920, 620)
        self.root.configure(bg="#F3F6FA")

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        if auto_start:
            self.start_server()

        self.root.after(150, self._drain_logs)
        self.root.after(1000, self._refresh_dashboard)

    def _enqueue_log(self, line: str) -> None:
        try:
            self._log_queue.put_nowait(line)
        except queue.Full:
            pass

    def _build_ui(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        # ---- Banner thông tin IP & Socket (điểm nhấn theo yêu cầu giảng viên) ----
        banner = tk.Frame(self.root, bg="#0F2942", padx=16, pady=12)
        banner.pack(fill=tk.X, padx=10, pady=(10, 6))

        top_row = tk.Frame(banner, bg="#0F2942")
        top_row.pack(fill=tk.X)

        self.lbl_status = tk.Label(
            top_row,
            text="● ĐÃ DỪNG",
            font=("Segoe UI", 13, "bold"),
            fg="#FF6B6B",
            bg="#0F2942",
        )
        self.lbl_status.pack(side=tk.LEFT, padx=(0, 18))

        self.lbl_primary_ip = tk.Label(
            top_row,
            text=f"IP: {get_primary_lan_ip()}",
            font=("Segoe UI", 15, "bold"),
            fg="#4ADE80",
            bg="#0F2942",
        )
        self.lbl_primary_ip.pack(side=tk.LEFT, padx=(0, 18))

        self.lbl_port = tk.Label(
            top_row,
            text=f"|   Socket/Port: {self.port}   |   Giao thức: TCP",
            font=("Segoe UI", 13, "bold"),
            fg="#FFFFFF",
            bg="#0F2942",
        )
        self.lbl_port.pack(side=tk.LEFT)

        mid_row = tk.Frame(banner, bg="#0F2942")
        mid_row.pack(fill=tk.X, pady=(6, 4))

        ips_str = ", ".join(get_local_ips())
        self.lbl_all_ips = tk.Label(
            mid_row,
            text=f"Tất cả IP của máy: {ips_str}      |      Bind: {self.host}:{self.port}",
            font=("Segoe UI", 10),
            fg="#CBD5E1",
            bg="#0F2942",
        )
        self.lbl_all_ips.pack(side=tk.LEFT)

        bot_row = tk.Frame(banner, bg="#0F2942")
        bot_row.pack(fill=tk.X)

        self.lbl_counters = tk.Label(
            bot_row,
            text="Số Client đang kết nối: 0      |      Gói nhận: 0      |      Gói gửi: 0",
            font=("Segoe UI", 11, "bold"),
            fg="#38BDF8",
            bg="#0F2942",
        )
        self.lbl_counters.pack(side=tk.LEFT)

        # ---- Thanh điều khiển ----
        ctrl = tk.Frame(self.root, bg="#F3F6FA", padx=10, pady=4)
        ctrl.pack(fill=tk.X)

        tk.Label(ctrl, text="Cổng TCP:", bg="#F3F6FA", font=("Segoe UI", 10)).pack(side=tk.LEFT)
        self.var_port = tk.StringVar(value=str(self.port))
        self.ent_port = ttk.Entry(ctrl, textvariable=self.var_port, width=8)
        self.ent_port.pack(side=tk.LEFT, padx=(4, 10))

        self.btn_toggle = tk.Button(
            ctrl,
            text="Bắt đầu Server",
            command=self._toggle_server,
            bg="#16A34A",
            fg="white",
            font=("Segoe UI", 10, "bold"),
            padx=12,
            pady=4,
            relief=tk.FLAT,
        )
        self.btn_toggle.pack(side=tk.LEFT, padx=(0, 8))

        tk.Button(
            ctrl,
            text="Sao lưu DB ngay",
            command=self._backup_now,
            bg="#2563EB",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=4,
            relief=tk.FLAT,
        ).pack(side=tk.LEFT, padx=(0, 8))

        tk.Button(
            ctrl,
            text="Làm mới IP",
            command=self._refresh_ips,
            bg="#475569",
            fg="white",
            font=("Segoe UI", 9),
            padx=10,
            pady=4,
            relief=tk.FLAT,
        ).pack(side=tk.LEFT)

        # ---- Bảng Client đang kết nối ----
        pane = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)

        client_frame = ttk.LabelFrame(pane, text="Client đang kết nối")
        pane.add(client_frame, weight=2)

        cols = ("addr", "username", "role", "connected_at", "last_seen", "status", "bytes")
        self.tree_clients = ttk.Treeview(client_frame, columns=cols, show="headings", height=7)
        headers = {
            "addr": ("IP:Port Client", 160),
            "username": ("Tài khoản", 140),
            "role": ("Vai trò", 120),
            "connected_at": ("Giờ kết nối", 100),
            "last_seen": ("Hoạt động cuối", 110),
            "status": ("Trạng thái", 140),
            "bytes": ("Nhận / Gửi (bytes)", 160),
        }
        for c, (txt, w) in headers.items():
            self.tree_clients.heading(c, text=txt)
            self.tree_clients.column(c, width=w, anchor=tk.W)

        sc_clients = ttk.Scrollbar(client_frame, orient=tk.VERTICAL, command=self.tree_clients.yview)
        self.tree_clients.configure(yscrollcommand=sc_clients.set)
        self.tree_clients.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sc_clients.pack(side=tk.RIGHT, fill=tk.Y)

        # ---- Khung log gói tin thời gian thực ----
        log_frame = ttk.LabelFrame(pane, text="Log gói tin thời gian thực (Nhận -> Xử lý -> Trả kết quả)")
        pane.add(log_frame, weight=3)

        log_bar = tk.Frame(log_frame)
        log_bar.pack(fill=tk.X, padx=6, pady=4)

        tk.Label(log_bar, text="Lọc (IP / lệnh):", font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.var_filter = tk.StringVar()
        self.var_filter.trace_add("write", lambda *_: self._rerender_logs())
        ttk.Entry(log_bar, textvariable=self.var_filter, width=28).pack(side=tk.LEFT, padx=(6, 12))

        ttk.Button(log_bar, text="Xóa log", command=self._clear_logs).pack(side=tk.RIGHT, padx=4)
        ttk.Button(log_bar, text="Xuất log (.txt)", command=self._export_logs).pack(side=tk.RIGHT, padx=4)

        txt_wrap = tk.Frame(log_frame)
        txt_wrap.pack(fill=tk.BOTH, expand=True, padx=6, pady=(0, 6))

        self.txt_log = tk.Text(
            txt_wrap,
            wrap=tk.NONE,
            font=("Consolas", 9),
            bg="#0B1220",
            fg="#E2E8F0",
            state=tk.DISABLED,
        )
        sc_y = ttk.Scrollbar(txt_wrap, orient=tk.VERTICAL, command=self.txt_log.yview)
        sc_x = ttk.Scrollbar(txt_wrap, orient=tk.HORIZONTAL, command=self.txt_log.xview)
        self.txt_log.configure(yscrollcommand=sc_y.set, xscrollcommand=sc_x.set)
        self.txt_log.grid(row=0, column=0, sticky="nsew")
        sc_y.grid(row=0, column=1, sticky="ns")
        sc_x.grid(row=1, column=0, sticky="ew")
        txt_wrap.grid_rowconfigure(0, weight=1)
        txt_wrap.grid_columnconfigure(0, weight=1)

    def start_server(self) -> None:
        try:
            p = int(self.var_port.get().strip())
            if not (1 <= p <= 65535):
                raise ValueError
        except ValueError:
            messagebox.showerror("Lỗi cổng", "Cổng TCP phải là số nguyên từ 1 đến 65535")
            return

        try:
            self.port = p
            self.server.start(port=p)
            self.scheduler.start()
        except OSError as exc:
            messagebox.showerror("Không thể mở cổng", f"Lỗi bind cổng {p}: {exc}")
            return

        self.ent_port.configure(state=tk.DISABLED)
        self.btn_toggle.configure(text="Dừng Server", bg="#DC2626")
        self.lbl_status.configure(text="● ĐANG PHỤC VỤ", fg="#4ADE80")
        self.lbl_port.configure(text=f"|   Socket/Port: {self.server.port}   |   Giao thức: TCP")
        self._refresh_ips()

    def stop_server(self) -> None:
        self.scheduler.stop()
        self.server.stop()
        self.ent_port.configure(state=tk.NORMAL)
        self.btn_toggle.configure(text="Bắt đầu Server", bg="#16A34A")
        self.lbl_status.configure(text="● ĐÃ DỪNG", fg="#FF6B6B")

    def _toggle_server(self) -> None:
        if self.server.is_running:
            self.stop_server()
        else:
            self.start_server()

    def _refresh_ips(self) -> None:
        self.lbl_primary_ip.configure(text=f"IP: {get_primary_lan_ip()}")
        self.lbl_all_ips.configure(
            text=f"Tất cả IP của máy: {', '.join(get_local_ips())}      |      Bind: {self.host}:{self.server.port}"
        )

    def _backup_now(self) -> None:
        try:
            path = self.db.backup_to()
            self._enqueue_log(f"BACKUP | Đã sao lưu DB thành công: {path.name}")
            messagebox.showinfo("Sao lưu", f"Đã sao lưu CSDL vào:\n{path}")
        except Exception as exc:
            messagebox.showerror("Lỗi sao lưu", str(exc))

    def _drain_logs(self) -> None:
        flt = self.var_filter.get().strip().lower()
        batch: list[str] = []
        while True:
            try:
                line = self._log_queue.get_nowait()
                self._all_logs.append(line)
                if len(self._all_logs) > 3000:
                    self._all_logs = self._all_logs[-2000:]
                if not flt or flt in line.lower():
                    batch.append(line)
            except queue.Empty:
                break

        if batch:
            self.txt_log.configure(state=tk.NORMAL)
            self.txt_log.insert(tk.END, "\n".join(batch) + "\n")
            self.txt_log.see(tk.END)
            self.txt_log.configure(state=tk.DISABLED)

        self.root.after(150, self._drain_logs)

    def _rerender_logs(self) -> None:
        flt = self.var_filter.get().strip().lower()
        lines = [ln for ln in self._all_logs if not flt or flt in ln.lower()]
        self.txt_log.configure(state=tk.NORMAL)
        self.txt_log.delete("1.0", tk.END)
        if lines:
            self.txt_log.insert(tk.END, "\n".join(lines) + "\n")
            self.txt_log.see(tk.END)
        self.txt_log.configure(state=tk.DISABLED)

    def _clear_logs(self) -> None:
        self._all_logs.clear()
        self.txt_log.configure(state=tk.NORMAL)
        self.txt_log.delete("1.0", tk.END)
        self.txt_log.configure(state=tk.DISABLED)

    def _export_logs(self) -> None:
        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Text files", "*.txt")],
            initialfile="server_packet_log.txt",
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(self._all_logs))
            messagebox.showinfo("Xuất log", f"Đã xuất {len(self._all_logs)} dòng log.")

    def _refresh_dashboard(self) -> None:
        snap = self.server.get_snapshot()
        self.lbl_counters.configure(
            text=(
                f"Số Client đang kết nối: {snap['client_count']}      |      "
                f"Gói nhận: {snap['packets_in']:,}      |      "
                f"Gói gửi: {snap['packets_out']:,}"
            )
        )
        for item in self.tree_clients.get_children():
            self.tree_clients.delete(item)
        for c in snap["clients"]:
            self.tree_clients.insert(
                "",
                tk.END,
                values=(
                    c["addr"],
                    c["username"],
                    c["role"],
                    c["connected_at"],
                    c["last_seen"],
                    c["status"],
                    f"{c['bytes_in']:,} / {c['bytes_out']:,}",
                ),
            )
        self.root.after(1000, self._refresh_dashboard)

    def _on_close(self) -> None:
        self.stop_server()
        self.db.close_all()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
