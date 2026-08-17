"""
Verifier - Comprehensive pre/post installation verification.
Checks WSL, Docker, containers, ports, and Hadoop APIs.
"""

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from core.command_runner import CommandRunner
from core.docker_manager import DockerManager
from core.health_checker import HealthChecker
from core.windows_manager import WindowsManager
from core.wsl_manager import WSLManager

logger = logging.getLogger(__name__)


@dataclass
class VerificationResult:
    category: str
    name: str
    passed: bool
    details: str = ""
    severity: str = "error"  # error | warning | info

    @property
    def icon(self):
        if self.passed:
            return "✓"
        return "⚠" if self.severity == "warning" else "✗"

    def __str__(self):
        return f"{self.icon} [{self.category}] {self.name}: {self.details}"


@dataclass
class VerificationReport:
    results: List[VerificationResult] = field(default_factory=list)

    @property
    def all_passed(self) -> bool:
        return all(r.passed or r.severity == "warning" for r in self.results)

    @property
    def errors(self):
        return [r for r in self.results if not r.passed and r.severity == "error"]

    @property
    def warnings(self):
        return [r for r in self.results if not r.passed and r.severity == "warning"]

    def summary(self) -> str:
        passed = sum(1 for r in self.results if r.passed)
        total = len(self.results)
        errors = len(self.errors)
        warns = len(self.warnings)
        return f"{passed}/{total} checks passed | {errors} errors | {warns} warnings"


class Verifier:
    """
    Runs structured verification checks across all subsystems.
    """

    def __init__(
        self,
        runner: CommandRunner,
        windows: WindowsManager,
        wsl: WSLManager,
        docker: DockerManager,
        health: HealthChecker,
    ):
        self.runner = runner
        self.windows = windows
        self.wsl = wsl
        self.docker = docker
        self.health = health

    def run_all(self) -> VerificationReport:
        report = VerificationReport()
        report.results.extend(self.verify_system())
        report.results.extend(self.verify_wsl())
        report.results.extend(self.verify_docker())
        report.results.extend(self.verify_ports())
        report.results.extend(self.verify_containers())
        report.results.extend(self.verify_hadoop())
        return report

    # ─── System checks ────────────────────────────────────────────────────────

    def verify_system(self) -> List[VerificationResult]:
        results = []

        # Windows version
        compatible = self.windows.is_windows_10_or_later()
        win_info = self.windows.get_windows_version()
        caption = win_info.get("caption", platform.version())
        results.append(VerificationResult(
            "System", "Windows Version", compatible,
            caption,
            severity="error" if not compatible else "info",
        ))

        # Admin
        is_admin = self.windows.is_admin()
        results.append(VerificationResult(
            "System", "Administrator", is_admin,
            "Running as admin" if is_admin else "Not elevated",
            severity="warning",
        ))

        # RAM
        ram = self.windows.get_total_ram_gb()
        ok = ram >= 4
        results.append(VerificationResult(
            "System", "RAM", ok, f"{ram}GB (4GB+ required)",
            severity="warning" if not ok else "info",
        ))

        # Disk
        disk = self.windows.get_free_disk_gb()
        ok_disk = disk >= 10
        results.append(VerificationResult(
            "System", "Free Disk", ok_disk, f"{disk}GB free (10GB+ recommended)",
            severity="warning" if not ok_disk else "info",
        ))

        # Internet
        internet = self.windows.check_internet()
        results.append(VerificationResult(
            "System", "Internet Connectivity", internet,
            "Reachable" if internet else "Unreachable",
        ))

        # Virtualization
        virt = self.windows.is_virtualization_enabled()
        results.append(VerificationResult(
            "System", "CPU Virtualization", virt,
            "Enabled" if virt else "Disabled in BIOS",
            severity="warning",
        ))

        # Hyper-V
        hyperv = self.windows.is_hyperv_enabled()
        results.append(VerificationResult(
            "System", "Hyper-V", hyperv,
            "Enabled" if hyperv else "Not enabled",
            severity="warning",
        ))

        return results

    # ─── WSL checks ───────────────────────────────────────────────────────────

    def verify_wsl(self) -> List[VerificationResult]:
        results = []
        status = self.wsl.get_full_status()

        results.append(VerificationResult(
            "WSL", "Installed", status["installed"],
            "wsl.exe found" if status["installed"] else "Not installed",
        ))

        if status["installed"]:
            is_v2 = status["is_wsl2"]
            results.append(VerificationResult(
                "WSL", "Version 2", is_v2,
                f"Default version: {status['default_version']}",
                severity="warning" if not is_v2 else "info",
            ))

            results.append(VerificationResult(
                "WSL", "Distribution Installed", status["has_distributions"],
                f"{len(status['distributions'])} distribution(s)",
                severity="warning",
            ))

            if status["has_distributions"]:
                works = self.wsl.run_test_command()
                results.append(VerificationResult(
                    "WSL", "Functional", works,
                    "echo test passed" if works else "WSL command failed",
                ))

        return results

    # ─── Docker checks ────────────────────────────────────────────────────────

    def verify_docker(self) -> List[VerificationResult]:
        results = []

        installed = self.docker.is_docker_installed()
        results.append(VerificationResult(
            "Docker", "Installed", installed,
            "Docker Desktop found" if installed else "Not found",
        ))

        if installed:
            running = self.docker.is_docker_running()
            results.append(VerificationResult(
                "Docker", "Daemon Running", running,
                "Daemon responding" if running else "Not running",
            ))

            if running:
                version = self.docker.get_docker_version()
                results.append(VerificationResult(
                    "Docker", "Version", bool(version),
                    version or "Unknown",
                    severity="info",
                ))

                info = self.docker.get_docker_system_info()
                results.append(VerificationResult(
                    "Docker", "System Info", info["running"],
                    f"CPUs: {info.get('ncpu', '?')}, Mem: {info.get('mem_total', '?')}",
                    severity="info",
                ))

        return results

    # ─── Port checks ──────────────────────────────────────────────────────────

    def verify_ports(self) -> List[VerificationResult]:
        results = []
        port_status = self.windows.check_ports()

        for port, pid in port_status.items():
            free = pid is None
            results.append(VerificationResult(
                "Ports", f"Port {port}", free,
                "Free" if free else f"Occupied by PID {pid}",
                severity="warning" if not free else "info",
            ))

        return results

    # ─── Container checks ─────────────────────────────────────────────────────

    def verify_containers(self) -> List[VerificationResult]:
        results = []
        if not self.docker.is_docker_running():
            results.append(VerificationResult(
                "Containers", "Docker Running", False,
                "Docker daemon not available",
            ))
            return results

        container_status = self.docker.verify_hadoop_containers()
        for name, running in container_status.items():
            results.append(VerificationResult(
                "Containers", name.title(), running,
                "Running" if running else "Not running / exited",
            ))

        return results

    # ─── Hadoop checks ────────────────────────────────────────────────────────

    def verify_hadoop(self) -> List[VerificationResult]:
        results = []
        cluster = self.health.get_cluster_status()
        endpoints = cluster.get("endpoints", {})

        for name, data in endpoints.items():
            ok = data.get("ok", False)
            code = data.get("status_code", 0)
            ms = data.get("response_ms", 0)
            results.append(VerificationResult(
                "Hadoop", name.replace("_", " ").title(), ok,
                f"HTTP {code} in {ms:.0f}ms" if ok else data.get("error", "unreachable"),
            ))

        return results


# needed for system check
import platform
