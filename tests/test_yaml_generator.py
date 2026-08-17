"""
Tests for YAMLGenerator.
"""

import tempfile
from pathlib import Path

import pytest
import yaml

from core.yaml_generator import YAMLGenerator, COMPOSE_TEMPLATE


class TestYAMLGenerator:

    def setup_method(self):
        self.tmpdir = tempfile.mkdtemp()
        self.gen = YAMLGenerator(output_dir=Path(self.tmpdir))

    def test_generate_creates_file(self):
        assert self.gen.generate()
        assert self.gen.compose_file.exists()

    def test_generated_file_is_valid_yaml(self):
        self.gen.generate()
        content = self.gen.compose_file.read_text(encoding="utf-8")
        data = yaml.safe_load(content)
        assert isinstance(data, dict)

    def test_required_services_present(self):
        self.gen.generate()
        valid, msg = self.gen.validate()
        assert valid, f"Validation failed: {msg}"

    def test_validate_missing_services(self):
        """Write a compose file missing services — should fail validation."""
        self.gen.compose_file.write_text("version: '3'\nservices: {}\n", encoding="utf-8")
        valid, msg = self.gen.validate()
        assert not valid
        assert "namenode" in msg or "Missing" in msg

    def test_validate_invalid_yaml(self):
        self.gen.compose_file.write_text("this: is: not: valid: yaml: :", encoding="utf-8")
        valid, msg = self.gen.validate()
        assert not valid
        assert "YAML" in msg or "Invalid" in msg

    def test_validate_and_regenerate(self):
        """Corrupt the file — regenerate should fix it."""
        self.gen.compose_file.parent.mkdir(parents=True, exist_ok=True)
        self.gen.compose_file.write_text("BROKEN YAML !!!", encoding="utf-8")
        valid, msg = self.gen.validate_and_regenerate_if_needed()
        assert valid, f"Should have regenerated: {msg}"

    def test_backup_created(self):
        self.gen.generate()
        backup = self.gen.backup_existing()
        assert backup is not None
        assert backup.exists()
        # Backup dir should contain the file
        assert list(self.gen.backup_dir.glob("docker-compose.yml.*.bak"))

    def test_service_image_lookup(self):
        self.gen.generate()
        img = self.gen.get_service_image("namenode")
        assert img is not None
        assert "namenode" in img.lower() or "hadoop" in img.lower()

    def test_all_required_services_have_images(self):
        self.gen.generate()
        data = self.gen.read_compose()
        services = data["services"]
        for svc in ["namenode", "datanode", "resourcemanager", "nodemanager"]:
            assert "image" in services[svc], f"{svc} missing image"

    def test_all_services_have_networks(self):
        self.gen.generate()
        data = self.gen.read_compose()
        for name, svc in data["services"].items():
            assert "networks" in svc, f"{name} missing networks"

    def test_deep_merge(self):
        base = {"a": {"x": 1, "y": 2}, "b": 3}
        override = {"a": {"y": 99, "z": 100}, "c": 4}
        YAMLGenerator._deep_merge(base, override)
        assert base["a"]["x"] == 1
        assert base["a"]["y"] == 99
        assert base["a"]["z"] == 100
        assert base["b"] == 3
        assert base["c"] == 4

    def test_validate_file_not_found(self):
        valid, msg = self.gen.validate()
        assert not valid
        assert "not found" in msg.lower() or "File" in msg
