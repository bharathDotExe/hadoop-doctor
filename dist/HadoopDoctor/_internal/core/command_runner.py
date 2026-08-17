"""
Command Runner - Executes PowerShell, CMD, and WSL commands with full result capture,
timeout handling, retry support, and live output streaming.
"""

import subprocess
import time
import logging
import asyncio
from dataclasses import dataclass, field
from typing import Optional, Callable, List
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class CommandResult:
    command: str
    stdout: str = ""
    stderr: str = ""
    exit_code: int = -1
    duration: float = 0.0
    success: bool = False
    attempts: int = 1
    error_message: str = ""

    def __str__(self):
        status = "✓" if self.success else "✗"
        return (
            f"{status} [{self.exit_code}] {self.command!r}\n"
            f"  stdout: {self.stdout[:200]}\n"
            f"  stderr: {self.stderr[:200]}\n"
            f"  duration: {self.duration:.2f}s"
        )


class CommandRunner:
    """
    Executes shell commands (PowerShell, CMD, WSL) with:
    - Live streaming output via callback
    - Timeout support
    - Exponential backoff retry
    - Structured result objects
    """

    DEFAULT_TIMEOUT = 300  # 5 minutes
    MAX_RETRIES = 5
    BASE_BACKOFF = 2  # seconds

    def __init__(self, output_callback: Optional[Callable[[str], None]] = None):
        self.output_callback = output_callback or (lambda msg: logger.info(msg))

    def _emit(self, message: str):
        """Send output to callback and logger."""
        logger.debug(message)
        self.output_callback(message)

    def run_powershell(
        self,
        command: str,
        timeout: int = DEFAULT_TIMEOUT,
        retries: int = 0,
        as_admin: bool = False,
        capture_only: bool = False,
    ) -> CommandResult:
        """Run a PowerShell command."""
        ps_args = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy", "Bypass",
            "-Command", command,
        ]
        return self._execute(ps_args, command, timeout, retries, capture_only)

    def run_cmd(
        self,
        command: str,
        timeout: int = DEFAULT_TIMEOUT,
        retries: int = 0,
    ) -> CommandResult:
        """Run a CMD command."""
        cmd_args = ["cmd.exe", "/c", command]
        return self._execute(cmd_args, command, timeout, retries)

    def run_wsl(
        self,
        command: str,
        distribution: str = "",
        timeout: int = DEFAULT_TIMEOUT,
        retries: int = 0,
        user: str = "",
    ) -> CommandResult:
        """Run a command inside WSL."""
        wsl_args = ["wsl.exe"]
        if distribution:
            wsl_args += ["-d", distribution]
        if user:
            wsl_args += ["-u", user]
        wsl_args += ["--", "bash", "-c", command]
        return self._execute(wsl_args, f"wsl: {command}", timeout, retries)

    def run_docker(
        self,
        args: List[str],
        timeout: int = DEFAULT_TIMEOUT,
        retries: int = 0,
    ) -> CommandResult:
        """Run a docker command."""
        cmd = ["docker"] + args
        full_cmd = " ".join(args)
        return self._execute(cmd, f"docker {full_cmd}", timeout, retries)

    def _execute(
        self,
        args: List[str],
        display_command: str,
        timeout: int,
        retries: int,
        capture_only: bool = False,
    ) -> CommandResult:
        """Core execution with retry and exponential backoff."""
        result = CommandResult(command=display_command)
        last_error = ""

        for attempt in range(1, retries + 2):  # +2: first try + retries
            result.attempts = attempt
            if attempt > 1:
                wait = self.BASE_BACKOFF ** (attempt - 1)
                self._emit(f"  ⟳ Retry {attempt - 1}/{retries} after {wait}s...")
                time.sleep(wait)

            start = time.time()
            try:
                proc = subprocess.Popen(
                    args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=subprocess.CREATE_NO_WINDOW
                    if hasattr(subprocess, "CREATE_NO_WINDOW")
                    else 0,
                )

                stdout_lines = []
                stderr_lines = []

                # Stream stdout live, stripping WSL-style wide-char spacing
                if not capture_only and proc.stdout:
                    for line in proc.stdout:
                        line = self._clean_wsl_line(line.rstrip())
                        if line:
                            stdout_lines.append(line)
                            self._emit(f"  │ {line}")

                proc.wait(timeout=timeout)
                result.duration = time.time() - start
                if stdout_lines:
                    result.stdout = "\n".join(stdout_lines)
                else:
                    raw = proc.stdout.read() if proc.stdout else ""
                    result.stdout = self._clean_wsl_output(raw)
                result.stderr = proc.stderr.read() if proc.stderr else ""
                result.exit_code = proc.returncode
                result.success = proc.returncode == 0

                if result.success:
                    return result

                last_error = result.stderr or result.stdout

            except subprocess.TimeoutExpired:
                result.duration = time.time() - start
                result.exit_code = -1
                result.error_message = f"Command timed out after {timeout}s"
                self._emit(f"  ✗ Timeout after {timeout}s: {display_command}")
                last_error = result.error_message
                try:
                    proc.kill()
                except Exception:
                    pass

            except FileNotFoundError as e:
                result.duration = time.time() - start
                result.exit_code = -2
                result.error_message = f"Executable not found: {e}"
                self._emit(f"  ✗ Not found: {e}")
                return result  # No point retrying if executable missing

            except Exception as e:
                result.duration = time.time() - start
                result.exit_code = -3
                result.error_message = str(e)
                self._emit(f"  ✗ Error: {e}")
                last_error = str(e)

        result.error_message = last_error
        return result

    @staticmethod
    def _clean_wsl_line(line: str) -> str:
        """
        WSL commands on some systems emit UTF-16LE via stdout piped through
        PowerShell, producing 'W S L   O K' style spacing.
        Collapse those runs of single chars separated by spaces back to normal text.
        """
        if not line:
            return line
        # Detect: every other char is a space and chars in between are single printable chars
        stripped = line.rstrip()
        if len(stripped) >= 3:
            chars = stripped.split(" ")
            # If every token is 0 or 1 chars and there are many of them → wide-char output
            if len(chars) >= 4 and all(len(c) <= 1 for c in chars):
                collapsed = "".join(chars).strip()
                if collapsed:
                    return collapsed
        return line

    @staticmethod
    def _clean_wsl_output(text: str) -> str:
        """Clean an entire block of possibly wide-char WSL output."""
        if not text:
            return text
        lines = text.splitlines()
        cleaned = [CommandRunner._clean_wsl_line(l) for l in lines]
        return "\n".join(l for l in cleaned if l)

    def run_powershell_script(
        self, script_path: Path, timeout: int = DEFAULT_TIMEOUT
    ) -> CommandResult:
        """Execute a saved PowerShell script file."""
        return self.run_powershell(f"& '{script_path}'", timeout=timeout)

    def check_command_exists(self, command: str) -> bool:
        """Check if a command/executable is available on PATH."""
        result = self.run_powershell(
            f"Get-Command {command} -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name",
            timeout=10,
        )
        return result.success and command.lower() in result.stdout.lower()

    def get_process_id_on_port(self, port: int) -> Optional[int]:
        """Return PID of process listening on given TCP port, or None."""
        result = self.run_cmd(f"netstat -ano | findstr :{port}", timeout=10)
        if result.success and result.stdout:
            for line in result.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 5 and f":{port}" in parts[1] and "LISTENING" in parts[3]:
                    try:
                        return int(parts[4])
                    except ValueError:
                        pass
        return None

    def kill_process(self, pid: int) -> CommandResult:
        """Terminate a process by PID."""
        return self.run_cmd(f"taskkill /F /PID {pid}", timeout=15)
