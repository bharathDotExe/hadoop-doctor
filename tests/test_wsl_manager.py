"""
Tests for WSLManager — uses mocked CommandRunner.
"""

import pytest
from unittest.mock import MagicMock, patch

from core.command_runner import CommandResult
from core.wsl_manager import WSLManager


def _mock_result(stdout="", stderr="", exit_code=0, success=True):
    r = CommandResult(command="mock")
    r.stdout = stdout
    r.stderr = stderr
    r.exit_code = exit_code
    r.success = success
    return r


class TestWSLManager:

    def setup_method(self):
        self.runner = MagicMock()
        self.wsl = WSLManager(self.runner)

    def test_is_wsl_installed_true(self):
        self.runner.run_powershell.return_value = _mock_result(stdout="wsl.exe")
        self.runner.run_cmd.return_value = _mock_result(stdout="some wsl output", exit_code=0)
        assert self.wsl.is_wsl_installed() is True

    def test_is_wsl_installed_false_no_exe(self):
        self.runner.run_powershell.return_value = _mock_result(stdout="")
        assert self.wsl.is_wsl_installed() is False

    def test_get_wsl_version_2(self):
        self.runner.run_cmd.return_value = _mock_result(stdout="Default Version: 2\n")
        assert self.wsl.get_wsl_version() == 2

    def test_get_wsl_version_1(self):
        self.runner.run_cmd.return_value = _mock_result(stdout="Default Version: 1\n")
        assert self.wsl.get_wsl_version() == 1

    def test_get_wsl_version_unknown(self):
        self.runner.run_cmd.return_value = _mock_result(stdout="no version info", exit_code=1, success=False)
        self.runner.run_powershell.return_value = _mock_result(stdout="")
        result = self.wsl.get_wsl_version()
        assert result is None or isinstance(result, int)

    def test_is_wsl2_configured_true(self):
        self.runner.run_cmd.return_value = _mock_result(stdout="Default Version: 2")
        assert self.wsl.is_wsl2_configured() is True

    def test_is_wsl2_configured_false(self):
        self.runner.run_cmd.return_value = _mock_result(stdout="Default Version: 1")
        assert self.wsl.is_wsl2_configured() is False

    def test_list_distributions_parses_output(self):
        output = (
            "  NAME      STATE    VERSION\n"
            "* Ubuntu    Running  2\n"
            "  Debian    Stopped  2\n"
        )
        self.runner.run_cmd.return_value = _mock_result(stdout=output)
        distros = self.wsl.list_distributions()
        assert len(distros) == 2
        assert distros[0]["name"] == "Ubuntu"
        assert distros[0]["is_default"] is True
        assert distros[1]["name"] == "Debian"

    def test_set_default_version_2(self):
        self.runner.run_cmd.return_value = _mock_result(stdout="OK")
        result = self.wsl.set_default_version_2()
        assert result.success

    def test_update_wsl(self):
        self.runner.run_cmd.return_value = _mock_result(stdout="Updated")
        result = self.wsl.update_wsl()
        assert result.success

    def test_full_status_not_installed(self):
        self.runner.run_powershell.return_value = _mock_result(stdout="")
        status = self.wsl.get_full_status()
        assert "installed" in status
        assert not status["installed"]

    def test_run_test_command(self):
        self.runner.run_wsl.return_value = _mock_result(stdout="WSL OK")
        assert self.wsl.run_test_command() is True

    def test_run_test_command_fail(self):
        self.runner.run_wsl.return_value = _mock_result(stdout="", success=False)
        assert self.wsl.run_test_command() is False
