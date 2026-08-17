"""
app_paths.py — Centralised resource-path resolution.

When the app is bundled by PyInstaller (--onefile or --onedir),
sys._MEIPASS points to the extracted temp directory that contains
all bundled data files.  When running from source, we use the real
directory tree next to this file.

Usage anywhere in the project:
    from app_paths import resource_path, BASE_DIR, TEMPLATES_DIR
"""

import sys
from pathlib import Path


def _bundle_base() -> Path:
    """Return the base directory for bundled or source assets."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        # PyInstaller extracts files here at runtime
        return Path(sys._MEIPASS)
    # Running from source
    return Path(__file__).parent.resolve()


BASE_DIR      = _bundle_base()
TEMPLATES_DIR = BASE_DIR / "templates"

# Runtime-writable directories live next to the .exe (or the script)
# so we can always write logs / reports even after bundling.
if getattr(sys, "frozen", False):
    _RUNTIME_BASE = Path(sys.executable).parent
else:
    _RUNTIME_BASE = Path(__file__).parent.resolve()

LOGS_DIR    = _RUNTIME_BASE / "logs"
REPORTS_DIR = _RUNTIME_BASE / "reports"

# Ensure writable dirs exist at import time
LOGS_DIR.mkdir(exist_ok=True)
REPORTS_DIR.mkdir(exist_ok=True)


def resource_path(relative: str) -> Path:
    """
    Return the absolute path to a bundled resource file.

    Args:
        relative: path relative to the project root, e.g. "templates/docker-compose.yml"
    """
    return BASE_DIR / relative


def runtime_path(relative: str) -> Path:
    """
    Return a path inside the runtime (writable) directory — safe for logs,
    reports, and state files even when frozen.
    """
    return _RUNTIME_BASE / relative
