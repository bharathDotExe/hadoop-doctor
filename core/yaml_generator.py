"""
YAML Generator - Programmatically generates and validates docker-compose.yml
for the Hadoop cluster. Automatically regenerates if malformed.
"""

import logging
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml

logger = logging.getLogger(__name__)

HADOOP_DIR = Path(r"C:\hadoop-docker")
COMPOSE_FILE = HADOOP_DIR / "docker-compose.yml"
BACKUP_DIR = HADOOP_DIR / "backups"

# Hadoop Docker image — bde2020 is the well-known community image
HADOOP_IMAGE_BASE = "bde2020/hadoop"
HADOOP_VERSION = "2.0.0-hadoop3.2.1-java8"


def _hadoop_image(service: str) -> str:
    return f"{HADOOP_IMAGE_BASE}-{service}:{HADOOP_VERSION}"


COMPOSE_TEMPLATE: dict = {
    "version": "3",
    "services": {
        "namenode": {
            "image": _hadoop_image("namenode"),
            "container_name": "namenode",
            "restart": "unless-stopped",
            "ports": ["9870:9870", "9000:9000"],
            "volumes": [
                "hadoop_namenode:/hadoop/dfs/name",
            ],
            "environment": {
                "CLUSTER_NAME": "hadoop-doctor-cluster",
                "CORE_CONF_fs_defaultFS": "hdfs://namenode:9000",
                "HDFS_CONF_dfs_replication": "1",
                "HDFS_CONF_dfs_namenode_datanode_registration_ip___hostname___check": "false",
            },
            "healthcheck": {
                "test": ["CMD", "curl", "-f", "http://localhost:9870/"],
                "interval": "30s",
                "timeout": "10s",
                "retries": 5,
                "start_period": "60s",
            },
            "networks": ["hadoop"],
        },
        "datanode": {
            "image": _hadoop_image("datanode"),
            "container_name": "datanode",
            "restart": "unless-stopped",
            "ports": ["9864:9864"],
            "volumes": [
                "hadoop_datanode:/hadoop/dfs/data",
            ],
            "environment": {
                "SERVICE_PRECONDITION": "namenode:9870",
                "CORE_CONF_fs_defaultFS": "hdfs://namenode:9000",
                "HDFS_CONF_dfs_replication": "1",
                "HDFS_CONF_dfs_datanode_data_dir": "/hadoop/dfs/data",
            },
            "depends_on": ["namenode"],
            "networks": ["hadoop"],
        },
        "resourcemanager": {
            "image": _hadoop_image("resourcemanager"),
            "container_name": "resourcemanager",
            "restart": "unless-stopped",
            "ports": ["8088:8088"],
            "environment": {
                "SERVICE_PRECONDITION": "namenode:9000 namenode:9870 datanode:9864",
                "CORE_CONF_fs_defaultFS": "hdfs://namenode:9000",
                "YARN_CONF_yarn_log___aggregation___enable": "true",
                "YARN_CONF_yarn_resourcemanager_recovery_enabled": "true",
                "YARN_CONF_yarn_resourcemanager_store_class":
                    "org.apache.hadoop.yarn.server.resourcemanager.recovery.FileSystemRMStateStore",
                "YARN_CONF_yarn_resourcemanager_hostname": "resourcemanager",
            },
            "depends_on": ["namenode", "datanode"],
            "networks": ["hadoop"],
        },
        "nodemanager": {
            "image": _hadoop_image("nodemanager"),
            "container_name": "nodemanager",
            "restart": "unless-stopped",
            "ports": ["8042:8042"],
            "environment": {
                "SERVICE_PRECONDITION": "namenode:9000 namenode:9870 datanode:9864 resourcemanager:8088",
                "CORE_CONF_fs_defaultFS": "hdfs://namenode:9000",
                "YARN_CONF_yarn_resourcemanager_hostname": "resourcemanager",
                "YARN_CONF_yarn_nodemanager_resource_memory___mb": "2048",
                "YARN_CONF_yarn_nodemanager_resource_cpu___vcores": "2",
            },
            "depends_on": ["resourcemanager"],
            "networks": ["hadoop"],
        },
        "historyserver": {
            "image": _hadoop_image("historyserver"),
            "container_name": "historyserver",
            "restart": "unless-stopped",
            "ports": ["8188:8188"],
            "environment": {
                "SERVICE_PRECONDITION": "namenode:9000 namenode:9870 datanode:9864 resourcemanager:8088",
                "CORE_CONF_fs_defaultFS": "hdfs://namenode:9000",
            },
            "volumes": [
                "hadoop_historyserver:/hadoop/yarn/timeline",
            ],
            "depends_on": ["resourcemanager"],
            "networks": ["hadoop"],
        },
    },
    "volumes": {
        "hadoop_namenode": {},
        "hadoop_datanode": {},
        "hadoop_historyserver": {},
    },
    "networks": {
        "hadoop": {
            "driver": "bridge",
        },
    },
}


class YAMLGenerator:
    """
    Generates, validates, backs up, and regenerates docker-compose.yml
    for the Hadoop cluster.
    """

    def __init__(self, output_dir: Path = HADOOP_DIR):
        self.output_dir = output_dir
        self.compose_file = output_dir / "docker-compose.yml"
        self.backup_dir = output_dir / "backups"

    def ensure_directory(self) -> bool:
        """Create the output directory if it doesn't exist."""
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            logger.info(f"Directory ready: {self.output_dir}")
            return True
        except OSError as e:
            logger.error(f"Failed to create directory {self.output_dir}: {e}")
            return False

    def backup_existing(self) -> Optional[Path]:
        """Back up an existing docker-compose.yml. Returns backup path or None."""
        if not self.compose_file.exists():
            return None
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = self.backup_dir / f"docker-compose.yml.{timestamp}.bak"
        shutil.copy2(self.compose_file, backup_path)
        logger.info(f"Backed up existing compose file to: {backup_path}")
        return backup_path

    def generate(self, custom_config: Optional[dict] = None) -> bool:
        """
        Generate docker-compose.yml from template.
        Merges custom_config if provided.
        Returns True on success.
        """
        if not self.ensure_directory():
            return False

        # Back up if file already exists
        if self.compose_file.exists():
            self.backup_existing()

        config = COMPOSE_TEMPLATE.copy()
        if custom_config:
            self._deep_merge(config, custom_config)

        try:
            content = yaml.dump(config, default_flow_style=False, sort_keys=False, allow_unicode=True)
            with open(self.compose_file, "w", encoding="utf-8") as f:
                f.write(content)
            logger.info(f"Generated: {self.compose_file}")
            return True
        except Exception as e:
            logger.error(f"Failed to generate docker-compose.yml: {e}")
            return False

    def validate(self) -> Tuple[bool, str]:
        """
        Validate the docker-compose.yml:
        - File exists
        - Valid YAML
        - Contains required services
        Returns (is_valid, error_message).
        """
        if not self.compose_file.exists():
            return False, f"File not found: {self.compose_file}"

        try:
            with open(self.compose_file, "r", encoding="utf-8") as f:
                content = f.read()
            data = yaml.safe_load(content)
        except yaml.YAMLError as e:
            return False, f"Invalid YAML: {e}"
        except OSError as e:
            return False, f"Cannot read file: {e}"

        if not isinstance(data, dict):
            return False, "Root element must be a mapping."

        services = data.get("services", {})
        required = ["namenode", "datanode", "resourcemanager", "nodemanager"]
        missing = [svc for svc in required if svc not in services]
        if missing:
            return False, f"Missing required services: {', '.join(missing)}"

        # Validate each required service has image
        for svc in required:
            if "image" not in services.get(svc, {}):
                return False, f"Service '{svc}' missing 'image' field."

        return True, "Valid"

    def validate_and_regenerate_if_needed(self) -> Tuple[bool, str]:
        """
        Validate existing compose file; regenerate if invalid.
        Returns (success, message).
        """
        valid, msg = self.validate()
        if valid:
            return True, msg

        logger.warning(f"Invalid docker-compose.yml ({msg}) — regenerating.")
        success = self.generate()
        if not success:
            return False, "Failed to regenerate docker-compose.yml"

        valid2, msg2 = self.validate()
        if valid2:
            return True, "Regenerated successfully"
        return False, f"Regenerated file still invalid: {msg2}"

    def read_compose(self) -> Optional[dict]:
        """Read and parse the compose file. Returns dict or None."""
        try:
            with open(self.compose_file, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.error(f"Cannot read compose file: {e}")
            return None

    def get_service_image(self, service: str) -> Optional[str]:
        data = self.read_compose()
        if data:
            return data.get("services", {}).get(service, {}).get("image")
        return None

    def get_service_ports(self, service: str) -> List[str]:
        data = self.read_compose()
        if data:
            return data.get("services", {}).get(service, {}).get("ports", [])
        return []

    @staticmethod
    def _deep_merge(base: dict, override: dict):
        """Recursively merge override into base in place."""
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                YAMLGenerator._deep_merge(base[key], value)
            else:
                base[key] = value
