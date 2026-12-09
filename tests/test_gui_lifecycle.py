from __future__ import annotations

from types import SimpleNamespace

import pytest

tk = pytest.importorskip("tkinter")
from tkinter import ttk

from common.protocol import ACTIONS
from client.ui.exam_room_ui import StudentExamPortal, _ExamRoomView
from client.ui.question_exam_ui import QuestionBankFrame
from common.constants import ROLE_GIANG_VIEN


def test_exam_room_ignores_queued_ui_callbacks_after_destroy() -> None:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display is unavailable: {exc}")

    root.withdraw()
    view = object.__new__(_ExamRoomView)
    ttk.Frame.__init__(view, root)
    view._closed = False
    view._shortcut_top = root
    view._shortcut_bindings = []
    view.queue = SimpleNamespace(stop=lambda: None)
    view.questions = []
    view._answers = {}
    view.lbl_save_status = tk.Label(view)
    view.lbl_save_status.pack()
    view._bind_shortcuts()

    view._on_queue_status("SAVED", "Saved", 0)
    view._on_answer_acked(1, 1)
    view._merge_from_server({"answers": []})
    view.destroy()

    try:
        root.update()
        view._select_option_index(0)
    finally:
        root.destroy()


def test_student_ui_checks_proctor_open_before_joining_exam(monkeypatch: pytest.MonkeyPatch) -> None:
    class WaitingClient:
        actions: list[str]

        def __init__(self) -> None:
            self.actions = []

        def request(self, action: str, _data: dict[str, int]) -> dict[str, object]:
            self.actions.append(action)
            return {"status": "PENDING", "can_start": False}

    client = WaitingClient()
    portal = object.__new__(StudentExamPortal)
    portal.client = client
    portal.refresh = lambda: None
    monkeypatch.setattr(
        "client.ui.exam_room_ui.run_async",
        lambda _widget, work, on_success, _on_error=None: on_success(work()),
    )
    monkeypatch.setattr("client.ui.exam_room_ui.messagebox.showinfo", lambda *args, **kwargs: None)

    StudentExamPortal._start_exam_session(portal, 7)

    assert client.actions == [ACTIONS.JOIN_WAITING_ROOM]


def test_lecturer_question_bank_has_import_progress_widgets(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display is unavailable: {exc}")

    class FakeClient:
        user = {"id": 1, "role": ROLE_GIANG_VIEN}

        def request(self, _action: str, _data: dict[str, object]) -> dict[str, object]:
            return {"items": []}

    monkeypatch.setattr(QuestionBankFrame, "_load_subjects", lambda self: None)
    root.withdraw()
    try:
        frame = QuestionBankFrame(root, FakeClient(), role=ROLE_GIANG_VIEN)
        assert hasattr(frame, "prog_bar")
        assert hasattr(frame, "lbl_prog")
        assert hasattr(frame, "prog")
        frame.destroy()
    finally:
        root.destroy()
