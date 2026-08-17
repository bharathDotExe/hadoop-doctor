"""
Main Window - Primary application window.
Modern dark UI with live status cards, proper progress navigation,
reboot guidance, and real-time Docker/Hadoop health polling.
"""

import webbrowser
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, Qt, QThread, Signal, QObject, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTabWidget,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.orchestrator import Orchestrator
from core.resume_manager import InstallState
from ui.log_view import LogView
from ui.progress_view import ProgressView

HADOOP_DIR = Path(r"C:\hadoop-docker")


# ─── Worker thread ────────────────────────────────────────────────────────────

class OrchestratorSignals(QObject):
    state_changed  = Signal(str)
    progress       = Signal(int, str)
    output         = Signal(str)
    complete       = Signal(bool, object)


class OrchestratorWorker(QThread):
    """Runs the Orchestrator in a background thread."""

    def __init__(self, orchestrator: Orchestrator, signals: OrchestratorSignals):
        super().__init__()
        self.orchestrator = orchestrator
        self.signals = signals

    def run(self):
        self.orchestrator.on_state_change = self.signals.state_changed.emit
        self.orchestrator.on_progress     = self.signals.progress.emit
        self.orchestrator.on_output       = self.signals.output.emit
        self.orchestrator.on_complete     = self.signals.complete.emit
        self.orchestrator.start()


# ─── Live status poller ───────────────────────────────────────────────────────

class StatusPoller(QThread):
    """
    Polls Docker daemon and Hadoop HTTP endpoints every few seconds
    and emits the live status so the UI cards stay current.
    """
    status_ready = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = False

    def run(self):
        import time
        import requests
        from core.command_runner import CommandRunner

        self._running = True
        runner = CommandRunner(output_callback=lambda _: None)

        while self._running:
            status = {}

            # Docker daemon
            try:
                import subprocess
                r = subprocess.run(
                    ["docker", "info", "--format", "{{.ServerVersion}}"],
                    capture_output=True, text=True, timeout=5,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )
                status["docker"] = r.returncode == 0 and r.stdout.strip() != ""
                status["docker_version"] = r.stdout.strip() if status["docker"] else ""
            except Exception:
                status["docker"] = False
                status["docker_version"] = ""

            # HDFS NameNode UI
            for name, url in [("hdfs", "http://localhost:9870"), ("yarn", "http://localhost:8088")]:
                try:
                    resp = requests.get(url, timeout=3, allow_redirects=True)
                    status[name] = resp.status_code == 200
                except Exception:
                    status[name] = False

            # WSL version from registry (fast, no subprocess)
            try:
                import winreg
                key = winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Lxss"
                )
                val, _ = winreg.QueryValueEx(key, "DefaultVersion")
                winreg.CloseKey(key)
                status["wsl_version"] = int(val)
                status["wsl"] = int(val) == 2
            except Exception:
                status["wsl"] = False
                status["wsl_version"] = 0

            self.status_ready.emit(status)
            time.sleep(5)

    def stop(self):
        self._running = False


# ─── Main window ──────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    """Primary application window for Hadoop Doctor."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Hadoop Doctor — One-Click Hadoop Installer")
        self.setMinimumSize(1100, 720)
        self.resize(1280, 800)

        self._orchestrator: Optional[Orchestrator] = None
        self._worker: Optional[OrchestratorWorker] = None
        self._signals = OrchestratorSignals()
        self._current_state = InstallState.NOT_STARTED
        self._completed_steps = []
        self._failed_steps = []
        self._install_running = False

        self._setup_ui()
        self._connect_signals()
        self._apply_theme()

        # Start live status polling immediately
        self._poller = StatusPoller(self)
        self._poller.status_ready.connect(self._on_live_status)
        self._poller.start()

        # Elapsed timer for status bar
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._tick_elapsed)

    # ─── UI setup ──────────────────────────────────────────────────────────

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_sidebar())
        body.addWidget(self._build_content(), stretch=1)
        root.addLayout(body, stretch=1)

        self._status_bar = QStatusBar()
        self._status_bar.setStyleSheet(
            "background:#1A1D23; color:#5C6370; border-top:1px solid #3A3F4B;"
        )
        self.setStatusBar(self._status_bar)
        self._status_bar.showMessage("Ready — Click 'Install Hadoop' to begin.")

    def _build_header(self) -> QWidget:
        header = QWidget()
        header.setFixedHeight(56)
        header.setStyleSheet("background:#21252B; border-bottom:1px solid #3A3F4B;")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(16, 0, 16, 0)

        logo = QLabel("🐘")
        logo.setFont(QFont("Segoe UI Emoji", 22))
        layout.addWidget(logo)

        title = QLabel("Hadoop Doctor")
        title.setFont(QFont("Segoe UI", 16, QFont.Bold))
        title.setStyleSheet("color:#E5C07B; margin-left:8px;")
        layout.addWidget(title)

        subtitle = QLabel(" — Automated Hadoop on Docker via WSL 2")
        subtitle.setFont(QFont("Segoe UI", 10))
        subtitle.setStyleSheet("color:#5C6370;")
        layout.addWidget(subtitle)

        layout.addStretch()

        self._header_state = QLabel("● Not Started")
        self._header_state.setStyleSheet("color:#5C6370; font-size:12px;")
        layout.addWidget(self._header_state)

        return header

    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setFixedWidth(180)
        sidebar.setStyleSheet("background:#1E2127; border-right:1px solid #3A3F4B;")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(0, 20, 0, 20)
        layout.setSpacing(4)

        nav_title = QLabel("NAVIGATION")
        nav_title.setStyleSheet(
            "color:#4B5263; font-size:10px; font-weight:bold; padding:0 16px 8px;"
        )
        layout.addWidget(nav_title)

        self._nav_buttons = {}
        nav_items = [
            ("overview", "📊 Overview"),
            ("progress", "⚙ Progress"),
            ("logs",     "📋 Logs"),
            ("report",   "📄 Report"),
        ]
        for key, label in nav_items:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setFixedHeight(40)
            btn.setStyleSheet(self._nav_btn_style())
            btn.clicked.connect(lambda checked, k=key: self._navigate(k))
            layout.addWidget(btn)
            self._nav_buttons[key] = btn

        layout.addStretch()

        version_lbl = QLabel("v1.0.0")
        version_lbl.setStyleSheet("color:#3A3F4B; font-size:10px; padding:0 16px;")
        layout.addWidget(version_lbl)

        self._nav_buttons["overview"].setChecked(True)
        return sidebar

    def _build_content(self) -> QWidget:
        self._stack = QStackedWidget()
        self._page_index = {}

        self._stack.addWidget(self._build_overview_page())
        self._page_index["overview"] = 0

        self._progress_view = ProgressView()
        self._stack.addWidget(self._progress_view)
        self._page_index["progress"] = 1

        self._log_view = LogView()
        self._stack.addWidget(self._log_view)
        self._page_index["logs"] = 2

        self._stack.addWidget(self._build_report_page())
        self._page_index["report"] = 3

        return self._stack

    def _build_overview_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(20)

        # Hero card
        hero = QFrame()
        hero.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
                    stop:0 #1E2127, stop:1 #2C313A);
                border: 1px solid #3A3F4B;
                border-radius: 12px;
            }
        """)
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(30, 30, 30, 30)
        hero_layout.setSpacing(10)

        hero_title = QLabel("One-Click Hadoop Installation")
        hero_title.setFont(QFont("Segoe UI", 20, QFont.Bold))
        hero_title.setStyleSheet("color:#E5C07B;")

        hero_desc = QLabel(
            "Hadoop Doctor automates the complete setup of Apache Hadoop\n"
            "on Windows using WSL 2 and Docker Desktop — including:\n\n"
            "  ✓  WSL 2 installation and configuration\n"
            "  ✓  Hyper-V / virtualization setup\n"
            "  ✓  Docker Desktop management\n"
            "  ✓  Hadoop cluster deployment (NameNode, DataNode, YARN)\n"
            "  ✓  Automatic error detection and self-healing\n"
            "  ✓  Resume after reboot"
        )
        hero_desc.setFont(QFont("Segoe UI", 11))
        hero_desc.setStyleSheet("color:#ABB2BF; line-height:1.6;")

        hero_layout.addWidget(hero_title)
        hero_layout.addWidget(hero_desc)
        layout.addWidget(hero)

        # ── Action buttons ──────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self._install_btn = QPushButton("▶  Install Hadoop")
        self._install_btn.setFixedSize(180, 48)
        self._install_btn.setFont(QFont("Segoe UI", 12, QFont.Bold))
        self._install_btn.setStyleSheet(self._primary_btn_style())
        self._install_btn.clicked.connect(self._on_install_clicked)

        self._pause_btn = QPushButton("⏸  Pause")
        self._pause_btn.setFixedSize(120, 48)
        self._pause_btn.setFont(QFont("Segoe UI", 11))
        self._pause_btn.setStyleSheet(self._secondary_btn_style())
        self._pause_btn.setEnabled(False)
        self._pause_btn.clicked.connect(self._on_pause_clicked)

        self._retry_btn = QPushButton("⟳  Retry Failed")
        self._retry_btn.setFixedSize(140, 48)
        self._retry_btn.setFont(QFont("Segoe UI", 11))
        self._retry_btn.setStyleSheet(self._secondary_btn_style())
        self._retry_btn.setEnabled(False)
        self._retry_btn.clicked.connect(self._on_retry_clicked)

        self._open_ui_btn = QPushButton("🌐  Open Hadoop UI")
        self._open_ui_btn.setFixedSize(160, 48)
        self._open_ui_btn.setFont(QFont("Segoe UI", 11))
        self._open_ui_btn.setStyleSheet(self._secondary_btn_style())
        self._open_ui_btn.setEnabled(False)
        self._open_ui_btn.clicked.connect(self._on_open_ui_clicked)

        self._export_btn = QPushButton("📄  Export Report")
        self._export_btn.setFixedSize(150, 48)
        self._export_btn.setFont(QFont("Segoe UI", 11))
        self._export_btn.setStyleSheet(self._secondary_btn_style())
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export_report)

        for btn in [self._install_btn, self._pause_btn, self._retry_btn,
                    self._open_ui_btn, self._export_btn]:
            btn_row.addWidget(btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        # ── Live status cards ────────────────────────────────────────────────
        cards_label = QLabel("Live System Status")
        cards_label.setStyleSheet("color:#5C6370; font-size:11px; font-weight:bold;")
        layout.addWidget(cards_label)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)
        self._card_wsl    = self._status_card("WSL", "Checking…", "#5C6370")
        self._card_docker = self._status_card("Docker", "Checking…", "#5C6370")
        self._card_hdfs   = self._status_card("HDFS NameNode", "Checking…", "#5C6370")
        self._card_yarn   = self._status_card("YARN", "Checking…", "#5C6370")
        for card, _ in [self._card_wsl, self._card_docker,
                        self._card_hdfs, self._card_yarn]:
            cards_row.addWidget(card)
        cards_row.addStretch()
        layout.addLayout(cards_row)

        # ── Current install status line ──────────────────────────────────────
        self._install_status_label = QLabel("")
        self._install_status_label.setFont(QFont("Consolas", 10))
        self._install_status_label.setStyleSheet(
            "color:#61AFEF; background:#1A1D23; border:1px solid #3A3F4B; "
            "border-radius:4px; padding:6px 10px;"
        )
        self._install_status_label.setWordWrap(True)
        self._install_status_label.setVisible(False)
        layout.addWidget(self._install_status_label)

        layout.addStretch()
        return page

    def _build_report_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 20, 20, 20)

        title = QLabel("Installation Report")
        title.setFont(QFont("Segoe UI", 14, QFont.Bold))
        title.setStyleSheet("color:#E5C07B;")
        layout.addWidget(title)

        self._report_browser = QTextBrowser()
        self._report_browser.setStyleSheet("""
            QTextBrowser {
                background:#1A1D23; color:#ABB2BF;
                border:1px solid #3A3F4B; border-radius:4px;
                font-family:Consolas; font-size:10pt;
            }
        """)
        self._report_browser.setPlaceholderText(
            "Report will appear here after installation completes…"
        )
        layout.addWidget(self._report_browser)
        return page

    # ─── Navigation ────────────────────────────────────────────────────────

    def _navigate(self, key: str):
        for k, btn in self._nav_buttons.items():
            btn.setChecked(k == key)
        self._stack.setCurrentIndex(self._page_index.get(key, 0))

    # ─── Signal connections ─────────────────────────────────────────────────

    def _connect_signals(self):
        self._signals.state_changed.connect(self._on_state_changed)
        self._signals.progress.connect(self._on_progress)
        self._signals.output.connect(self._on_output)
        self._signals.complete.connect(self._on_complete)

    # ─── Live status polling ────────────────────────────────────────────────

    def _on_live_status(self, status: dict):
        """Called every 5 s with live system state — updates cards regardless of install state."""
        # WSL card
        if status.get("wsl"):
            self._set_card(self._card_wsl, "WSL 2 Active ✓", "#4EC94E")
        else:
            ver = status.get("wsl_version", 0)
            self._set_card(self._card_wsl,
                           f"WSL {ver} (need v2)" if ver else "Not detected",
                           "#F0A500" if ver else "#5C6370")

        # Docker card
        if status.get("docker"):
            ver = status.get("docker_version", "")
            self._set_card(self._card_docker,
                           f"Running ✓  v{ver}" if ver else "Running ✓", "#4EC94E")
        else:
            self._set_card(self._card_docker, "Not running", "#E05252")

        # HDFS card
        if status.get("hdfs"):
            self._set_card(self._card_hdfs, "Running ✓", "#4EC94E")
            self._open_ui_btn.setEnabled(True)
        else:
            # Don't flash red while install is in progress and hasn't reached HDFS yet
            if self._current_state in (
                InstallState.COMPLETE, InstallState.VERIFY_HDFS, InstallState.VERIFY_YARN
            ):
                self._set_card(self._card_hdfs, "Not running ✗", "#E05252")
            else:
                self._set_card(self._card_hdfs,
                               "Starting…" if self._install_running else "—",
                               "#F0A500" if self._install_running else "#5C6370")

        # YARN card
        if status.get("yarn"):
            self._set_card(self._card_yarn, "Running ✓", "#4EC94E")
        else:
            if self._current_state in (
                InstallState.COMPLETE, InstallState.VERIFY_YARN
            ):
                self._set_card(self._card_yarn, "Not running ✗", "#E05252")
            else:
                self._set_card(self._card_yarn,
                               "Starting…" if self._install_running else "—",
                               "#F0A500" if self._install_running else "#5C6370")

    # ─── Slot handlers ──────────────────────────────────────────────────────

    def _on_install_clicked(self):
        if self._worker and self._worker.isRunning():
            return

        self._orchestrator = Orchestrator()
        self._worker = OrchestratorWorker(self._orchestrator, self._signals)
        self._install_running = True

        self._install_btn.setEnabled(False)
        self._install_btn.setText("⟳  Installing…")
        self._pause_btn.setEnabled(True)
        self._retry_btn.setEnabled(False)
        self._log_view.clear()
        self._progress_view.start_timer()
        self._elapsed_timer.start()

        # Auto-navigate to Progress tab so user sees the steps
        self._navigate("progress")

        self._install_status_label.setVisible(True)
        self._install_status_label.setText("⟳ Installation starting…")

        self._worker.start()
        self._status_bar.showMessage("⟳ Installation running…")

    def _on_pause_clicked(self):
        if not self._orchestrator:
            return
        if self._pause_btn.text().startswith("⏸"):
            self._orchestrator.pause()
            self._pause_btn.setText("▶  Resume")
            self._status_bar.showMessage("⏸ Installation paused.")
        else:
            self._orchestrator.resume_run()
            self._pause_btn.setText("⏸  Pause")
            self._status_bar.showMessage("⟳ Installation resumed.")

    def _on_retry_clicked(self):
        if self._orchestrator:
            self._retry_btn.setEnabled(False)
            self._install_running = True
            self._install_btn.setText("⟳  Installing…")
            self._orchestrator.retry_failed_step()

    def _on_open_ui_clicked(self):
        webbrowser.open("http://localhost:9870")
        webbrowser.open("http://localhost:8088")

    def _on_export_report(self):
        if not self._orchestrator:
            return
        try:
            from diagnostics.report_generator import ReportGenerator
            gen = ReportGenerator(self._orchestrator)
            html_path, _ = gen.generate()
            if html_path:
                webbrowser.open(str(html_path))
                self._status_bar.showMessage(f"Report exported: {html_path}")
        except Exception as e:
            self._status_bar.showMessage(f"Report error: {e}")

    def _on_state_changed(self, state: str):
        self._current_state = state

        if self._orchestrator:
            summary = self._orchestrator.resume.get_summary()
            self._completed_steps = summary.get("completed_steps", [])
            self._failed_steps    = summary.get("failed_steps", [])

        # Update progress view step list
        self._progress_view.set_state(state, self._completed_steps, self._failed_steps)

        # Header badge
        color_map = {
            InstallState.COMPLETE:        "#4EC94E",
            InstallState.FAILED:          "#E05252",
            InstallState.REBOOT_REQUIRED: "#F0A500",
            InstallState.WAIT_FOR_REBOOT: "#F0A500",
        }
        color = color_map.get(state, "#61AFEF")
        label = state.replace("_", " ").title()
        self._header_state.setText(f"● {label}")
        self._header_state.setStyleSheet(f"color:{color}; font-size:12px;")

        # Overview status line
        self._install_status_label.setText(f"⟳ {label}")

        # Auto-show reboot dialog
        if state == InstallState.REBOOT_REQUIRED:
            self._show_reboot_dialog()

        # Buttons on failure
        if state == InstallState.FAILED:
            self._retry_btn.setEnabled(True)
            self._pause_btn.setEnabled(False)
            self._install_btn.setEnabled(True)
            self._install_btn.setText("▶  Install Hadoop")

    def _on_progress(self, percent: int, message: str):
        self._progress_view.set_progress(percent, message)
        step_label = message.replace("_", " ").title()
        self._status_bar.showMessage(f"[{percent}%] {step_label}")
        self._install_status_label.setText(f"[{percent}%] {step_label}")

    def _on_output(self, text: str):
        self._log_view.append_line(text)
        # Mirror last line in progress view command box
        stripped = text.strip()
        if stripped:
            self._progress_view.set_command(stripped)

    def _on_complete(self, success: bool, summary: dict):
        self._install_running = False
        self._progress_view.stop_timer()
        self._elapsed_timer.stop()
        self._install_btn.setEnabled(True)
        self._install_btn.setText("▶  Install Hadoop")
        self._pause_btn.setEnabled(False)

        # Reboot-required scenario
        if summary.get("reboot_required"):
            return  # dialog already shown by _on_state_changed

        if success:
            self._open_ui_btn.setEnabled(True)
            self._export_btn.setEnabled(True)
            self._install_status_label.setText("✓ Installation complete!")
            self._install_status_label.setStyleSheet(
                "color:#4EC94E; background:#1A1D23; border:1px solid #3A3F4B; "
                "border-radius:4px; padding:6px 10px;"
            )
            self._status_bar.showMessage("✓ Hadoop cluster is running!")
            self._generate_report(summary)
            self._navigate("overview")
            QMessageBox.information(
                self, "🎉 Installation Complete",
                "Hadoop cluster is up and running!\n\n"
                "  NameNode UI  →  http://localhost:9870\n"
                "  YARN UI      →  http://localhost:8088\n"
                "  History UI   →  http://localhost:8188\n\n"
                "Click 'Open Hadoop UI' to view the web interfaces.",
            )
        else:
            self._retry_btn.setEnabled(True)
            self._install_status_label.setText("✗ Installation failed — see Logs tab.")
            self._install_status_label.setStyleSheet(
                "color:#E05252; background:#1A1D23; border:1px solid #3A3F4B; "
                "border-radius:4px; padding:6px 10px;"
            )
            self._status_bar.showMessage("✗ Installation failed. Click 'Retry Failed' to continue.")

    def _tick_elapsed(self):
        if self._orchestrator:
            elapsed = self._orchestrator.get_elapsed()
            self._progress_view._update_elapsed()

    # ─── Reboot dialog ──────────────────────────────────────────────────────

    def _show_reboot_dialog(self):
        """Show a clear reboot instruction dialog."""
        msg = QMessageBox(self)
        msg.setWindowTitle("⚠ System Reboot Required")
        msg.setIcon(QMessageBox.Warning)
        msg.setText(
            "<b style='font-size:14px;'>A system reboot is required to complete setup.</b>"
        )
        msg.setInformativeText(
            "<p>Windows needs to restart to finish enabling <b>WSL 2</b> and <b>Hyper-V</b>.</p>"
            "<p><b>Steps after reboot:</b></p>"
            "<ol>"
            "<li>Save all your open work now.</li>"
            "<li>Click <b>Reboot Now</b> (or reboot manually from Start menu).</li>"
            "<li>After Windows restarts, <b>re-open Hadoop Doctor</b>.</li>"
            "<li>Click <b>'▶ Install Hadoop'</b> again — the installer will automatically "
            "resume from where it left off.</li>"
            "</ol>"
            "<p style='color:#F0A500;'>⚠ Do <b>not</b> skip the reboot — "
            "Docker will not start correctly without it.</p>"
        )
        msg.setStyleSheet("""
            QMessageBox {
                background-color: #282C34;
                color: #ABB2BF;
            }
            QMessageBox QLabel {
                color: #ABB2BF;
                font-size: 12px;
                min-width: 480px;
            }
            QPushButton {
                background: #2C313A;
                color: #ABB2BF;
                border: 1px solid #4B5263;
                border-radius: 6px;
                padding: 6px 20px;
                font-size: 12px;
                min-width: 120px;
            }
            QPushButton:hover { background: #3A3F4B; }
        """)

        reboot_btn  = msg.addButton("🔄 Reboot Now",  QMessageBox.AcceptRole)
        later_btn   = msg.addButton("⏰ Reboot Later", QMessageBox.RejectRole)
        msg.setDefaultButton(reboot_btn)
        msg.exec()

        if msg.clickedButton() == reboot_btn:
            # Schedule Windows reboot (30 s grace window)
            if self._orchestrator:
                self._orchestrator.windows.schedule_reboot(delay_seconds=30)
            self._status_bar.showMessage(
                "⚠ Rebooting in 30 seconds… Re-open Hadoop Doctor after restart to resume."
            )
        else:
            self._status_bar.showMessage(
                "⚠ Reboot when ready, then re-open Hadoop Doctor to resume installation."
            )

        # Update the overview status label with clear instructions
        self._install_status_label.setText(
            "⚠ Reboot required — after restart, re-open Hadoop Doctor and click 'Install Hadoop'"
        )
        self._install_status_label.setStyleSheet(
            "color:#F0A500; background:#1A1D23; border:1px solid #F0A500; "
            "border-radius:4px; padding:6px 10px; font-weight:bold;"
        )
        self._navigate("overview")

    # ─── Report ─────────────────────────────────────────────────────────────

    def _generate_report(self, summary: dict):
        try:
            from diagnostics.report_generator import ReportGenerator
            gen = ReportGenerator(self._orchestrator)
            html_content = gen.generate_html_content(summary)
            self._report_browser.setHtml(html_content)
        except Exception as e:
            self._report_browser.setPlainText(f"Report generation error: {e}")

    # ─── Cleanup ────────────────────────────────────────────────────────────

    def closeEvent(self, event):
        self._poller.stop()
        self._poller.wait(2000)
        if self._worker and self._worker.isRunning():
            if self._orchestrator:
                self._orchestrator.stop()
            self._worker.wait(3000)
        event.accept()

    # ─── Style helpers ──────────────────────────────────────────────────────

    def _apply_theme(self):
        self.setStyleSheet("""
            QMainWindow, QWidget {
                background-color: #282C34;
                color: #ABB2BF;
            }
            QScrollBar:vertical {
                background:#1E2127; width:8px; border-radius:4px;
            }
            QScrollBar::handle:vertical {
                background:#4B5263; border-radius:4px; min-height:20px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
        """)

    @staticmethod
    def _primary_btn_style():
        return """
            QPushButton {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #3A7BD5, stop:1 #00D2FF);
                color:white; border:none; border-radius:8px; font-weight:bold;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 #4A8BE5, stop:1 #10E2FF);
            }
            QPushButton:pressed { background:#2A6BC5; }
            QPushButton:disabled { background:#3A3F4B; color:#5C6370; }
        """

    @staticmethod
    def _secondary_btn_style():
        return """
            QPushButton {
                background:#2C313A; color:#ABB2BF;
                border:1px solid #4B5263; border-radius:8px;
            }
            QPushButton:hover { background:#3A3F4B; border-color:#61AFEF; }
            QPushButton:pressed { background:#4B5263; }
            QPushButton:disabled { color:#3A3F4B; border-color:#2C313A; }
        """

    @staticmethod
    def _nav_btn_style():
        return """
            QPushButton {
                text-align:left; padding:0 16px;
                background:transparent; color:#5C6370;
                border:none; font-size:12px;
            }
            QPushButton:hover { background:#2C313A; color:#ABB2BF; }
            QPushButton:checked {
                background:#2C313A; color:#61AFEF;
                border-left:3px solid #61AFEF;
            }
        """

    @staticmethod
    def _status_card(title: str, value: str, color: str):
        """Returns (container_widget, value_label)."""
        container = QFrame()
        container.setFixedSize(170, 72)
        container.setStyleSheet("""
            QFrame {
                background:#22262E;
                border:1px solid #3A3F4B;
                border-radius:8px;
            }
        """)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)

        title_lbl = QLabel(title)
        title_lbl.setStyleSheet("color:#5C6370; font-size:10px; font-weight:bold;")

        value_lbl = QLabel(value)
        value_lbl.setFont(QFont("Segoe UI", 11, QFont.Bold))
        value_lbl.setStyleSheet(f"color:{color};")
        value_lbl.setWordWrap(True)

        layout.addWidget(title_lbl)
        layout.addWidget(value_lbl)
        return container, value_lbl

    @staticmethod
    def _set_card(card_tuple, text: str, color: str):
        _, value_lbl = card_tuple
        value_lbl.setText(text)
        value_lbl.setStyleSheet(f"color:{color}; font-size:11px; font-weight:bold;")
