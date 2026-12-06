"""Tiện ích giao diện Tkinter dùng chung (chạy tác vụ mạng ở thread nền không treo UI)."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox
from typing import Any, Callable

from client.socket_client import ClientError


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
            except tk.TclError:
                pass
            return

        if on_success:
            try:
                widget.after(0, lambda: on_success(res))
            except tk.TclError:
                pass

    threading.Thread(target=_runner, daemon=True).start()


def format_err(exc: Exception) -> str:
    if isinstance(exc, ClientError):
        return f"[{exc.code}] {exc.message}"
    return str(exc)
