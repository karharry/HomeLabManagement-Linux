"""Common base for session-bound pages: hooks up the `session.updated` topic signal and an optional
periodic-refresh QTimer (mirrors the Swift pages' `.task { await every(N) { ... } }` pattern)."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget


class SessionPage(QWidget):
    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._deferred: list[str] = []
        self._defer_timer = QTimer(self)
        self._defer_timer.setSingleShot(True)
        self._defer_timer.timeout.connect(self._flush_deferred)
        session.updated.connect(self._dispatch_updated)

    def _dispatch_updated(self, topic: str):
        """Holds refreshes back while a popup (dropdown, row menu, combo list) is open: pages rebuild
        their widgets on every update, which would destroy the menu the user is looking at."""
        if QApplication.activePopupWidget() is not None:
            if topic not in self._deferred:
                self._deferred.append(topic)
            self._defer_timer.start(300)
            return
        self._on_updated(topic)

    def _flush_deferred(self):
        if QApplication.activePopupWidget() is not None:
            self._defer_timer.start(300)
            return
        topics, self._deferred = self._deferred, []
        for t in topics:
            self._on_updated(t)

    def start_polling(self, interval_ms: int, immediate: bool = True):
        if immediate:
            self._tick()
        self._timer.start(interval_ms)

    def stop_polling(self):
        self._timer.stop()

    def _tick(self):
        """Override: trigger session.refresh_x() (runs on the worker thread)."""

    def _on_updated(self, topic: str):
        """Override: refresh the UI from session state when topic matches what this page shows."""

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
