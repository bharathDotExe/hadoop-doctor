"""
Tests for ResumeManager — state persistence.
"""

import json
import tempfile
from pathlib import Path

import pytest

from core.resume_manager import InstallState, ResumeManager


class TestResumeManager:

    def setup_method(self):
        self.tmpdir = Path(tempfile.mkdtemp())
        self.state_file = self.tmpdir / "test-state.json"
        self.rm = ResumeManager(state_file=self.state_file)

    def test_default_state(self):
        assert self.rm.current_state == InstallState.NOT_STARTED

    def test_transition_updates_state(self):
        self.rm.transition_to(InstallState.PRECHECK)
        assert self.rm.current_state == InstallState.PRECHECK

    def test_state_persisted_to_file(self):
        self.rm.transition_to(InstallState.INSTALL_WSL)
        assert self.state_file.exists()
        data = json.loads(self.state_file.read_text())
        assert data["current_state"] == InstallState.INSTALL_WSL

    def test_load_restores_state(self):
        self.rm.transition_to(InstallState.START_DOCKER)
        rm2 = ResumeManager(state_file=self.state_file)
        assert rm2.load() is True
        assert rm2.current_state == InstallState.START_DOCKER

    def test_completed_steps_tracked(self):
        self.rm.transition_to(InstallState.PRECHECK)
        self.rm.transition_to(InstallState.INSTALL_WSL)
        completed = self.rm.get_completed_steps()
        assert InstallState.PRECHECK in completed

    def test_mark_failed(self):
        self.rm.transition_to(InstallState.PRECHECK)
        self.rm.mark_failed(InstallState.PRECHECK, "test error")
        assert self.rm.current_state == InstallState.FAILED
        errors = self.rm.get_errors()
        assert len(errors) == 1
        assert errors[0]["error"] == "test error"

    def test_record_repair(self):
        self.rm.record_repair("Installed WSL")
        repairs = self.rm.get_repairs()
        assert len(repairs) == 1
        assert repairs[0]["description"] == "Installed WSL"

    def test_reboot_pending_flag(self):
        assert self.rm.reboot_pending is False
        self.rm.set_reboot_pending("WSL install")
        assert self.rm.reboot_pending is True
        self.rm.clear_reboot_pending()
        assert self.rm.reboot_pending is False

    def test_reset_clears_state(self):
        self.rm.transition_to(InstallState.COMPLETE)
        self.rm.reset()
        assert self.rm.current_state == InstallState.NOT_STARTED
        assert not self.state_file.exists()

    def test_progress_percent_not_started(self):
        assert InstallState.progress_percent(InstallState.NOT_STARTED) == 0

    def test_progress_percent_complete(self):
        assert InstallState.progress_percent(InstallState.COMPLETE) == 100

    def test_progress_percent_mid(self):
        pct = InstallState.progress_percent(InstallState.START_DOCKER)
        assert 0 < pct < 100

    def test_metadata_get_set(self):
        self.rm.set_metadata("docker_version", "24.0.5")
        assert self.rm.get_metadata("docker_version") == "24.0.5"
        assert self.rm.get_metadata("missing_key", "default") == "default"

    def test_load_returns_false_no_file(self):
        assert self.rm.load() is False

    def test_load_handles_corrupt_json(self):
        self.state_file.write_text("INVALID JSON !!!", encoding="utf-8")
        result = self.rm.load()
        assert result is False
        assert self.rm.current_state == InstallState.NOT_STARTED

    def test_summary_structure(self):
        self.rm.transition_to(InstallState.PRECHECK)
        summary = self.rm.get_summary()
        assert "current_state" in summary
        assert "completed_steps" in summary
        assert "progress_percent" in summary
