"""
Log View - Auto-scrolling terminal-style output panel.
"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

# ANSI-style coloring by message content
LOG_COLORS = {
    "✓": "#4EC94E",
    "✗": "#E05252",
    "⚠": "#F0A500",
    "⟳": "#5BAFFF",
    "🔧": "#C678DD",
    "🤖": "#56B6C2",
    "===": "#E5C07B",
    "AI:": "#56B6C2",
    "Progress": "#61AFEF",
}
DEFAULT_COLOR = "#ABB2BF"
TIMESTAMP_COLOR = "#5C6370"


def _pick_color(text: str) -> str:
    for key, color in LOG_COLORS.items():
        if key in text:
            return color
    return DEFAULT_COLOR


class LogView(QWidget):
    """
    Terminal-style scrollable log output panel with:
    - Syntax-colored lines
    - Auto-scroll with manual override
    - Copy / Clear buttons
    - Line count indicator
    """

    cleared = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._auto_scroll = True
        self._line_count = 0
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)

        self._title = self._make_label("Terminal Output")
        self._line_label = self._make_label("0 lines")
        self._line_label.setStyleSheet("color: #5C6370; font-size: 11px;")

        self._clear_btn = QPushButton("Clear")
        self._clear_btn.setFixedSize(60, 24)
        self._clear_btn.setStyleSheet(self._btn_style())
        self._clear_btn.clicked.connect(self.clear)

        self._copy_btn = QPushButton("Copy")
        self._copy_btn.setFixedSize(60, 24)
        self._copy_btn.setStyleSheet(self._btn_style())
        self._copy_btn.clicked.connect(self._copy_all)

        self._scroll_btn = QPushButton("⬇ Auto")
        self._scroll_btn.setFixedSize(72, 24)
        self._scroll_btn.setCheckable(True)
        self._scroll_btn.setChecked(True)
        self._scroll_btn.setStyleSheet(self._btn_style(toggle=True))
        self._scroll_btn.clicked.connect(self._toggle_auto_scroll)

        toolbar.addWidget(self._title)
        toolbar.addStretch()
        toolbar.addWidget(self._line_label)
        toolbar.addWidget(self._copy_btn)
        toolbar.addWidget(self._clear_btn)
        toolbar.addWidget(self._scroll_btn)
        layout.addLayout(toolbar)

        # Text area
        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setFont(QFont("Consolas", 10))
        self._log.setStyleSheet("""
            QTextEdit {
                background-color: #1A1D23;
                color: #ABB2BF;
                border: 1px solid #3A3F4B;
                border-radius: 4px;
                padding: 6px;
            }
        """)
        self._log.verticalScrollBar().rangeChanged.connect(self._on_range_changed)
        layout.addWidget(self._log)

    def append_line(self, text: str):
        """Append a colored line to the log."""
        # Split timestamp from content
        color = DEFAULT_COLOR
        if text.startswith("[") and "]" in text:
            bracket_end = text.index("]") + 1
            ts_part = text[:bracket_end]
            rest = text[bracket_end:]
            color = _pick_color(rest)

            cursor = self._log.textCursor()
            cursor.movePosition(QTextCursor.End)

            # Timestamp in muted color
            fmt_ts = QTextCharFormat()
            fmt_ts.setForeground(QColor(TIMESTAMP_COLOR))
            cursor.insertText(ts_part, fmt_ts)

            # Message
            fmt_msg = QTextCharFormat()
            fmt_msg.setForeground(QColor(color))
            cursor.insertText(rest + "\n", fmt_msg)
        else:
            color = _pick_color(text)
            cursor = self._log.textCursor()
            cursor.movePosition(QTextCursor.End)
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            cursor.insertText(text + "\n", fmt)

        self._line_count += 1
        self._line_label.setText(f"{self._line_count} lines")

        if self._auto_scroll:
            self._log.verticalScrollBar().setValue(
                self._log.verticalScrollBar().maximum()
            )

    def clear(self):
        self._log.clear()
        self._line_count = 0
        self._line_label.setText("0 lines")
        self.cleared.emit()

    def _copy_all(self):
        self._log.selectAll()
        self._log.copy()
        self._log.textCursor().clearSelection()

    def _toggle_auto_scroll(self, checked: bool):
        self._auto_scroll = checked
        icon = "⬇ Auto" if checked else "⬆ Manual"
        self._scroll_btn.setText(icon)

    def _on_range_changed(self):
        if self._auto_scroll:
            self._log.verticalScrollBar().setValue(
                self._log.verticalScrollBar().maximum()
            )

    def get_all_text(self) -> str:
        return self._log.toPlainText()

    @staticmethod
    def _make_label(text: str):
        from PySide6.QtWidgets import QLabel
        lbl = QLabel(text)
        lbl.setStyleSheet("color: #ABB2BF; font-size: 12px; font-weight: bold;")
        return lbl

    @staticmethod
    def _btn_style(toggle: bool = False) -> str:
        base = """
            QPushButton {
                background-color: #2C313A;
                color: #ABB2BF;
                border: 1px solid #3A3F4B;
                border-radius: 4px;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #3A3F4B; }
            QPushButton:pressed { background-color: #4B5263; }
        """
        if toggle:
            base += """
            QPushButton:checked {
                background-color: #3A7BD5;
                color: #FFFFFF;
                border-color: #4A8BE5;
            }
            """
        return base
