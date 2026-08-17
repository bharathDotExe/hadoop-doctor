"""
Resume Manager - Persists installation state to JSON so the installer
can automatically resume after a Windows reboot.
"""

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Use runtime_path so the state file sits next to the .exe when frozen
try:
    from app_paths import runtime_path
    STATE_FILE = runtime_path("hadoop-doctor-state.json")
except ImportError:
    STATE_FILE = Path("hadoop-doctor-state.json")

REGISTRY_KEY = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
RESUME_VALUE = "HadoopDoctorResume"


class InstallState:
    """All persistent installer states (state machine nodes)."""
    NOT_STARTED       = "NOT_STARTED"
    PRECHECK          = "PRECHECK"
    INSTALL_WSL       = "INSTALL_WSL"
    UPDATE_WSL        = "UPDATE_WSL"
    CONFIGURE_WSL2    = "CONFIGURE_WSL2"
    ENABLE_HYPERV     = "ENABLE_HYPERV"
    REBOOT_REQUIRED   = "REBOOT_REQUIRED"
    WAIT_FOR_REBOOT   = "WAIT_FOR_REBOOT"
    CHECK_DOCKER      = "CHECK_DOCKER"
    START_DOCKER      = "START_DOCKER"
    CREATE_DIRECTORY  = "CREATE_DIRECTORY"
    GENERATE_COMPOSE  = "GENERATE_COMPOSE"
    VALIDATE_COMPOSE  = "VALIDATE_COMPOSE"
    START_CLUSTER     = "START_CLUSTER"
    VERIFY_CONTAINERS = "VERIFY_CONTAINERS"
    VERIFY_HDFS       = "VERIFY_HDFS"
    VERIFY_YARN       = "VERIFY_YARN"
    COMPLETE          = "COMPLETE"
    FAILED            = "FAILED"

    # Ordered list for progress calculation
    ORDERED = [
        NOT_STARTED, PRECHECK, INSTALL_WSL, UPDATE_WSL,
        CONFIGURE_WSL2, ENABLE_HYPERV, REBOOT_REQUIRED,
        WAIT_FOR_REBOOT, CHECK_DOCKER, START_DOCKER,
        CREATE_DIRECTORY, GENERATE_COMPOSE, VALIDATE_COMPOSE,
        START_CLUSTER, VERIFY_CONTAINERS, VERIFY_HDFS,
        VERIFY_YARN, COMPLETE,
    ]

    @classmethod
    def progress_percent(cls, state: str) -> int:
        try:
            idx = cls.ORDERED.index(state)
            return int((idx / (len(cls.ORDERED) - 1)) * 100)
        except ValueError:
            return 0


class ResumeManager:
    """
    Handles persistence of installer state so installation can resume
    after system reboot or application restart.
    """

    def __init__(self, state_file: Path = STATE_FILE):
        self.state_file = state_file
        self._state: Dict[str, Any] = self._default_state()

    def _default_state(self) -> Dict[str, Any]:
        return {
            "current_state": InstallState.NOT_STARTED,
            "previous_state": None,
            "started_at": None,
            "last_updated": None,
            "completed_steps": [],
            "failed_steps": [],
            "repairs_applied": [],
            "reboot_pending": False,
            "reboot_reason": None,
            "metadata": {},
            "errors": [],
        }

    def load(self) -> bool:
        """Load state from disk. Returns True if existing state was found."""
        if not self.state_file.exists():
            logger.info("No existing state file found — starting fresh.")
            return False
        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            self._state.update(loaded)
            logger.info(
                f"Resumed from state: {self._state['current_state']} "
                f"(last updated: {self._state.get('last_updated', 'unknown')})"
            )
            return True
        except (json.JSONDecodeError, OSError) as e:
            logger.warning(f"Could not load state file: {e}. Starting fresh.")
            self._state = self._default_state()
            return False

    def save(self):
        """Persist current state to disk."""
        self._state["last_updated"] = datetime.now().isoformat()
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(self._state, f, indent=2, default=str)
        except OSError as e:
            logger.error(f"Failed to save state: {e}")

    def reset(self):
        """Clear all state and start fresh."""
        self._state = self._default_state()
        if self.state_file.exists():
            self.state_file.unlink()
        self.remove_autostart()
        logger.info("State reset.")

    # ─── State accessors ───────────────────────────────────────────────────────

    @property
    def current_state(self) -> str:
        return self._state["current_state"]

    @current_state.setter
    def current_state(self, value: str):
        self._state["previous_state"] = self._state["current_state"]
        self._state["current_state"] = value
        self.save()

    def transition_to(self, new_state: str, metadata: Optional[Dict] = None):
        """Transition the state machine to a new state."""
        old = self._state["current_state"]
        logger.info(f"State: {old} → {new_state}")
        if old not in self._state["completed_steps"] and old != InstallState.NOT_STARTED:
            self._state["completed_steps"].append(old)
        self._state["current_state"] = new_state
        if self._state["started_at"] is None:
            self._state["started_at"] = datetime.now().isoformat()
        if metadata:
            self._state["metadata"].update(metadata)
        self.save()

    def mark_failed(self, state: str, error: str):
        """Record a step as failed with the error message."""
        if state not in self._state["failed_steps"]:
            self._state["failed_steps"].append(state)
        self._state["errors"].append({"state": state, "error": error, "time": datetime.now().isoformat()})
        self._state["current_state"] = InstallState.FAILED
        self.save()

    def record_repair(self, description: str):
        self._state["repairs_applied"].append({
            "description": description,
            "time": datetime.now().isoformat(),
        })
        self.save()

    def set_reboot_pending(self, reason: str):
        self._state["reboot_pending"] = True
        self._state["reboot_reason"] = reason
        self.save()

    def clear_reboot_pending(self):
        self._state["reboot_pending"] = False
        self._state["reboot_reason"] = None
        self.save()

    @property
    def reboot_pending(self) -> bool:
        return self._state.get("reboot_pending", False)

    def get_metadata(self, key: str, default=None):
        return self._state["metadata"].get(key, default)

    def set_metadata(self, key: str, value: Any):
        self._state["metadata"][key] = value
        self.save()

    def get_errors(self):
        return self._state.get("errors", [])

    def get_repairs(self):
        return self._state.get("repairs_applied", [])

    def get_completed_steps(self):
        return self._state.get("completed_steps", [])

    def get_summary(self) -> Dict[str, Any]:
        return {
            "current_state": self.current_state,
            "started_at": self._state.get("started_at"),
            "last_updated": self._state.get("last_updated"),
            "completed_steps": self.get_completed_steps(),
            "failed_steps": self._state.get("failed_steps", []),
            "repairs_applied": self.get_repairs(),
            "reboot_pending": self.reboot_pending,
            "progress_percent": InstallState.progress_percent(self.current_state),
        }

    # ─── Auto-start (resume after reboot) ─────────────────────────────────────

    def register_autostart(self, executable_path: str):
        """Add the application to Windows startup registry for post-reboot resume."""
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE,
            )
            winreg.SetValueEx(key, RESUME_VALUE, 0, winreg.REG_SZ, executable_path)
            winreg.CloseKey(key)
            logger.info(f"Registered autostart: {executable_path}")
        except Exception as e:
            logger.warning(f"Could not register autostart: {e}")

    def remove_autostart(self):
        """Remove autostart registry entry."""
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE,
            )
            try:
                winreg.DeleteValue(key, RESUME_VALUE)
                logger.info("Removed autostart registry entry.")
            except FileNotFoundError:
                pass
            winreg.CloseKey(key)
        except Exception as e:
            logger.debug(f"Could not remove autostart: {e}")

    def is_post_reboot_resume(self) -> bool:
        """Return True if we're resuming after a reboot was requested."""
        return (
            self._state.get("reboot_pending") is False
            and self._state.get("previous_state") in (
                InstallState.REBOOT_REQUIRED,
                InstallState.WAIT_FOR_REBOOT,
            )
        ) or (
            self.current_state in (
                InstallState.WAIT_FOR_REBOOT,
                InstallState.CHECK_DOCKER,
            )
            and self._state.get("reboot_reason") is not None
        )
