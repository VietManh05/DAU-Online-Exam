"""Tiện ích giao diện Tkinter dùng chung: style thống nhất, widget helper và chạy tác vụ nền."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from client.socket_client import ClientError

# Bảng màu thống nhất toàn ứng dụng
BG_APP = "#F1F5F9"
BG_SURFACE = "#FFFFFF"
BG_HEADER = "#0F2942"
BG_SUBHEADER = "#1E293B"
BG_MUTED = "#F8FAFC"
BORDER_COLOR = "#CBD5E1"
TEXT_PRIMARY = "#0F172A"
TEXT_SECONDARY = "#475569"

COLOR_PRIMARY = "#2563EB"
COLOR_SUCCESS = "#16A34A"
COLOR_DANGER = "#DC2626"
COLOR_WARNING = "#D97706"
COLOR_SECONDARY = "#475569"


def configure_ttk_theme(root: tk.Misc) -> None:
    """Thiết lập style ttk gọn gàng, khoảng cách thoáng và dễ đọc."""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(".", font=("Segoe UI", 9), background=BG_APP, foreground=TEXT_PRIMARY)
    style.configure("TFrame", background=BG_APP)
    style.configure("Surface.TFrame", background=BG_SURFACE)
    style.configure("TLabel", background=BG_APP, foreground=TEXT_PRIMARY)
    style.configure("TLabelframe", background=BG_APP, bordercolor=BORDER_COLOR)
    style.configure("TLabelframe.Label", background=BG_APP, foreground=BG_HEADER, font=("Segoe UI", 9, "bold"))

    style.configure("TNotebook", background=BG_APP, borderwidth=0)
    style.configure("TNotebook.Tab", padding=(14, 7), font=("Segoe UI", 9, "bold"))
    style.map(
        "TNotebook.Tab",
        background=[("selected", BG_SURFACE), ("!selected", "#E2E8F0")],
        foreground=[("selected", BG_HEADER), ("!selected", TEXT_SECONDARY)],
    )

    style.configure("Treeview", rowheight=27, font=("Segoe UI", 9), background=BG_SURFACE, fieldbackground=BG_SURFACE)
    style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"), background="#E2E8F0", foreground=TEXT_PRIMARY, padding=(6, 5))
    style.map("Treeview", background=[("selected", "#DBEAFE")], foreground=[("selected", TEXT_PRIMARY)])

    style.configure("TButton", padding=(10, 5), font=("Segoe UI", 9))


def make_button(
    parent: tk.Misc,
    text: str,
    command: Callable[[], Any],
    variant: str = "secondary",
    padx: int = 11,
    pady: int = 4,
    bold: bool = False,
) -> tk.Button:
    """Tạo nút phẳng đồng nhất về màu sắc, padding và kích thước."""
    palette = {
        "primary": (COLOR_PRIMARY, "white"),
        "success": (COLOR_SUCCESS, "white"),
        "danger": (COLOR_DANGER, "white"),
        "warning": (COLOR_WARNING, "white"),
        "secondary": ("#E2E8F0", TEXT_PRIMARY),
        "dark": ("#334155", "white"),
    }
    bg, fg = palette.get(variant, palette["secondary"])
    weight = "bold" if (bold or variant in ("primary", "success", "danger")) else "normal"
    return tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=bg,
        activeforeground=fg,
        font=("Segoe UI", 9, weight),
        relief=tk.FLAT,
        cursor="hand2",
        padx=padx,
        pady=pady,
        bd=0,
    )


def build_treeview(
    parent: tk.Misc,
    columns: list[tuple[str, str, int]],
    *,
    height: int | None = None,
    padx: int = 0,
    pady: int = 0,
) -> ttk.Treeview:
    """Tạo bảng Treeview kèm thanh cuộn dọc gọn gàng."""
    wrap = tk.Frame(parent, bg=BG_APP)
    wrap.pack(fill=tk.BOTH, expand=True, padx=padx, pady=pady)

    col_ids = [c[0] for c in columns]
    kwargs: dict[str, Any] = {"columns": col_ids, "show": "headings"}
    if height is not None:
        kwargs["height"] = height
    tree = ttk.Treeview(wrap, **kwargs)
    for cid, heading, width in columns:
        tree.heading(cid, text=heading)
        tree.column(cid, width=width, anchor=tk.W)

    sc = ttk.Scrollbar(wrap, orient=tk.VERTICAL, command=tree.yview)
    tree.configure(yscrollcommand=sc.set)
    tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    sc.pack(side=tk.RIGHT, fill=tk.Y)
    return tree


def show_text_modal(parent: tk.Misc, title: str, body: str, geometry: str = "740x500") -> None:
    """Hiển thị hộp thoại văn bản chỉ đọc có thanh cuộn."""
    dlg = tk.Toplevel(parent)
    dlg.title(title)
    dlg.geometry(geometry)
    dlg.grab_set()

    wrap = tk.Frame(dlg, bg=BG_APP, padx=8, pady=8)
    wrap.pack(fill=tk.BOTH, expand=True)

    txt = tk.Text(wrap, wrap=tk.WORD, font=("Segoe UI", 10), bg=BG_SURFACE, padx=10, pady=8)
    sc = ttk.Scrollbar(wrap, orient=tk.VERTICAL, command=txt.yview)
    txt.configure(yscrollcommand=sc.set)
    txt.insert("1.0", body)
    txt.configure(state=tk.DISABLED)
    txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    sc.pack(side=tk.RIGHT, fill=tk.Y)

    ttk.Button(dlg, text="Đóng", command=dlg.destroy).pack(pady=(0, 8))


def run_async(
    widget: tk.Misc,
    work_fn: Callable[[], Any],
    on_success: Callable[[Any], None] | None = None,
    on_error: Callable[[Exception], None] | None = None,
) -> None:
    """Chạy hàm mạng ở thread nền và đưa kết quả về luồng Tkinter bằng widget.after(0, ...)."""

    def _runner() -> None:
        try:
            res = work_fn()
        except Exception as exc:
            error = exc

            def _err() -> None:
                if on_error:
                    on_error(error)
                else:
                    messagebox.showerror("Thông báo lỗi", format_err(error))
            try:
                widget.after(0, _err)
            except (tk.TclError, RuntimeError):
                pass
            return

        if on_success:
            try:
                widget.after(0, lambda: on_success(res))
            except (tk.TclError, RuntimeError):
                pass

    threading.Thread(target=_runner, daemon=True).start()


def format_err(exc: Exception) -> str:
    if isinstance(exc, ClientError):
        return f"[{exc.code}] {exc.message}"
    return str(exc)
