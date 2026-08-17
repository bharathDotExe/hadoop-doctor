"""
Progress View - Shows installation steps, current state,
progress bar, elapsed/estimated time, and status indicators.
"""

import time
from typing import Dict, List, Optional

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.resume_manager import InstallState

# Step display names
STEP_LABELS: Dict[str, str] = {
    InstallState.NOT_STARTED:       "Not Started",
    InstallState.PRECHECK:          "System Precheck",
    InstallState.INSTALL_WSL:       "Install WSL",
    InstallState.UPDATE_WSL:        "Update WSL",
    InstallState.CONFIGURE_WSL2:    "Configure WSL 2",
    InstallState.ENABLE_HYPERV:     "Enable Hyper-V",
    InstallState.REBOOT_REQUIRED:   "Reboot Required",
    InstallState.WAIT_FOR_REBOOT:   "Waiting for Reboot",
    InstallState.CHECK_DOCKER:      "Check Docker",
    InstallState.START_DOCKER:      "Start Docker",
    InstallState.CREATE_DIRECTORY:  "Create Directory",
    InstallState.GENERATE_COMPOSE:  "Generate Compose",
    InstallState.VALIDATE_COMPOSE:  "Validate Compose",
    InstallState.START_CLUSTER:     "Start Cluster",
    InstallState.VERIFY_CONTAINERS: "Verify Containers",
    InstallState.VERIFY_HDFS:       "Verify HDFS",
    InstallState.VERIFY_YARN:       "Verify YARN",
    InstallState.COMPLETE:          "Complete ✓",
    InstallState.FAILED:            "Failed ✗",
}

STATUS_COLORS = {
    "done":    "#4EC94E",
    "active":  "#61AFEF",
    "pending": "#4B5263",
    "failed":  "#E05252",
    "warn":    "#F0A500",
}


class StepItem(QFrame):
    """Single step indicator row."""

    def __init__(self, state: str, label: str, parent=None):
        super().__init__(parent)
        self.state = state
        self._status = "pending"
        self.setFixedHeight(36)
        self.setStyleSheet("border: none;")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(10)

        # Status dot
        self._dot = QLabel("●")
        self._dot.setFixedWidth(16)
        self._dot.setAlignment(Qt.AlignCenter)

        # Label
        self._label = QLabel(label)
        self._label.setFont(QFont("Segoe UI", 10))

        layout.addWidget(self._dot)
        layout.addWidget(self._label)
        layout.addStretch()

        self._apply_style()

    def set_status(self, status: str):
        """status: 'done' | 'active' | 'pending' | 'failed' | 'warn'"""
        self._status = status
        self._apply_style()

    def _apply_style(self):
        color = STATUS_COLORS.get(self._status, STATUS_COLORS["pending"])
        icons = {"done": "✓", "active": "⟳", "pending": "○", "failed": "✗", "warn": "⚠"}
        icon = icons.get(self._status, "○")

        self._dot.setText(icon)
        self._dot.setStyleSheet(f"color: {color}; font-size: 13px;")

        if self._status == "active":
            self._label.setStyleSheet(f"color: {color}; font-weight: bold;")
            self.setStyleSheet(f"background: #2A2D35; border-left: 3px solid {color}; border-radius: 3px;")
        elif self._status == "done":
            self._label.setStyleSheet(f"color: {color};")
            self.setStyleSheet("background: transparent; border: none;")
        elif self._status == "failed":
            self._label.setStyleSheet(f"color: {color}; font-weight: bold;")
            self.setStyleSheet(f"background: #2D2020; border-left: 3px solid {color}; border-radius: 3px;")
        else:
            self._label.setStyleSheet("color: #5C6370;")
            self.setStyleSheet("background: transparent; border: none;")


class ProgressView(QWidget):
    """
    Shows:
    - Step list with status indicators
    - Overall progress bar
    - Current step details
    - Elapsed / estimated time
    - Current command being run
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._steps: Dict[str, StepItem] = {}
        self._start_time: Optional[float] = None
        self._current_state = InstallState.NOT_STARTED
        self._setup_ui()

        # Elapsed time ticker
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._update_elapsed)
        self._timer.start()

    def _setup_ui(self):
        main = QHBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        # ─── Left: step list ───────────────────────────────────────────────
        left_panel = QWidget()
        left_panel.setFixedWidth(220)
        left_panel.setStyleSheet("background: #1E2127; border-right: 1px solid #3A3F4B;")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 10, 0, 10)
        left_layout.setSpacing(2)

        sidebar_title = QLabel("Installation Steps")
        sidebar_title.setStyleSheet("color: #ABB2BF; font-size: 12px; font-weight: bold; padding: 0 8px 6px 8px;")
        left_layout.addWidget(sidebar_title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("border: none; background: transparent;")

        step_container = QWidget()
        step_container.setStyleSheet("background: transparent;")
        step_layout = QVBoxLayout(step_container)
        step_layout.setContentsMargins(4, 0, 4, 0)
        step_layout.setSpacing(2)

        for state in InstallState.ORDERED:
            if state == InstallState.NOT_STARTED:
                continue
            item = StepItem(state, STEP_LABELS.get(state, state))
            self._steps[state] = item
            step_layout.addWidget(item)

        step_layout.addStretch()
        scroll.setWidget(step_container)
        left_layout.addWidget(scroll)

        main.addWidget(left_panel)

        # ─── Right: progress details ───────────────────────────────────────
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(20, 20, 20, 20)
        right_layout.setSpacing(14)

        # Current step label
        self._current_step_label = QLabel("Ready to install")
        self._current_step_label.setFont(QFont("Segoe UI", 16, QFont.Bold))
        self._current_step_label.setStyleSheet("color: #E5C07B;")
        right_layout.addWidget(self._current_step_label)

        # Progress bar
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFixedHeight(12)
        self._progress_bar.setTextVisible(True)
        self._progress_bar.setStyleSheet("""
            QProgressBar {
                background: #2C313A;
                border: none;
                border-radius: 6px;
                color: transparent;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #3A7BD5, stop:1 #00D2FF);
                border-radius: 6px;
            }
        """)
        right_layout.addWidget(self._progress_bar)

        self._pct_label = QLabel("0%")
        self._pct_label.setStyleSheet("color: #61AFEF; font-size: 12px;")
        right_layout.addWidget(self._pct_label)

        # Info grid
        info_grid = QHBoxLayout()
        self._elapsed_label = self._info_block("Elapsed", "0s")
        self._eta_label = self._info_block("Estimated", "—")
        self._state_label = self._info_block("State", "NOT_STARTED")
        info_grid.addWidget(self._elapsed_label[0])
        info_grid.addWidget(self._eta_label[0])
        info_grid.addWidget(self._state_label[0])
        info_grid.addStretch()
        right_layout.addLayout(info_grid)

        # Separator
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color: #3A3F4B;")
        right_layout.addWidget(sep)

        # Current command
        cmd_title = QLabel("Current Operation")
        cmd_title.setStyleSheet("color: #5C6370; font-size: 11px; font-weight: bold;")
        right_layout.addWidget(cmd_title)

        self._command_label = QLabel("—")
        self._command_label.setFont(QFont("Consolas", 10))
        self._command_label.setStyleSheet("""
            color: #98C379;
            background: #1A1D23;
            border: 1px solid #3A3F4B;
            border-radius: 4px;
            padding: 6px 10px;
        """)
        self._command_label.setWordWrap(True)
        right_layout.addWidget(self._command_label)

        right_layout.addStretch()
        main.addWidget(right_panel)

    # ─── Public API ──────────────────────────────────────────────────────────

    def set_state(self, state: str, completed_steps: List[str] = None, failed_steps: List[str] = None):
        """Update step indicators and current state display."""
        self._current_state = state
        completed = set(completed_steps or [])
        failed    = set(failed_steps or [])

        for s, item in self._steps.items():
            if s in failed:
                item.set_status("failed")
            elif s in completed:
                item.set_status("done")
            elif s == state:
                item.set_status("active")
            else:
                item.set_status("pending")

        label = STEP_LABELS.get(state, state.replace("_", " ").title())
        self._current_step_label.setText(label)
        self._state_label[1].setText(state)

        # Scroll the step list so the active item is visible
        if state in self._steps:
            item_widget = self._steps[state]
            # Find the scroll area and scroll to the item
            for child in self.findChildren(QScrollArea):
                child.ensureWidgetVisible(item_widget)

    def set_progress(self, percent: int, message: str = ""):
        self._progress_bar.setValue(percent)
        self._pct_label.setText(f"{percent}%")
        if message:
            self._command_label.setText(message)

    def set_command(self, command: str):
        """Show the currently executing command."""
        # Truncate long commands
        display = command if len(command) <= 120 else command[:117] + "..."
        self._command_label.setText(display)

    def start_timer(self):
        self._start_time = time.time()

    def stop_timer(self):
        self._start_time = None

    def _update_elapsed(self):
        if self._start_time:
            elapsed = time.time() - self._start_time
            m = int(elapsed // 60)
            s = int(elapsed % 60)
            self._elapsed_label[1].setText(f"{m}m {s:02d}s")

    def set_eta(self, seconds: Optional[int]):
        if seconds is None:
            self._eta_label[1].setText("—")
        else:
            m = seconds // 60
            s = seconds % 60
            self._eta_label[1].setText(f"~{m}m {s:02d}s")

    @staticmethod
    def _info_block(title: str, value: str):
        container = QWidget()
        container.setStyleSheet("""
            background: #22262E;
            border: 1px solid #3A3F4B;
            border-radius: 6px;
            padding: 8px 14px;
        """)
        container.setFixedWidth(130)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(2)
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet("color: #5C6370; font-size: 10px;")
        value_lbl = QLabel(value)
        value_lbl.setStyleSheet("color: #E5C07B; font-size: 14px; font-weight: bold;")
        layout.addWidget(title_lbl)
        layout.addWidget(value_lbl)
        return container, value_lbl
