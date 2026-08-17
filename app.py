"""
Hadoop Doctor — Entry Point

One-click Hadoop installation tool using WSL 2 and Docker Desktop.
Launches the PySide6 GUI or optionally runs headless via CLI.
"""

import argparse
import logging
import os
import sys
from pathlib import Path

# ─── Path setup ───────────────────────────────────────────────────────────────
APP_DIR = Path(__file__).parent.resolve()
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

# ─── Runtime paths (writable even when frozen) ────────────────────────────────
from app_paths import LOGS_DIR, REPORTS_DIR, runtime_path

# ─── Logging setup ────────────────────────────────────────────────────────────
from datetime import datetime
LOG_FILE = LOGS_DIR / f"install-{datetime.now().strftime('%Y%m%d-%H%M%S')}.log"

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("hadoop-doctor")


def run_gui():
    """Launch the PySide6 GUI."""
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print("ERROR: PySide6 is not installed. Run: pip install PySide6")
        sys.exit(1)

    # Enable High DPI scaling
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Hadoop Doctor")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("HadoopDoctor")

    # Apply base palette
    _apply_dark_palette(app)

    from ui.main_window import MainWindow
    window = MainWindow()
    window.show()

    # Check if we're resuming after reboot
    _check_post_reboot_resume(window)

    sys.exit(app.exec())


def run_headless():
    """Run installation headless (CLI mode) — for automation/scripting."""
    from core.orchestrator import Orchestrator
    try:
        from rich.console import Console
        from rich.progress import Progress, SpinnerColumn, TextColumn
        _rich = True
    except ImportError:
        _rich = False

    def _print(text):
        print(text)

    if _rich:
        console = Console()
        def _print(text): console.print(text)

    _print("[bold yellow]🐘 Hadoop Doctor — Headless Mode[/bold yellow]" if _rich else "🐘 Hadoop Doctor — Headless Mode")
    _print(f"Log file: {LOG_FILE}\n")

    def on_output(text: str):
        console.print(text)

    def on_state(state: str):
        console.print(f"\n[bold cyan]→ State: {state}[/bold cyan]")

    def on_progress(pct: int, msg: str):
        console.print(f"  [{pct:3d}%] {msg}")

    def on_complete(success: bool, summary: dict):
        if success:
            console.print("\n[bold green]✓ Installation COMPLETE![/bold green]")
            console.print("  NameNode UI  → http://localhost:9870")
            console.print("  YARN UI      → http://localhost:8088")
        else:
            console.print("\n[bold red]✗ Installation FAILED[/bold red]")
            for err in summary.get("errors", []):
                console.print(f"  ✗ {err.get('state')}: {err.get('error', '')}")

    orchestrator = Orchestrator(
        on_state_change=on_state,
        on_progress=on_progress,
        on_output=on_output,
        on_complete=on_complete,
    )
    orchestrator.start()


def _check_post_reboot_resume(window):
    """Detect post-reboot scenario and auto-resume."""
    from core.resume_manager import InstallState, ResumeManager
    resume = ResumeManager()
    if resume.load():
        state = resume.current_state
        if state in (InstallState.WAIT_FOR_REBOOT, InstallState.CHECK_DOCKER):
            logger.info("Post-reboot resume detected — auto-starting installation.")
            from PySide6.QtCore import QTimer
            QTimer.singleShot(2000, window._on_install_clicked)


def _apply_dark_palette(app):
    """Apply a dark color palette to the entire application."""
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtCore import Qt

    palette = QPalette()
    palette.setColor(QPalette.Window,          QColor("#282C34"))
    palette.setColor(QPalette.WindowText,      QColor("#ABB2BF"))
    palette.setColor(QPalette.Base,            QColor("#1A1D23"))
    palette.setColor(QPalette.AlternateBase,   QColor("#22262E"))
    palette.setColor(QPalette.ToolTipBase,     QColor("#1E2127"))
    palette.setColor(QPalette.ToolTipText,     QColor("#ABB2BF"))
    palette.setColor(QPalette.Text,            QColor("#ABB2BF"))
    palette.setColor(QPalette.Button,          QColor("#2C313A"))
    palette.setColor(QPalette.ButtonText,      QColor("#ABB2BF"))
    palette.setColor(QPalette.BrightText,      QColor("#FFFFFF"))
    palette.setColor(QPalette.Highlight,       QColor("#3A7BD5"))
    palette.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(QPalette.Link,            QColor("#61AFEF"))
    app.setPalette(palette)


# ─── CLI argument parsing ─────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Hadoop Doctor — Automated Hadoop on Docker/WSL2 installer",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python app.py             # Launch GUI (default)
  python app.py --headless  # Run headless installation
  python app.py --reset     # Reset installation state and start fresh
  python app.py --verify    # Run verification checks only
  python app.py --report    # Generate report from last run
        """,
    )
    parser.add_argument(
        "--headless", action="store_true",
        help="Run in headless (no GUI) mode",
    )
    parser.add_argument(
        "--reset", action="store_true",
        help="Reset installation state (start fresh)",
    )
    parser.add_argument(
        "--verify", action="store_true",
        help="Run verification checks only (no installation)",
    )
    parser.add_argument(
        "--report", action="store_true",
        help="Generate report from last run",
    )
    parser.add_argument(
        "--log-level", default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log level",
    )

    args = parser.parse_args()

    # Adjust log level
    logging.getLogger().setLevel(getattr(logging, args.log_level))

    if args.reset:
        from core.resume_manager import ResumeManager
        rm = ResumeManager()
        rm.reset()
        print("Installation state reset.")
        return

    if args.verify:
        _run_verify()
        return

    if args.report:
        _run_report()
        return

    if args.headless:
        run_headless()
    else:
        run_gui()


def _run_verify():
    """Run standalone verification and print results."""
    from core.command_runner import CommandRunner
    from core.docker_manager import DockerManager
    from core.health_checker import HealthChecker
    from core.verifier import Verifier
    from core.windows_manager import WindowsManager
    from core.wsl_manager import WSLManager

    runner = CommandRunner(output_callback=print)
    windows = WindowsManager(runner)
    wsl = WSLManager(runner)
    docker = DockerManager(runner)
    health = HealthChecker(docker_manager=docker)
    verifier = Verifier(runner, windows, wsl, docker, health)

    print("Running verification checks...")
    report = verifier.run_all()
    print()
    for result in report.results:
        print(result)
    print()
    print(report.summary())


def _run_report():
    """Generate report from last run state."""
    from core.orchestrator import Orchestrator
    from diagnostics.report_generator import ReportGenerator
    from app_paths import runtime_path

    orch = Orchestrator()
    orch.resume.load()
    gen = ReportGenerator(orch)
    html_path, pdf_path = gen.generate()
    if html_path:
        print(f"Report: {html_path}")
        import webbrowser
        webbrowser.open(str(html_path))
    else:
        print("No report data available.")


if __name__ == "__main__":
    main()
