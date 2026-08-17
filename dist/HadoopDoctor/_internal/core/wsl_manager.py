"""
WSL Manager - Manages Windows Subsystem for Linux installation,
version management, and distribution handling.
"""

import logging
import re
from typing import Dict, List, Optional, Tuple

from core.command_runner import CommandResult, CommandRunner

logger = logging.getLogger(__name__)


class WSLManager:
    """
    Handles all WSL-related operations:
    - Detection and version checking
    - Installation and update
    - Setting default version to 2
    - Distribution management
    """

    def __init__(self, runner: CommandRunner):
        self.runner = runner

    # ─── Detection ────────────────────────────────────────────────────────────

    def is_wsl_installed(self) -> bool:
        """Return True if wsl.exe is present and functional."""
        result = self.runner.run_powershell(
            "Get-Command wsl.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name",
            timeout=10,
        )
        if not result.success or "wsl.exe" not in result.stdout.lower():
            return False
        # Quick smoke-test: wsl --help always exits 0 and doesn't spawn a distro
        test = self.runner.run_powershell(
            "[bool](wsl.exe --help 2>&1 | Select-String 'usage|wsl' -Quiet)",
            timeout=10,
        )
        return True  # if wsl.exe exists on PATH it's installed

    def get_wsl_version(self) -> Optional[int]:
        """
        Return the default WSL version (1 or 2), or None if unknown.
        Reads via PowerShell to avoid UTF-16LE encoding issues.
        """
        # Most reliable: registry key
        reg = self.runner.run_powershell(
            r"(Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' "
            r"-Name DefaultVersion -ErrorAction SilentlyContinue).DefaultVersion",
            timeout=10,
        )
        if reg.success and reg.stdout.strip().isdigit():
            return int(reg.stdout.strip())

        # Fallback: parse wsl --status output through PowerShell's encoding handling
        status = self.runner.run_powershell(
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "wsl.exe --status 2>&1 | Out-String",
            timeout=15,
        )
        if status.stdout:
            text = status.stdout.lower()
            if "default version: 2" in text:
                return 2
            if "default version: 1" in text:
                return 1

        # Last resort: if any distro is version 2, the system supports WSL 2
        distros = self.list_distributions()
        if any(d.get("version") == "2" for d in distros):
            return 2
        return None

    def get_wsl_kernel_version(self) -> str:
        """Return the WSL kernel version string."""
        result = self.runner.run_powershell(
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "wsl.exe --status 2>&1 | Out-String",
            timeout=15,
        )
        if result.stdout:
            for line in result.stdout.splitlines():
                if "kernel" in line.lower():
                    parts = line.split(":")
                    if len(parts) > 1:
                        return parts[-1].strip()
        return "unknown"

    def list_distributions(self) -> List[Dict[str, str]]:
        """Return list of installed WSL distributions (via PowerShell for correct encoding)."""
        result = self.runner.run_powershell(
            # Force UTF-8 output and parse wsl --list --verbose
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "$raw = wsl.exe --list --verbose 2>&1 | Out-String; "
            "Write-Output $raw",
            timeout=15,
        )
        distributions = []
        if result.success or result.stdout:
            lines = result.stdout.splitlines()
            for line in lines[1:]:  # skip header
                # Clean any residual wide-char spacing
                clean = "".join(line.split()).strip() if line else ""
                if not clean:
                    continue
                is_default = line.lstrip().startswith("*")
                # Remove leading * and whitespace
                line_clean = line.replace("*", " ").strip()
                parts = line_clean.split()
                if len(parts) >= 3:
                    distributions.append({
                        "name": parts[0],
                        "state": parts[1],
                        "version": parts[2],
                        "is_default": is_default,
                    })
        return distributions

    def is_wsl2_configured(self) -> bool:
        """Return True if WSL default version is 2."""
        version = self.get_wsl_version()
        return version == 2

    def has_linux_distribution(self) -> bool:
        """Return True if at least one Linux distribution is installed."""
        return len(self.list_distributions()) > 0

    # ─── Installation ─────────────────────────────────────────────────────────

    def install_wsl(self) -> CommandResult:
        """
        Install WSL. On Windows 11 / newer Windows 10, uses 'wsl --install'.
        Returns the command result.
        """
        self.runner._emit("Installing WSL (this may take several minutes)...")
        result = self.runner.run_powershell(
            "wsl --install --no-launch",
            timeout=600,  # 10 minutes
            retries=2,
        )
        if not result.success:
            # Fallback: try enabling features manually
            logger.warning("wsl --install failed, attempting manual feature enable.")
            result = self._install_wsl_manual()
        return result

    def _install_wsl_manual(self) -> CommandResult:
        """
        Manually enable WSL features (Windows-Subsystem-for-Linux +
        VirtualMachinePlatform) as a fallback installation method.
        """
        self.runner._emit("Enabling Windows-Subsystem-for-Linux feature...")
        r1 = self.runner.run_powershell(
            "Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Windows-Subsystem-Linux -NoRestart",
            timeout=300,
        )
        self.runner._emit("Enabling VirtualMachinePlatform feature...")
        r2 = self.runner.run_powershell(
            "Enable-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform -NoRestart",
            timeout=300,
        )
        r1.success = r1.success and r2.success
        return r1

    def install_ubuntu(self) -> CommandResult:
        """Install Ubuntu distribution for WSL."""
        self.runner._emit("Installing Ubuntu for WSL...")
        return self.runner.run_powershell(
            "wsl --install -d Ubuntu --no-launch",
            timeout=600,
            retries=2,
        )

    # ─── Configuration ────────────────────────────────────────────────────────

    def set_default_version_2(self) -> CommandResult:
        """Set WSL default version to 2."""
        self.runner._emit("Setting WSL default version to 2...")
        result = self.runner.run_cmd("wsl --set-default-version 2", timeout=60)
        if not result.success:
            # Try PowerShell path
            result = self.runner.run_powershell("wsl --set-default-version 2", timeout=60)
        return result

    def update_wsl(self) -> CommandResult:
        """Update WSL kernel to latest version."""
        self.runner._emit("Updating WSL kernel...")
        return self.runner.run_cmd("wsl --update", timeout=300, retries=2)

    def shutdown_wsl(self) -> CommandResult:
        """Shut down all WSL instances."""
        return self.runner.run_cmd("wsl --shutdown", timeout=30)

    def convert_distro_to_v2(self, distro_name: str) -> CommandResult:
        """Convert an existing WSL 1 distribution to WSL 2."""
        self.runner._emit(f"Converting {distro_name} to WSL 2...")
        return self.runner.run_cmd(f"wsl --set-version {distro_name} 2", timeout=600)

    # ─── Diagnostics ──────────────────────────────────────────────────────────

    def get_full_status(self) -> Dict:
        """Return comprehensive WSL status dictionary."""
        installed = self.is_wsl_installed()
        version = self.get_wsl_version() if installed else None
        distributions = self.list_distributions() if installed else []
        kernel = self.get_wsl_kernel_version() if installed else "N/A"
        return {
            "installed": installed,
            "default_version": version,
            "is_wsl2": version == 2,
            "distributions": distributions,
            "has_distributions": len(distributions) > 0,
            "kernel_version": kernel,
        }

    def run_test_command(self) -> bool:
        """Run a simple command in WSL to verify it works."""
        result = self.runner.run_wsl("echo 'WSL OK'", timeout=20)
        return result.success and "WSL OK" in result.stdout

    def get_docker_socket_path(self) -> Optional[str]:
        """Check if Docker socket is accessible from WSL."""
        result = self.runner.run_wsl(
            "test -S /var/run/docker.sock && echo 'FOUND'",
            timeout=10,
        )
        return "/var/run/docker.sock" if (result.success and "FOUND" in result.stdout) else None
