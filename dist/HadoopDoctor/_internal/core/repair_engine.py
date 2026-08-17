"""
Repair Engine - Self-healing rules that automatically diagnose and fix
common installation problems.
"""

import logging
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from core.command_runner import CommandResult, CommandRunner

logger = logging.getLogger(__name__)


@dataclass
class RepairAction:
    name: str
    description: str
    applies_to: str          # error pattern / context keyword
    confidence: float        # 0.0 - 1.0
    auto_apply: bool = True  # if False, only suggest
    action: Optional[Callable] = None

    def execute(self) -> Tuple[bool, str]:
        if self.action:
            try:
                result = self.action()
                if isinstance(result, CommandResult):
                    return result.success, result.stderr or result.stdout
                return bool(result), ""
            except Exception as e:
                return False, str(e)
        return False, "No action defined"


class RepairEngine:
    """
    Applies automatic repairs for known failure patterns.
    Implements exponential backoff for retried operations.
    """

    BASE_BACKOFF = 2
    MAX_BACKOFF = 60

    def __init__(
        self,
        runner: CommandRunner,
        wsl_manager=None,
        docker_manager=None,
        windows_manager=None,
        yaml_generator=None,
        output_callback: Optional[Callable[[str], None]] = None,
    ):
        self.runner = runner
        self.wsl = wsl_manager
        self.docker = docker_manager
        self.windows = windows_manager
        self.yaml_gen = yaml_generator
        self._emit = output_callback or (lambda m: logger.info(m))
        self.repairs_log: List[Dict] = []

    def _record(self, name: str, success: bool, details: str = ""):
        self.repairs_log.append({
            "repair": name,
            "success": success,
            "details": details,
            "time": time.strftime("%Y-%m-%d %Human:%M:%S"),
        })

    # ─── WSL Repairs ──────────────────────────────────────────────────────────

    def fix_wsl_not_installed(self) -> bool:
        """Install WSL if missing."""
        self._emit("🔧 Repair: Installing WSL...")
        if not self.wsl:
            return False
        result = self.wsl.install_wsl()
        success = result.success
        self._record("install_wsl", success, result.stderr)
        return success

    def fix_wsl_wrong_version(self) -> bool:
        """Set WSL default version to 2."""
        self._emit("🔧 Repair: Setting WSL default to version 2...")
        if not self.wsl:
            return False
        result = self.wsl.set_default_version_2()
        success = result.success
        self._record("set_wsl_version_2", success)
        return success

    def fix_wsl_update(self) -> bool:
        """Update WSL kernel."""
        self._emit("🔧 Repair: Updating WSL kernel...")
        if not self.wsl:
            return False
        result = self.wsl.update_wsl()
        success = result.success
        self._record("update_wsl", success)
        return success

    # ─── Docker Repairs ───────────────────────────────────────────────────────

    def fix_docker_not_running(self, max_wait: int = 180) -> bool:
        """Start Docker Desktop and wait for daemon."""
        self._emit("🔧 Repair: Starting Docker Desktop...")
        if not self.docker:
            return False
        success = self.docker.start_docker_desktop()
        self._record("start_docker", success)
        return success

    def fix_container_exited(self, container_name: str) -> bool:
        """Inspect exit reason and restart an exited container."""
        self._emit(f"🔧 Repair: Fixing exited container {container_name}...")
        if not self.docker:
            return False

        # Inspect exit info
        reason = self.docker.get_container_exit_reason(container_name)
        logs = self.docker.get_container_logs(container_name, tail=30)
        self._emit(f"  Exit info: {reason}")

        # OOM? Suggest but don't auto-kill unrelated processes
        if reason and "OOMKilled=true" in reason:
            self._emit("  ⚠ Container was OOM-killed. Consider increasing Docker memory limit.")
            self._record("oom_detected", False, container_name)
            return False

        result = self.docker.restart_container(container_name)
        success = result.success
        self._record("restart_container", success, container_name)
        return success

    def fix_image_pull_failure(self, image: str) -> bool:
        """Retry image pull with exponential backoff."""
        self._emit(f"🔧 Repair: Retrying image pull for {image}...")
        if not self.docker:
            return False
        result = self.docker.pull_image(image, retries=3)
        success = result.success
        self._record("pull_image", success, image)
        return success

    def fix_port_conflict(self, port: int) -> bool:
        """Identify and free a conflicting port."""
        self._emit(f"🔧 Repair: Freeing port {port}...")
        if not self.windows:
            return False
        freed = self.windows.free_port(port)
        self._record("free_port", freed, str(port))
        return freed

    # ─── Compose Repairs ──────────────────────────────────────────────────────

    def fix_invalid_compose(self) -> bool:
        """Regenerate docker-compose.yml from template."""
        self._emit("🔧 Repair: Regenerating docker-compose.yml...")
        if not self.yaml_gen:
            return False
        valid, msg = self.yaml_gen.validate_and_regenerate_if_needed()
        self._record("regenerate_compose", valid, msg)
        return valid

    # ─── Hypervisor Repairs ───────────────────────────────────────────────────

    def fix_hypervisor_disabled(self) -> bool:
        """Set hypervisor to auto-launch."""
        self._emit("🔧 Repair: Enabling hypervisor autostart (bcdedit)...")
        if not self.windows:
            return False
        result = self.windows.set_hypervisor_autostart()
        success = result.success
        self._record("enable_hypervisor", success)
        return success

    def fix_hyperv_disabled(self) -> bool:
        """Enable Hyper-V feature."""
        self._emit("🔧 Repair: Enabling Hyper-V feature...")
        if not self.windows:
            return False
        result = self.windows.enable_hyperv()
        success = result.success
        self._record("enable_hyperv", success)
        return success

    # ─── AI Error Analyzer ────────────────────────────────────────────────────

    def analyze_error(
        self,
        command: str,
        stderr: str,
        stdout: str,
        context: str = "",
        container_logs: str = "",
    ) -> Dict:
        """
        Analyze an unknown error and produce:
        - probable_cause
        - confidence (0-1)
        - recommended_fix
        - auto_repair_attempted (bool)
        """
        combined = (stderr + stdout + container_logs).lower()
        analysis = {
            "command": command,
            "context": context,
            "probable_cause": "Unknown error",
            "confidence": 0.3,
            "recommended_fix": "Check logs and retry manually.",
            "auto_repair_attempted": False,
            "auto_repair_success": False,
        }

        # Rule-based pattern matching
        rules = [
            {
                "patterns": ["wsl is not installed", "wsl not found", "windows subsystem for linux"],
                "cause": "WSL is not installed",
                "confidence": 0.95,
                "fix": "Run: wsl --install",
                "repair": self.fix_wsl_not_installed,
            },
            {
                "patterns": ["please enable the virtual machine platform", "wsl 2 requires an update"],
                "cause": "WSL 2 kernel not installed or outdated",
                "confidence": 0.9,
                "fix": "Run: wsl --update",
                "repair": self.fix_wsl_update,
            },
            {
                "patterns": ["error during connect", "docker daemon", "cannot connect to the docker daemon"],
                "cause": "Docker daemon is not running",
                "confidence": 0.95,
                "fix": "Start Docker Desktop and wait for daemon to initialize.",
                "repair": self.fix_docker_not_running,
            },
            {
                "patterns": ["port is already allocated", "address already in use", "bind: address already in use"],
                "cause": "Required port is occupied by another process",
                "confidence": 0.9,
                "fix": "Identify and stop the conflicting process on the reported port.",
                "repair": None,  # port number needs parsing
            },
            {
                "patterns": ["pull access denied", "manifest unknown", "repository does not exist"],
                "cause": "Docker image not found or pull failed",
                "confidence": 0.85,
                "fix": "Retry pulling the image. Check image name and internet connectivity.",
                "repair": None,
            },
            {
                "patterns": ["out of memory", "oomkilled", "memory limit"],
                "cause": "Container ran out of memory",
                "confidence": 0.9,
                "fix": "Increase Docker Desktop memory limit (Settings → Resources → Memory).",
                "repair": None,
            },
            {
                "patterns": ["yaml", "invalid", "mapping values are not allowed"],
                "cause": "docker-compose.yml is malformed",
                "confidence": 0.9,
                "fix": "Regenerate docker-compose.yml from template.",
                "repair": self.fix_invalid_compose,
            },
            {
                "patterns": ["hyper-v", "hypervisor", "virtualization"],
                "cause": "Hyper-V or virtualization not enabled",
                "confidence": 0.85,
                "fix": "Enable Hyper-V in Windows Features and ensure virtualization is enabled in BIOS.",
                "repair": self.fix_hyperv_disabled,
            },
            {
                "patterns": ["no space left on device", "disk full"],
                "cause": "Insufficient disk space",
                "confidence": 0.95,
                "fix": "Free up disk space (Docker images require ~5GB).",
                "repair": None,
            },
            {
                "patterns": ["network", "dns", "name or service not known", "getaddrinfo"],
                "cause": "Network or DNS issue",
                "confidence": 0.8,
                "fix": "Check internet connectivity and DNS resolution.",
                "repair": None,
            },
        ]

        for rule in rules:
            if any(p in combined for p in rule["patterns"]):
                analysis["probable_cause"] = rule["cause"]
                analysis["confidence"] = rule["confidence"]
                analysis["recommended_fix"] = rule["fix"]
                if rule.get("repair") and rule.get("repair") is not None:
                    self._emit(f"  🤖 AI: {rule['cause']} — attempting auto-repair...")
                    analysis["auto_repair_attempted"] = True
                    try:
                        success = rule["repair"]()
                        analysis["auto_repair_success"] = success
                    except Exception as e:
                        analysis["auto_repair_success"] = False
                        analysis["repair_error"] = str(e)
                break

        return analysis

    def get_repairs_log(self) -> List[Dict]:
        return self.repairs_log
