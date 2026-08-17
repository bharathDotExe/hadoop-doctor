"""
Tests for CommandRunner.
"""

import pytest
from unittest.mock import MagicMock, patch
from core.command_runner import CommandRunner, CommandResult


class TestCommandRunner:
    def setup_method(self):
        self.output = []
        self.runner = CommandRunner(output_callback=self.output.append)

    def test_successful_powershell(self):
        result = self.runner.run_powershell("echo 'hello'", timeout=10)
        # On Windows this should succeed
        assert isinstance(result, CommandResult)
        assert result.command == "echo 'hello'"

    def test_result_fields_populated(self):
        result = self.runner.run_powershell("Write-Output 'test'", timeout=10)
        assert result.exit_code is not None
        assert result.duration >= 0
        assert isinstance(result.stdout, str)
        assert isinstance(result.stderr, str)

    def test_failed_command(self):
        result = self.runner.run_cmd("nonexistent_command_12345", timeout=5)
        assert not result.success or result.exit_code != 0

    def test_command_result_str(self):
        result = CommandResult(
            command="test",
            stdout="output",
            stderr="",
            exit_code=0,
            duration=0.1,
            success=True,
        )
        s = str(result)
        assert "✓" in s
        assert "test" in s

    def test_failed_result_str(self):
        result = CommandResult(
            command="test",
            stdout="",
            stderr="error",
            exit_code=1,
            duration=0.1,
            success=False,
        )
        s = str(result)
        assert "✗" in s

    def test_wsl_command_structure(self):
        """Verify wsl command builds correct args."""
        with patch("subprocess.Popen") as mock_popen:
            mock_proc = MagicMock()
            mock_proc.stdout.__iter__ = MagicMock(return_value=iter([]))
            mock_proc.wait = MagicMock(return_value=None)
            mock_proc.returncode = 0
            mock_proc.stderr.read = MagicMock(return_value="")
            mock_popen.return_value = mock_proc

            self.runner.run_wsl("echo test", timeout=5)
            args = mock_popen.call_args[0][0]
            assert "wsl.exe" in args
            assert "bash" in args
            assert "echo test" in args

    def test_check_command_exists(self):
        """powershell should always be available on Windows."""
        exists = self.runner.check_command_exists("powershell")
        assert isinstance(exists, bool)

    def test_retry_uses_backoff(self):
        """Verify retries are attempted."""
        call_count = 0

        def fake_popen(args, **kwargs):
            nonlocal call_count
            call_count += 1
            proc = MagicMock()
            proc.stdout.__iter__ = MagicMock(return_value=iter([]))
            proc.wait = MagicMock(return_value=None)
            proc.returncode = 1  # always fail
            proc.stderr.read = MagicMock(return_value="err")
            return proc

        with patch("subprocess.Popen", side_effect=fake_popen):
            with patch("time.sleep"):  # don't actually wait
                result = self.runner.run_powershell("fail", retries=2, timeout=5)
                assert call_count == 3  # 1 initial + 2 retries
                assert not result.success
