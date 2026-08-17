"""
Windows Manager - Handles Windows-specific operations:
- Administrator check
- Windows version detection
- Hyper-V / virtualization
- Port checking
- Reboot scheduling
"""

import ctypes
import logging
import os
import platform
import sys
from typing import Dict, List, Optional, Tuple

from core.command_runner import CommandResult, CommandRunner

logger = logging.getLogger(__name__)


class WindowsManager:
    REQUIRED_PORTS = [9870, 9864, 8088, 8042, 8020]

    def __init__(self, runner: CommandRunner):
        self.runner = runner

    # ─── Admin ────────────────────────────────────────────────────────────────

    def is_admin(self) -> bool:
        """Return True if running with administrator privileges."""
        try:
            return ctypes.windll.shell32.IsUserAnAdmin() != 0
        except Exception:
            return False

    def elevate_if_needed(self):
        """Re-launch the current process as administrator if not already elevated."""
        if not self.is_admin():
            logger.info("Not running as admin — requesting elevation.")
            ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, " ".join(sys.argv), None, 1
            )
            sys.exit(0)

    # ─── Windows version ──────────────────────────────────────────────────────

    def get_windows_version(self) -> Dict[str, str]:
        """Return parsed Windows version information."""
        result = self.runner.run_powershell(
            "[System.Environment]::OSVersion.Version | ConvertTo-Json"
        )
        info = {
            "platform": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
        }
        # Also pull from WMI for more detail
        wmi = self.runner.run_powershell(
            "(Get-CimInstance Win32_OperatingSystem | Select-Object Caption, BuildNumber, Version) | ConvertTo-Json"
        )
        if wmi.success and wmi.stdout:
            import json
            try:
                data = json.loads(wmi.stdout.strip())
                info["caption"] = data.get("Caption", "")
                info["build_number"] = str(data.get("BuildNumber", ""))
                info["os_version"] = data.get("Version", "")
            except Exception:
                pass
        return info

    def is_windows_10_or_later(self) -> bool:
        """Return True if running on Windows 10 build 19041+ or Windows 11."""
        try:
            ver = platform.version().split(".")
            major = int(ver[0])
            build = int(ver[2]) if len(ver) > 2 else 0
            return major >= 10 and build >= 19041
        except Exception:
            return False

    def get_build_number(self) -> int:
        """Return Windows build number as integer."""
        try:
            return int(platform.version().split(".")[2])
        except Exception:
            return 0

    # ─── Virtualization / Hyper-V ─────────────────────────────────────────────

    def is_virtualization_enabled(self) -> bool:
        """Check if CPU virtualization is enabled."""
        result = self.runner.run_powershell(
            "(Get-CimInstance Win32_Processor).VirtualizationFirmwareEnabled"
        )
        return result.success and "true" in result.stdout.lower()

    def is_hyperv_enabled(self) -> bool:
        """Check if Hyper-V feature is enabled."""
        result = self.runner.run_powershell(
            "(Get-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V-All).State"
        )
        return result.success and "enabled" in result.stdout.lower()

    def is_hypervisor_running(self) -> bool:
        """Check if hypervisor is currently running (bcdedit)."""
        result = self.runner.run_cmd("bcdedit /enum | findstr /i hypervisorlaunchtype")
        return result.success and "auto" in result.stdout.lower()

    def enable_hyperv(self) -> CommandResult:
        """Enable Hyper-V Windows feature."""
        self.runner._emit("Enabling Hyper-V...")
        return self.runner.run_powershell(
            "Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V-All -NoRestart",
            timeout=300,
        )

    def set_hypervisor_autostart(self) -> CommandResult:
        """Configure bcdedit to auto-launch hypervisor."""
        return self.runner.run_cmd("bcdedit /set hypervisorlaunchtype auto")

    def enable_virtual_machine_platform(self) -> CommandResult:
        """Enable VirtualMachinePlatform feature (required for WSL 2)."""
        return self.runner.run_powershell(
            "Enable-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform -NoRestart",
            timeout=300,
        )

    def is_virtual_machine_platform_enabled(self) -> bool:
        result = self.runner.run_powershell(
            "(Get-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform).State"
        )
        return result.success and "enabled" in result.stdout.lower()

    # ─── Port management ──────────────────────────────────────────────────────

    def check_ports(self, ports: Optional[List[int]] = None) -> Dict[int, Optional[int]]:
        """
        Check if required ports are free.
        Returns dict: port -> PID if occupied, or None if free.
        """
        ports = ports or self.REQUIRED_PORTS
        occupied = {}
        for port in ports:
            pid = self.runner.get_process_id_on_port(port)
            occupied[port] = pid
        return occupied

    def free_port(self, port: int) -> bool:
        """Attempt to free an occupied port by killing the occupying process."""
        pid = self.runner.get_process_id_on_port(port)
        if pid is None:
            return True
        logger.warning(f"Port {port} occupied by PID {pid} — attempting to free.")
        result = self.runner.kill_process(pid)
        if result.success:
            logger.info(f"Killed PID {pid} to free port {port}.")
            return True
        logger.error(f"Could not kill PID {pid}: {result.stderr}")
        return False

    def get_firewall_rules_for_ports(self, ports: List[int]) -> List[str]:
        """Return existing inbound firewall rules for the given ports."""
        port_str = ",".join(str(p) for p in ports)
        result = self.runner.run_powershell(
            f"Get-NetFirewallRule | Where-Object {{$_.Enabled -eq 'True'}} | "
            f"Get-NetFirewallPortFilter | Where-Object {{$_.LocalPort -in @({port_str})}} | "
            f"Select-Object -ExpandProperty InstanceID"
        )
        if result.success:
            return [line.strip() for line in result.stdout.splitlines() if line.strip()]
        return []

    # ─── Internet connectivity ─────────────────────────────────────────────────

    def check_internet(self) -> bool:
        """
        Return True if internet is reachable.
        Uses multiple methods so that firewall rules blocking ICMP/TCP probes
        don't produce a false negative.
        """
        # Method 1: Python requests (fastest, most reliable)
        try:
            import requests as _req
            resp = _req.get("https://www.google.com", timeout=8, allow_redirects=True)
            if resp.status_code < 500:
                return True
        except Exception:
            pass

        # Method 2: Try Docker Hub specifically (what we actually need)
        try:
            import requests as _req
            resp = _req.get("https://hub.docker.com", timeout=8, allow_redirects=True)
            if resp.status_code < 500:
                return True
        except Exception:
            pass

        # Method 3: PowerShell Invoke-WebRequest
        result = self.runner.run_powershell(
            "try { (Invoke-WebRequest -Uri 'https://www.google.com' -UseBasicParsing -TimeoutSec 8).StatusCode } catch { 0 }",
            timeout=15,
        )
        if result.success and result.stdout.strip() not in ("", "0"):
            return True

        # Method 4: DNS resolution only (weakest — just checks DNS works)
        result2 = self.runner.run_powershell(
            "Resolve-DnsName google.com -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty IPAddress",
            timeout=10,
        )
        if result2.success and result2.stdout.strip():
            return True

        return False

    def check_dns(self) -> bool:
        """Check DNS resolution works."""
        try:
            import socket
            socket.setdefaulttimeout(5)
            socket.getaddrinfo("hub.docker.com", 443)
            return True
        except Exception:
            pass
        result = self.runner.run_powershell(
            "Resolve-DnsName hub.docker.com -ErrorAction SilentlyContinue | Select-Object -First 1",
            timeout=10,
        )
        return result.success and result.stdout.strip() != ""

    # ─── Reboot ───────────────────────────────────────────────────────────────

    def schedule_reboot(self, delay_seconds: int = 30) -> CommandResult:
        """Schedule a Windows reboot."""
        logger.warning(f"Scheduling reboot in {delay_seconds}s...")
        return self.runner.run_cmd(f"shutdown /r /t {delay_seconds} /c \"Hadoop Doctor: Reboot required for WSL/Hyper-V\"")

    def cancel_reboot(self) -> CommandResult:
        """Cancel a pending shutdown/reboot."""
        return self.runner.run_cmd("shutdown /a")

    def is_reboot_pending(self) -> bool:
        """Check Windows registry for pending reboot flags."""
        checks = [
            r"HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired",
            r"HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending",
        ]
        for key in checks:
            result = self.runner.run_powershell(
                f"Test-Path '{key}'", timeout=5
            )
            if result.success and "true" in result.stdout.lower():
                return True
        return False

    # ─── System info ──────────────────────────────────────────────────────────

    def get_total_ram_gb(self) -> float:
        result = self.runner.run_powershell(
            "[Math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)"
        )
        try:
            return float(result.stdout.strip())
        except ValueError:
            return 0.0

    def get_free_disk_gb(self, path: str = "C:") -> float:
        result = self.runner.run_powershell(
            f"[Math]::Round((Get-PSDrive {path.rstrip(':')}).Free / 1GB, 1)"
        )
        try:
            return float(result.stdout.strip())
        except ValueError:
            return 0.0

    def get_cpu_cores(self) -> int:
        try:
            import psutil
            return psutil.cpu_count(logical=True) or 1
        except Exception:
            return 1

    def get_full_system_info(self) -> Dict:
        win_info = self.get_windows_version()
        return {
            "windows": win_info,
            "is_admin": self.is_admin(),
            "ram_gb": self.get_total_ram_gb(),
            "free_disk_gb": self.get_free_disk_gb(),
            "cpu_cores": self.get_cpu_cores(),
            "virtualization": self.is_virtualization_enabled(),
            "hyperv": self.is_hyperv_enabled(),
            "hypervisor_running": self.is_hypervisor_running(),
            "virtual_machine_platform": self.is_virtual_machine_platform_enabled(),
            "internet": self.check_internet(),
            "compatible": self.is_windows_10_or_later(),
        }
