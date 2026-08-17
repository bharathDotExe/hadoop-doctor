"""
Tests for DockerManager — uses mocked CommandRunner.
"""

import pytest
from unittest.mock import MagicMock, patch
from pathlib import Path
import tempfile

from core.command_runner import CommandResult
from core.docker_manager import DockerManager, HADOOP_CONTAINERS


def _mock_result(stdout="", stderr="", exit_code=0, success=True):
    r = CommandResult(command="mock")
    r.stdout = stdout
    r.stderr = stderr
    r.exit_code = exit_code
    r.success = success
    return r


class TestDockerManager:

    def setup_method(self):
        self.runner = MagicMock()
        self.docker = DockerManager(self.runner)

    def test_is_docker_installed_via_command(self):
        self.runner.run_powershell.return_value = _mock_result(stdout="docker")
        assert self.docker.is_docker_installed() is True

    def test_is_docker_installed_false(self):
        self.runner.run_powershell.return_value = _mock_result(stdout="")
        # Also mock path checks
        with patch.object(Path, "exists", return_value=False):
            assert self.docker.is_docker_installed() is False

    def test_is_docker_running_true(self):
        self.runner.run_docker.return_value = _mock_result(stdout="24.0.5")
        assert self.docker.is_docker_running() is True

    def test_is_docker_running_false(self):
        self.runner.run_docker.return_value = _mock_result(stdout="", success=False)
        assert self.docker.is_docker_running() is False

    def test_get_docker_version(self):
        self.runner.run_docker.return_value = _mock_result(stdout="24.0.5\n")
        assert self.docker.get_docker_version() == "24.0.5"

    def test_get_docker_version_none_on_failure(self):
        self.runner.run_docker.return_value = _mock_result(success=False)
        assert self.docker.get_docker_version() is None

    def test_list_containers_parses_output(self):
        output = (
            "namenode\tUp 5 minutes\t0.0.0.0:9870->9870/tcp\n"
            "datanode\tUp 5 minutes\t0.0.0.0:9864->9864/tcp\n"
            "resourcemanager\tExited (1) 2 minutes ago\t\n"
        )
        self.runner.run_docker.return_value = _mock_result(stdout=output)
        containers = self.docker.list_containers()
        assert len(containers) == 3
        assert containers[0]["name"] == "namenode"
        assert containers[0]["running"] is True
        assert containers[2]["running"] is False

    def test_is_container_running_true(self):
        self.runner.run_docker.return_value = _mock_result(stdout="running\n")
        assert self.docker.is_container_running("namenode") is True

    def test_is_container_running_false(self):
        self.runner.run_docker.return_value = _mock_result(stdout="exited\n")
        assert self.docker.is_container_running("namenode") is False

    def test_verify_hadoop_containers_all_running(self):
        output = "\n".join(
            f"hadoop-{name}-1\tUp 3 minutes\t"
            for name in HADOOP_CONTAINERS
        )
        self.runner.run_docker.return_value = _mock_result(stdout=output)
        status = self.docker.verify_hadoop_containers()
        assert all(status.values())

    def test_verify_hadoop_containers_some_missing(self):
        output = "hadoop-namenode-1\tUp 3 minutes\t\n"
        self.runner.run_docker.return_value = _mock_result(stdout=output)
        status = self.docker.verify_hadoop_containers()
        assert status.get("namenode") is True
        assert status.get("datanode") is False

    def test_get_container_logs(self):
        self.runner.run_docker.return_value = _mock_result(stdout="line1\nline2\n")
        logs = self.docker.get_container_logs("namenode")
        assert "line1" in logs

    def test_restart_container(self):
        self.runner.run_docker.return_value = _mock_result()
        result = self.docker.restart_container("namenode")
        assert result.success

    def test_get_docker_system_info_running(self):
        self.runner.run_docker.return_value = _mock_result(stdout="24.0.5\t8GB\t4\n")
        info = self.docker.get_docker_system_info()
        assert info["running"] is True
        assert info["server_version"] == "24.0.5"

    def test_compose_up_calls_correct_command(self):
        self.runner.run_powershell.return_value = _mock_result()
        tmpdir = Path(tempfile.mkdtemp())
        self.docker.compose_up(tmpdir, detach=True)
        call_args = self.runner.run_powershell.call_args
        assert "docker compose up -d" in str(call_args)
