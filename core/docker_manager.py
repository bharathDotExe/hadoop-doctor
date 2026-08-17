"""
Docker Manager - Handles Docker Desktop detection, startup,
container management, and health verification.
"""

import logging
import os
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.command_runner import CommandResult, CommandRunner

logger = logging.getLogger(__name__)


DOCKER_DESKTOP_PATHS = [
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "Docker Desktop.exe",
    Path(os.environ.get("LOCALAPPDATA", r"C:\Users\Default\AppData\Local")) / "Programs" / "Docker" / "Docker" / "Docker Desktop.exe",
]

HADOOP_CONTAINERS = ["namenode", "datanode", "resourcemanager", "nodemanager"]


class DockerManager:
    """
    Manages Docker Desktop and Hadoop containers.
    """

    def __init__(self, runner: CommandRunner):
        self.runner = runner
        self._sdk_client = None  # lazy-init Docker SDK client

    # ─── Docker Desktop detection ──────────────────────────────────────────────

    def is_docker_installed(self) -> bool:
        """Return True if Docker Desktop or docker CLI is installed."""
        result = self.runner.run_powershell(
            "Get-Command docker -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name",
            timeout=10,
        )
        if result.success and "docker" in result.stdout.lower():
            return True
        return any(p.exists() for p in DOCKER_DESKTOP_PATHS)

    def get_docker_desktop_path(self) -> Optional[Path]:
        """Return path to Docker Desktop executable if found."""
        for path in DOCKER_DESKTOP_PATHS:
            if path.exists():
                return path
        # Try registry
        result = self.runner.run_powershell(
            r"(Get-ItemProperty 'HKLM:\SOFTWARE\Docker Inc.\Docker' -ErrorAction SilentlyContinue).AppPath",
            timeout=5,
        )
        if result.success and result.stdout.strip():
            p = Path(result.stdout.strip()) / "Docker Desktop.exe"
            if p.exists():
                return p
        return None

    def get_docker_version(self) -> Optional[str]:
        """Return docker version string or None."""
        result = self.runner.run_docker(["version", "--format", "{{.Server.Version}}"], timeout=15)
        if result.success:
            return result.stdout.strip()
        return None

    def is_docker_running(self) -> bool:
        """Return True if Docker daemon is running and responding."""
        result = self.runner.run_docker(["info", "--format", "{{.ServerVersion}}"], timeout=15)
        return result.success and result.stdout.strip() != ""

    def is_docker_desktop_process_running(self) -> bool:
        """Check if Docker Desktop process is alive."""
        result = self.runner.run_powershell(
            "Get-Process 'Docker Desktop' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id",
            timeout=10,
        )
        return result.success and result.stdout.strip() != ""

    # ─── Docker Desktop startup ────────────────────────────────────────────────

    def start_docker_desktop(self) -> bool:
        """Launch Docker Desktop and wait for daemon to become ready."""
        path = self.get_docker_desktop_path()
        if not path:
            logger.error("Docker Desktop executable not found.")
            return False

        if not self.is_docker_desktop_process_running():
            self.runner._emit(f"Launching Docker Desktop: {path}")
            self.runner.run_powershell(f"Start-Process '{path}'", timeout=10)

        return self.wait_for_docker_ready(timeout=180)

    def wait_for_docker_ready(self, timeout: int = 180) -> bool:
        """Poll until Docker daemon is ready or timeout expires."""
        self.runner._emit("Waiting for Docker daemon to become ready...")
        deadline = time.time() + timeout
        interval = 5
        attempt = 0

        while time.time() < deadline:
            attempt += 1
            if self.is_docker_running():
                self.runner._emit(f"  ✓ Docker daemon ready (attempt {attempt})")
                return True
            remaining = int(deadline - time.time())
            self.runner._emit(f"  ⟳ Not ready yet... retrying in {interval}s ({remaining}s remaining)")
            time.sleep(interval)

        logger.error(f"Docker daemon not ready after {timeout}s")
        return False

    def install_docker_desktop(self) -> CommandResult:
        """
        Download and silently install Docker Desktop.
        NOTE: Full silent install requires admin and may need reboot.
        """
        installer_url = "https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe"
        installer_path = Path(os.environ.get("TEMP", r"C:\Temp")) / "DockerDesktopInstaller.exe"

        self.runner._emit("Downloading Docker Desktop installer...")
        download = self.runner.run_powershell(
            f"Invoke-WebRequest -Uri '{installer_url}' -OutFile '{installer_path}' -UseBasicParsing",
            timeout=600,
        )
        if not download.success:
            return download

        self.runner._emit("Installing Docker Desktop (silent)...")
        return self.runner.run_cmd(
            f'"{installer_path}" install --quiet --accept-license',
            timeout=600,
        )

    # ─── compose ──────────────────────────────────────────────────────────────

    def compose_up(self, compose_dir: Path, detach: bool = True) -> CommandResult:
        """Run docker compose up in the given directory."""
        flags = "-d" if detach else ""
        cmd = f"docker compose up {flags}".strip()
        self.runner._emit(f"Running: {cmd} (in {compose_dir})")

        result = self.runner.run_powershell(
            f"Set-Location '{compose_dir}'; {cmd}",
            timeout=600,
            retries=2,
        )
        return result

    def compose_down(self, compose_dir: Path) -> CommandResult:
        """Stop and remove containers defined in docker-compose.yml."""
        return self.runner.run_powershell(
            f"Set-Location '{compose_dir}'; docker compose down",
            timeout=120,
        )

    def compose_pull(self, compose_dir: Path) -> CommandResult:
        """Pull all images specified in docker-compose.yml."""
        self.runner._emit("Pulling Docker images (this may take a while)...")
        return self.runner.run_powershell(
            f"Set-Location '{compose_dir}'; docker compose pull",
            timeout=900,
            retries=3,
        )

    def compose_logs(self, compose_dir: Path, service: str = "") -> CommandResult:
        """Retrieve logs from compose services."""
        svc = service or ""
        return self.runner.run_powershell(
            f"Set-Location '{compose_dir}'; docker compose logs --no-color --tail=100 {svc}",
            timeout=30,
        )

    # ─── Container inspection ─────────────────────────────────────────────────

    def list_containers(self, all_containers: bool = False) -> List[Dict]:
        """Return list of container dicts from docker ps."""
        flag = "-a" if all_containers else ""
        result = self.runner.run_docker(
            ["ps", flag, "--format", "{{.Names}}\t{{.Status}}\t{{.Ports}}"],
            timeout=15,
        )
        containers = []
        if result.success:
            for line in result.stdout.splitlines():
                line = line.strip()
                if not line:
                    continue
                parts = line.split("\t")
                containers.append({
                    "name": parts[0] if len(parts) > 0 else "",
                    "status": parts[1] if len(parts) > 1 else "",
                    "ports": parts[2] if len(parts) > 2 else "",
                    "running": "up" in (parts[1] if len(parts) > 1 else "").lower(),
                })
        return containers

    def get_container_status(self, name: str) -> Optional[str]:
        """Return status string for a named container."""
        result = self.runner.run_docker(
            ["inspect", name, "--format", "{{.State.Status}}"],
            timeout=10,
        )
        return result.stdout.strip() if result.success else None

    def is_container_running(self, name: str) -> bool:
        status = self.get_container_status(name)
        return status == "running"

    def get_container_logs(self, name: str, tail: int = 50) -> str:
        """Return last N lines of container logs."""
        result = self.runner.run_docker(["logs", "--tail", str(tail), name], timeout=15)
        return result.stdout + result.stderr

    def restart_container(self, name: str) -> CommandResult:
        """Restart a named container."""
        self.runner._emit(f"Restarting container: {name}")
        return self.runner.run_docker(["restart", name], timeout=60)

    def pull_image(self, image: str, retries: int = 3) -> CommandResult:
        """Pull a Docker image with retry."""
        self.runner._emit(f"Pulling image: {image}")
        return self.runner.run_docker(["pull", image], timeout=600, retries=retries)

    def remove_container(self, name: str, force: bool = False) -> CommandResult:
        """Remove a named container."""
        args = ["rm"]
        if force:
            args.append("-f")
        args.append(name)
        return self.runner.run_docker(args, timeout=30)

    # ─── Hadoop container verification ────────────────────────────────────────

    def verify_hadoop_containers(self) -> Dict[str, bool]:
        """
        Verify all expected Hadoop containers are running.
        Returns dict: container_name -> is_running
        """
        containers = self.list_containers(all_containers=True)
        name_map = {c["name"].lower(): c for c in containers}
        status = {}
        for svc in HADOOP_CONTAINERS:
            # Match by partial name (e.g. "hadoop-namenode-1" matches "namenode")
            found = False
            for cname, cdata in name_map.items():
                if svc in cname:
                    status[svc] = cdata["running"]
                    found = True
                    break
            if not found:
                status[svc] = False
        return status

    def get_container_exit_reason(self, name: str) -> Optional[str]:
        """
        For an exited container, return the exit code and OOM killed flag.
        """
        result = self.runner.run_docker(
            ["inspect", name,
             "--format",
             "ExitCode={{.State.ExitCode}} OOMKilled={{.State.OOMKilled}} Error={{.State.Error}}"],
            timeout=10,
        )
        return result.stdout.strip() if result.success else None

    def prune_stopped_containers(self) -> CommandResult:
        """Remove all stopped containers."""
        return self.runner.run_docker(["container", "prune", "-f"], timeout=30)

    def get_docker_system_info(self) -> Dict:
        """Return Docker system information."""
        result = self.runner.run_docker(
            ["system", "info", "--format",
             "{{.ServerVersion}}\t{{.MemTotal}}\t{{.NCPU}}"],
            timeout=15,
        )
        info = {"running": result.success}
        if result.success:
            parts = result.stdout.strip().split("\t")
            info["server_version"] = parts[0] if len(parts) > 0 else ""
            info["mem_total"] = parts[1] if len(parts) > 1 else ""
            info["ncpu"] = parts[2] if len(parts) > 2 else ""
        return info
