"""
runtime_hook.py — executed by PyInstaller at app startup (before any imports).

Sets the Qt plugin path so PySide6 finds qwindows.dll on machines that
don't have Qt installed system-wide.
"""
import os
import sys

if getattr(sys, "frozen", False):
    # _MEIPASS = the folder where PyInstaller extracted everything
    base = sys._MEIPASS
    qt_plugin_path = os.path.join(base, "PySide6", "plugins")
    if os.path.isdir(qt_plugin_path):
        os.environ["QT_PLUGIN_PATH"] = qt_plugin_path
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = os.path.join(
            qt_plugin_path, "platforms"
        )

    # Make sure our project root is importable
    if base not in sys.path:
        sys.path.insert(0, base)
