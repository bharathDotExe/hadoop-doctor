"""
Health Checker - Verifies Hadoop web UIs are accessible
and cluster is fully operational.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import requests

logger = logging.getLogger(__name__)

NAMENODE_UI = "http://localhost:9870"
YARN_UI = "http://localhost:8088"
HISTORY_UI = "http://localhost:8188"
DATANODE_UI = "http://localhost:9864"

ENDPOINTS = {
    "namenode_ui": NAMENODE_UI,
    "datanode_ui": DATANODE_UI,
    "yarn_ui": YARN_UI,
    "history_ui": HISTORY_UI,
}

HDFS_API = f"{NAMENODE_UI}/webhdfs/v1/?op=LISTSTATUS"
YARN_API = f"{YARN_UI}/ws/v1/cluster/info"


@dataclass
class HealthResult:
    name: str
    url: str
    reachable: bool = False
    status_code: int = 0
    response_time_ms: float = 0.0
    error: str = ""
    data: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.reachable and self.status_code == 200

    def __str__(self):
        icon = "✓" if self.ok else "✗"
        return f"{icon} {self.name}: {self.url} [{self.status_code}] {self.response_time_ms:.0f}ms"


class HealthChecker:
    """
    Performs HTTP health checks on Hadoop web interfaces.
    Supports retrying with configurable timeout.
    """

    DEFAULT_TIMEOUT = 10  # seconds per request
    MAX_WAIT = 300  # total wait time

    def __init__(self, docker_manager=None):
        self.docker_manager = docker_manager

    def check_endpoint(self, name: str, url: str, timeout: int = DEFAULT_TIMEOUT) -> HealthResult:
        """Perform a single HTTP GET check on a URL."""
        result = HealthResult(name=name, url=url)
        start = time.time()
        try:
            resp = requests.get(url, timeout=timeout, allow_redirects=True)
            result.response_time_ms = (time.time() - start) * 1000
            result.status_code = resp.status_code
            result.reachable = True
        except requests.exceptions.ConnectionError as e:
            result.error = f"Connection refused: {e}"
        except requests.exceptions.Timeout:
            result.error = f"Timeout after {timeout}s"
        except Exception as e:
            result.error = str(e)
        result.response_time_ms = result.response_time_ms or ((time.time() - start) * 1000)
        return result

    def check_all(self) -> Dict[str, HealthResult]:
        """Check all Hadoop endpoints. Returns dict of results."""
        results = {}
        for name, url in ENDPOINTS.items():
            results[name] = self.check_endpoint(name, url)
        return results

    def wait_for_namenode(
        self, timeout: int = MAX_WAIT, poll_interval: int = 10
    ) -> HealthResult:
        """Poll NameNode UI until it responds or timeout expires."""
        return self._wait_for_endpoint("namenode_ui", NAMENODE_UI, timeout, poll_interval)

    def wait_for_yarn(
        self, timeout: int = MAX_WAIT, poll_interval: int = 10
    ) -> HealthResult:
        """Poll YARN ResourceManager UI until ready."""
        return self._wait_for_endpoint("yarn_ui", YARN_UI, timeout, poll_interval)

    def _wait_for_endpoint(
        self, name: str, url: str, timeout: int, poll_interval: int
    ) -> HealthResult:
        deadline = time.time() + timeout
        attempt = 0
        last_result = HealthResult(name=name, url=url, error="Not started")

        logger.info(f"Waiting for {name} at {url} (max {timeout}s)...")
        while time.time() < deadline:
            attempt += 1
            result = self.check_endpoint(name, url)
            if result.ok:
                logger.info(f"  ✓ {name} is ready (attempt {attempt})")
                return result
            remaining = int(deadline - time.time())
            logger.info(f"  ⟳ {name} not ready [{result.status_code or result.error}] — retry in {poll_interval}s ({remaining}s left)")
            last_result = result

            # If we have Docker manager, also inspect container logs for errors
            if self.docker_manager and attempt % 3 == 0:
                svc = name.replace("_ui", "").replace("_", "")
                logs = self.docker_manager.get_container_logs(svc, tail=10)
                if "error" in logs.lower() or "exception" in logs.lower():
                    logger.warning(f"  ⚠ {svc} container errors detected in logs")

            time.sleep(poll_interval)

        last_result.error = f"Timed out after {timeout}s"
        return last_result

    def check_hdfs_api(self) -> HealthResult:
        """Check HDFS REST API (WebHDFS)."""
        result = self.check_endpoint("hdfs_api", HDFS_API)
        if result.ok:
            try:
                import json
                data = requests.get(HDFS_API, timeout=10).json()
                result.data = data
            except Exception:
                pass
        return result

    def check_yarn_api(self) -> HealthResult:
        """Check YARN REST API for cluster state."""
        result = self.check_endpoint("yarn_api", YARN_API)
        if result.ok:
            try:
                data = requests.get(YARN_API, timeout=10).json()
                cluster_info = data.get("clusterInfo", {})
                result.data = {
                    "state": cluster_info.get("state"),
                    "resourceManagerVersion": cluster_info.get("resourceManagerVersion"),
                    "haState": cluster_info.get("haState"),
                }
            except Exception:
                pass
        return result

    def get_cluster_status(self) -> Dict:
        """Return comprehensive cluster health status."""
        results = self.check_all()
        hdfs = self.check_hdfs_api()
        yarn = self.check_yarn_api()

        all_ok = all(r.ok for r in results.values())
        return {
            "overall_healthy": all_ok,
            "endpoints": {name: {"ok": r.ok, "status_code": r.status_code, "response_ms": r.response_time_ms, "error": r.error}
                          for name, r in results.items()},
            "hdfs_api": {"ok": hdfs.ok, "data": hdfs.data},
            "yarn_api": {"ok": yarn.ok, "data": yarn.data},
            "urls": {
                "namenode": NAMENODE_UI,
                "yarn": YARN_UI,
                "history": HISTORY_UI,
                "datanode": DATANODE_UI,
            },
        }
