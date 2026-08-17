"""
Orchestrator - The central state machine that drives the entire
Hadoop installation workflow. Coordinates all subsystems.
"""

import logging
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

from core.command_runner import CommandRunner
from core.docker_manager import DockerManager
from core.health_checker import HealthChecker
from core.repair_engine import RepairEngine
from core.resume_manager import InstallState, ResumeManager
from core.windows_manager import WindowsManager
from core.wsl_manager import WSLManager
from core.yaml_generator import YAMLGenerator

logger = logging.getLogger(__name__)

HADOOP_DIR = Path(r"C:\hadoop-docker")


class Orchestrator:
    """
    Drives the full installation workflow as a persistent state machine.

    Callbacks:
        on_state_change(state: str)
        on_progress(percent: int, message: str)
        on_output(text: str)
        on_complete(success: bool, summary: dict)
    """

    def __init__(
        self,
        on_state_change: Optional[Callable] = None,
        on_progress: Optional[Callable] = None,
        on_output: Optional[Callable] = None,
        on_complete: Optional[Callable] = None,
    ):
        self.on_state_change = on_state_change or (lambda s: None)
        self.on_progress = on_progress or (lambda p, m: None)
        self.on_output = on_output or (lambda t: None)
        self.on_complete = on_complete or (lambda ok, s: None)

        # Command runner (shared by all subsystems)
        self.runner = CommandRunner(output_callback=self._emit)

        # Subsystems
        self.resume = ResumeManager()
        self.windows = WindowsManager(self.runner)
        self.wsl = WSLManager(self.runner)
        self.docker = DockerManager(self.runner)
        self.yaml_gen = YAMLGenerator(HADOOP_DIR)
        self.health = HealthChecker(docker_manager=self.docker)
        self.repair = RepairEngine(
            runner=self.runner,
            wsl_manager=self.wsl,
            docker_manager=self.docker,
            windows_manager=self.windows,
            yaml_generator=self.yaml_gen,
            output_callback=self._emit,
        )

        self._running = False
        self._paused = False
        self._start_time: Optional[float] = None
        self.precheck_results: Dict = {}
        self.step_timings: Dict[str, float] = {}

    # ─── Output helpers ───────────────────────────────────────────────────────

    def _emit(self, message: str):
        ts = datetime.now().strftime("%H:%M:%S")
        formatted = f"[{ts}] {message}"
        logger.info(message)
        self.on_output(formatted)

    def _progress(self, percent: int, message: str):
        self.on_progress(percent, message)
        self._emit(f"Progress {percent}%: {message}")

    def _transition(self, new_state: str):
        self.resume.transition_to(new_state)
        self.on_state_change(new_state)
        pct = InstallState.progress_percent(new_state)
        self.on_progress(pct, new_state.replace("_", " ").title())

    # ─── Control ──────────────────────────────────────────────────────────────

    def start(self):
        """Begin or resume installation."""
        self._running = True
        self._paused = False
        self._start_time = self._start_time or time.time()
        self.resume.load()

        state = self.resume.current_state
        self._emit(f"Starting from state: {state}")

        if state in (InstallState.NOT_STARTED, InstallState.PRECHECK):
            self._run_from_beginning()
        elif state == InstallState.COMPLETE:
            self._emit("Installation already complete!")
            self.on_complete(True, self.resume.get_summary())
        elif state == InstallState.FAILED:
            self._emit("Previous run failed. Resetting and retrying...")
            self._run_from_beginning()
        else:
            # Resume from current state
            self._emit(f"Resuming from: {state}")
            self._run_state(state)

    def pause(self):
        self._paused = True
        self._emit("⏸ Installation paused.")

    def resume_run(self):
        self._paused = False
        self._emit("▶ Resuming installation...")
        self._run_state(self.resume.current_state)

    def stop(self):
        self._running = False
        self._emit("⏹ Installation stopped.")

    def _check_paused(self):
        """Block until unpaused (simple polling loop)."""
        while self._paused and self._running:
            time.sleep(0.5)

    # ─── Main state machine ───────────────────────────────────────────────────

    def _run_from_beginning(self):
        self._transition(InstallState.PRECHECK)
        self._run_state(InstallState.PRECHECK)

    def _run_state(self, state: str):
        """Dispatch to the handler for the given state."""
        STATE_HANDLERS = {
            InstallState.PRECHECK:          self._step_precheck,
            InstallState.INSTALL_WSL:       self._step_install_wsl,
            InstallState.UPDATE_WSL:        self._step_update_wsl,
            InstallState.CONFIGURE_WSL2:    self._step_configure_wsl2,
            InstallState.ENABLE_HYPERV:     self._step_enable_hyperv,
            InstallState.REBOOT_REQUIRED:   self._step_reboot_required,
            InstallState.WAIT_FOR_REBOOT:   self._step_wait_for_reboot,
            InstallState.CHECK_DOCKER:      self._step_check_docker,
            InstallState.START_DOCKER:      self._step_start_docker,
            InstallState.CREATE_DIRECTORY:  self._step_create_directory,
            InstallState.GENERATE_COMPOSE:  self._step_generate_compose,
            InstallState.VALIDATE_COMPOSE:  self._step_validate_compose,
            InstallState.START_CLUSTER:     self._step_start_cluster,
            InstallState.VERIFY_CONTAINERS: self._step_verify_containers,
            InstallState.VERIFY_HDFS:       self._step_verify_hdfs,
            InstallState.VERIFY_YARN:       self._step_verify_yarn,
            InstallState.COMPLETE:          self._step_complete,
        }
        if not self._running:
            return

        handler = STATE_HANDLERS.get(state)
        if handler:
            step_start = time.time()
            try:
                handler()
                self.step_timings[state] = time.time() - step_start
            except Exception as e:
                logger.exception(f"Unhandled exception in state {state}: {e}")
                self._fail(state, str(e))
        else:
            self._emit(f"No handler for state: {state}")

    def _next(self, state: str):
        """Transition to next state and run it."""
        self._check_paused()
        if not self._running:
            return
        self._transition(state)
        self._run_state(state)

    def _fail(self, state: str, error: str):
        self._emit(f"✗ FAILED at {state}: {error}")
        self.resume.mark_failed(state, error)
        self.on_state_change(InstallState.FAILED)
        self.on_complete(False, self.resume.get_summary())

    # ─── Step implementations ─────────────────────────────────────────────────

    def _step_precheck(self):
        self._emit("=== SYSTEM PRECHECK ===")
        checks = {}

        # Windows version
        self._emit("Checking Windows compatibility...")
        win_info = self.windows.get_windows_version()
        compatible = self.windows.is_windows_10_or_later()
        checks["windows"] = {"info": win_info, "compatible": compatible}
        if not compatible:
            self._fail(InstallState.PRECHECK, "Windows 10 build 19041+ required.")
            return
        self._emit(f"  ✓ Windows: {win_info.get('caption', 'Windows')} (Build {win_info.get('build_number', '?')})")

        # Admin check
        is_admin = self.windows.is_admin()
        checks["admin"] = is_admin
        if not is_admin:
            self._emit("  ⚠ Not running as administrator — WSL/Hyper-V steps may need elevation.")
            self._emit("    Tip: Right-click the app → 'Run as administrator' for best results.")
        else:
            self._emit("  ✓ Running as administrator")

        # RAM
        ram = self.windows.get_total_ram_gb()
        checks["ram_gb"] = ram
        if ram < 4:
            self._emit(f"  ⚠ Low RAM: {ram}GB (4GB+ recommended)")
        else:
            self._emit(f"  ✓ RAM: {ram}GB")

        # Disk space
        disk = self.windows.get_free_disk_gb()
        checks["disk_gb"] = disk
        if disk < 10:
            self._emit(f"  ⚠ Low disk space: {disk}GB free (10GB+ recommended)")
        else:
            self._emit(f"  ✓ Free disk: {disk}GB")

        # Virtualization
        virt = self.windows.is_virtualization_enabled()
        checks["virtualization"] = virt
        self._emit(f"  {'✓' if virt else '⚠'} CPU Virtualization: {'Enabled' if virt else 'Disabled (enable in BIOS)'}")

        # Hyper-V
        hyperv = self.windows.is_hyperv_enabled()
        checks["hyperv"] = hyperv
        self._emit(f"  {'✓' if hyperv else '⚠'} Hyper-V: {'Enabled' if hyperv else 'Not enabled'}")

        # Internet — warn but don't hard-fail; Docker pull will surface the real error
        self._emit("  Checking internet connectivity...")
        internet = self.windows.check_internet()
        checks["internet"] = internet
        if not internet:
            self._emit("  ⚠ Internet connectivity check inconclusive (firewall may block probes).")
            self._emit("    Will attempt installation anyway — Docker will fail if truly offline.")
        else:
            self._emit("  ✓ Internet connectivity confirmed")

        # Ports
        self._emit("  Checking required ports...")
        port_status = self.windows.check_ports()
        checks["ports"] = port_status
        occupied = {p: pid for p, pid in port_status.items() if pid is not None}
        if occupied:
            for port, pid in occupied.items():
                self._emit(f"  ⚠ Port {port} occupied by PID {pid}")
        else:
            self._emit("  ✓ All required ports are free")

        # WSL status — all queries go through PowerShell to avoid UTF-16LE encoding issues
        self._emit("  Checking WSL...")
        wsl_installed = self.runner.run_powershell(
            "Get-Command wsl.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name",
            timeout=10,
        ).stdout.strip() != ""

        wsl_version = None
        wsl_distros = []
        if wsl_installed:
            wsl_version = self.wsl.get_wsl_version()
            wsl_distros = self.wsl.list_distributions()

        wsl_status = {
            "installed": wsl_installed,
            "default_version": wsl_version,
            "is_wsl2": wsl_version == 2,
            "distributions": wsl_distros,
            "has_distributions": len(wsl_distros) > 0,
        }
        checks["wsl"] = wsl_status
        if wsl_installed:
            self._emit(f"  ✓ WSL: Installed (version {wsl_version}, {len(wsl_distros)} distribution(s))")
            for d in wsl_distros:
                self._emit(f"    • {d.get('name')} [{d.get('state')}] v{d.get('version')}")
        else:
            self._emit("  ✗ WSL: Not installed")

        # Docker status
        docker_installed = self.docker.is_docker_installed()
        checks["docker_installed"] = docker_installed
        self._emit(f"  {'✓' if docker_installed else '✗'} Docker: {'Installed' if docker_installed else 'Not installed'}")

        self.precheck_results = checks
        self.resume.set_metadata("precheck", checks)
        self._emit("=== PRECHECK COMPLETE ===")

        # Determine next state
        if not wsl_status["installed"]:
            self._next(InstallState.INSTALL_WSL)
        elif not wsl_status["is_wsl2"]:
            self._next(InstallState.UPDATE_WSL)
        elif not hyperv:
            self._next(InstallState.ENABLE_HYPERV)
        elif not docker_installed:
            self._next(InstallState.CHECK_DOCKER)
        else:
            self._next(InstallState.CHECK_DOCKER)

    def _step_install_wsl(self):
        self._emit("=== INSTALLING WSL ===")
        result = self.wsl.install_wsl()
        if not result.success:
            analysis = self.repair.analyze_error("wsl --install", result.stderr, result.stdout)
            self._emit(f"  AI: {analysis['probable_cause']} ({analysis['confidence']:.0%})")
            if not analysis.get("auto_repair_success"):
                self._fail(InstallState.INSTALL_WSL, result.stderr or result.error_message)
                return
        self._emit("  ✓ WSL installed")
        self.resume.record_repair("WSL installed via wsl --install")
        self._next(InstallState.UPDATE_WSL)

    def _step_update_wsl(self):
        self._emit("=== UPDATING WSL ===")
        result = self.wsl.update_wsl()
        if result.success:
            self._emit("  ✓ WSL updated")
        else:
            self._emit(f"  ⚠ WSL update failed (non-critical): {result.stderr}")
        self._next(InstallState.CONFIGURE_WSL2)

    def _step_configure_wsl2(self):
        self._emit("=== CONFIGURING WSL DEFAULT VERSION ===")
        if self.wsl.is_wsl2_configured():
            self._emit("  ✓ WSL already set to version 2")
        else:
            result = self.wsl.set_default_version_2()
            if not result.success:
                self._emit(f"  ⚠ Could not set WSL 2: {result.stderr}")
                self.repair.fix_wsl_wrong_version()
            else:
                self._emit("  ✓ WSL default version set to 2")
                self.resume.record_repair("WSL default version set to 2")

        # Check if Hyper-V needs enabling
        if not self.windows.is_hyperv_enabled():
            self._next(InstallState.ENABLE_HYPERV)
        elif self.windows.is_reboot_pending():
            self._next(InstallState.REBOOT_REQUIRED)
        else:
            self._next(InstallState.CHECK_DOCKER)

    def _step_enable_hyperv(self):
        self._emit("=== ENABLING HYPER-V ===")
        if self.windows.is_hyperv_enabled():
            self._emit("  ✓ Hyper-V already enabled")
        else:
            if not self.windows.is_admin():
                self._emit("  ⚠ Not running as administrator — cannot enable Hyper-V automatically.")
                self._emit("    Docker Desktop may still work if WSL 2 backend is configured.")
                self._emit("    Continuing without Hyper-V — will verify Docker works directly.")
                # Don't fail — Docker Desktop with WSL 2 backend doesn't strictly need Hyper-V
                self._next(InstallState.CHECK_DOCKER)
                return
            result = self.windows.enable_hyperv()
            if not result.success:
                # Try bcdedit
                self.repair.fix_hypervisor_disabled()
            else:
                self._emit("  ✓ Hyper-V enabled")
                self.resume.record_repair("Hyper-V enabled")

            vmp = self.windows.enable_virtual_machine_platform()
            if vmp.success:
                self._emit("  ✓ VirtualMachinePlatform enabled")

        self._next(InstallState.REBOOT_REQUIRED)

    def _step_reboot_required(self):
        self._emit("=== REBOOT REQUIRED ===")
        self._emit("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
        self._emit("  ⚠  A SYSTEM REBOOT IS REQUIRED")
        self._emit("")
        self._emit("  Windows needs to restart to finish enabling WSL 2 and Hyper-V.")
        self._emit("")
        self._emit("  WHAT TO DO:")
        self._emit("  1.  Save all your open work.")
        self._emit("  2.  Click 'Reboot Now' in the dialog — or reboot from the Start menu.")
        self._emit("  3.  After Windows restarts, re-open Hadoop Doctor.")
        self._emit("  4.  Click 'Install Hadoop' — the installer will resume automatically.")
        self._emit("")
        self._emit("  ⚠  Do NOT skip the reboot — Docker requires it to start correctly.")
        self._emit("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")

        self.resume.set_reboot_pending("WSL/Hyper-V configuration requires reboot")
        self.resume.transition_to(InstallState.WAIT_FOR_REBOOT)

        # Register autostart so the app relaunches after reboot
        executable = sys.executable
        if not getattr(sys, "frozen", False):
            app_script = Path(__file__).parent.parent / "app.py"
            executable = f'"{sys.executable}" "{app_script}"'
        self.resume.register_autostart(executable)
        self._emit("  ✓ Registered autostart — app will reopen after reboot.")

        # Notify UI (triggers the reboot dialog)
        self.on_state_change(InstallState.REBOOT_REQUIRED)
        self.on_complete(False, {"reboot_required": True, **self.resume.get_summary()})

    def _step_wait_for_reboot(self):
        """Called on resume after reboot."""
        self._emit("=== POST-REBOOT RESUME ===")
        self.resume.clear_reboot_pending()
        self.resume.remove_autostart()
        self._emit("  ✓ System rebooted successfully")
        self._next(InstallState.CHECK_DOCKER)

    def _step_check_docker(self):
        self._emit("=== CHECKING DOCKER ===")
        if not self.docker.is_docker_installed():
            self._emit("  Docker Desktop not found — installing...")
            self._next(InstallState.CHECK_DOCKER)  # will fall through to install
            result = self.docker.install_docker_desktop()
            if not result.success:
                self._fail(InstallState.CHECK_DOCKER,
                           f"Docker installation failed: {result.stderr}")
                return
            self._emit("  ✓ Docker Desktop installed")
            self.resume.record_repair("Docker Desktop installed")
        else:
            self._emit("  ✓ Docker Desktop is installed")

        version = self.docker.get_docker_version()
        if version:
            self._emit(f"  Docker version: {version}")
        self.resume.set_metadata("docker_version", version)

        self._next(InstallState.START_DOCKER)

    def _step_start_docker(self):
        self._emit("=== STARTING DOCKER ===")
        if self.docker.is_docker_running():
            self._emit("  ✓ Docker daemon is already running")
        else:
            self._emit("  Starting Docker Desktop...")
            success = self.docker.start_docker_desktop()
            if not success:
                # Attempt repair
                repaired = self.repair.fix_docker_not_running()
                if not repaired:
                    self._fail(InstallState.START_DOCKER,
                               "Docker daemon failed to start after multiple attempts.")
                    return
        self._emit("  ✓ Docker daemon is running")
        self._next(InstallState.CREATE_DIRECTORY)

    def _step_create_directory(self):
        self._emit(f"=== CREATING {HADOOP_DIR} ===")
        if self.yaml_gen.ensure_directory():
            self._emit(f"  ✓ Directory ready: {HADOOP_DIR}")
        else:
            self._fail(InstallState.CREATE_DIRECTORY,
                       f"Could not create {HADOOP_DIR}")
            return
        self._next(InstallState.GENERATE_COMPOSE)

    def _step_generate_compose(self):
        self._emit("=== GENERATING docker-compose.yml ===")
        backup = self.yaml_gen.backup_existing()
        if backup:
            self._emit(f"  Backed up existing file to: {backup}")

        success = self.yaml_gen.generate()
        if not success:
            self._fail(InstallState.GENERATE_COMPOSE,
                       "Failed to generate docker-compose.yml")
            return
        self._emit(f"  ✓ Generated: {self.yaml_gen.compose_file}")
        self._next(InstallState.VALIDATE_COMPOSE)

    def _step_validate_compose(self):
        self._emit("=== VALIDATING docker-compose.yml ===")
        valid, msg = self.yaml_gen.validate()
        if not valid:
            self._emit(f"  ✗ Invalid: {msg} — attempting repair")
            valid2, msg2 = self.yaml_gen.validate_and_regenerate_if_needed()
            if not valid2:
                self._fail(InstallState.VALIDATE_COMPOSE, msg2)
                return
            self._emit(f"  ✓ Repaired and valid")
            self.resume.record_repair("docker-compose.yml regenerated")
        else:
            self._emit("  ✓ docker-compose.yml is valid")
        self._next(InstallState.START_CLUSTER)

    def _step_start_cluster(self):
        self._emit("=== STARTING HADOOP CLUSTER ===")

        # First pull images (allow failure if already cached)
        self._emit("  Pulling Docker images...")
        pull_result = self.docker.compose_pull(HADOOP_DIR)
        if not pull_result.success:
            self._emit(f"  ⚠ Image pull failed (will try with compose up): {pull_result.stderr}")
            analysis = self.repair.analyze_error(
                "docker compose pull", pull_result.stderr, pull_result.stdout
            )
            self._emit(f"  AI: {analysis['probable_cause']}")

        # docker compose up -d
        self._emit("  Running: docker compose up -d")
        up_result = self.docker.compose_up(HADOOP_DIR, detach=True)

        if not up_result.success:
            analysis = self.repair.analyze_error(
                "docker compose up -d", up_result.stderr, up_result.stdout
            )
            self._emit(f"  AI Analysis: {analysis['probable_cause']} ({analysis['confidence']:.0%})")
            self._emit(f"  Suggested Fix: {analysis['recommended_fix']}")

            if analysis.get("auto_repair_success"):
                # Retry after repair
                self._emit("  Retrying docker compose up -d after repair...")
                up_result = self.docker.compose_up(HADOOP_DIR, detach=True)
                if not up_result.success:
                    self._fail(InstallState.START_CLUSTER,
                               up_result.stderr or up_result.error_message)
                    return
            else:
                self._fail(InstallState.START_CLUSTER,
                           up_result.stderr or up_result.error_message)
                return

        self._emit("  ✓ docker compose up -d completed")
        self._next(InstallState.VERIFY_CONTAINERS)

    def _step_verify_containers(self):
        self._emit("=== VERIFYING CONTAINERS ===")
        self._emit("  Waiting 20s for containers to initialize...")
        time.sleep(20)

        container_status = self.docker.verify_hadoop_containers()
        all_running = True

        for name, running in container_status.items():
            icon = "✓" if running else "✗"
            self._emit(f"  {icon} {name}: {'running' if running else 'NOT running'}")
            if not running:
                all_running = False
                # Attempt repair
                self._emit(f"  Attempting to fix {name}...")
                fixed = self.repair.fix_container_exited(name)
                if fixed:
                    self.resume.record_repair(f"Restarted container: {name}")
                    time.sleep(10)
                    if self.docker.is_container_running(name):
                        self._emit(f"  ✓ {name} recovered")
                        all_running = True  # update
                    else:
                        logs = self.docker.get_container_logs(name)
                        analysis = self.repair.analyze_error(
                            f"docker start {name}", logs, ""
                        )
                        self._emit(f"  AI: {analysis['probable_cause']}")
                        self._fail(InstallState.VERIFY_CONTAINERS,
                                   f"Container {name} still not running after repair.")
                        return

        if not all_running:
            self._fail(InstallState.VERIFY_CONTAINERS,
                       "One or more containers failed to start.")
            return

        self._emit("  ✓ All containers running")
        self._next(InstallState.VERIFY_HDFS)

    def _step_verify_hdfs(self):
        self._emit("=== VERIFYING HDFS (NameNode UI) ===")
        self._emit(f"  Waiting for NameNode UI at http://localhost:9870 ...")
        result = self.health.wait_for_namenode(timeout=300, poll_interval=10)

        if result.ok:
            self._emit(f"  ✓ NameNode UI is accessible ({result.response_time_ms:.0f}ms)")
        else:
            self._emit(f"  ✗ NameNode UI not available: {result.error}")
            # Try to inspect and restart
            logs = self.docker.get_container_logs("namenode", tail=30)
            self._emit("  NameNode logs:")
            for line in logs.splitlines()[-10:]:
                self._emit(f"    {line}")
            analysis = self.repair.analyze_error("namenode health check", logs, "")
            self._emit(f"  AI: {analysis['probable_cause']}")

            self.docker.restart_container("namenode")
            time.sleep(15)
            result2 = self.health.check_endpoint("namenode_ui", "http://localhost:9870")
            if not result2.ok:
                self._fail(InstallState.VERIFY_HDFS,
                           "NameNode UI not accessible after restart.")
                return

        self._next(InstallState.VERIFY_YARN)

    def _step_verify_yarn(self):
        self._emit("=== VERIFYING YARN (ResourceManager UI) ===")
        self._emit("  Waiting for YARN UI at http://localhost:8088 ...")
        result = self.health.wait_for_yarn(timeout=300, poll_interval=10)

        if result.ok:
            self._emit(f"  ✓ YARN ResourceManager UI is accessible ({result.response_time_ms:.0f}ms)")
            # Also check API
            yarn_api = self.health.check_yarn_api()
            if yarn_api.ok:
                state = yarn_api.data.get("state", "unknown")
                self._emit(f"  ✓ YARN cluster state: {state}")
        else:
            self._emit(f"  ✗ YARN UI not available: {result.error}")
            logs = self.docker.get_container_logs("resourcemanager", tail=30)
            analysis = self.repair.analyze_error("yarn health check", logs, "")
            self._emit(f"  AI: {analysis['probable_cause']}")

            self.docker.restart_container("resourcemanager")
            time.sleep(15)
            result2 = self.health.check_endpoint("yarn_ui", "http://localhost:8088")
            if not result2.ok:
                self._fail(InstallState.VERIFY_YARN,
                           "YARN UI not accessible after restart.")
                return

        self._next(InstallState.COMPLETE)

    def _step_complete(self):
        self._emit("=== ✓ INSTALLATION COMPLETE ===")
        elapsed = time.time() - (self._start_time or time.time())
        elapsed_str = f"{int(elapsed // 60)}m {int(elapsed % 60)}s"
        self.resume.set_metadata("completed_at", datetime.now().isoformat())
        self.resume.set_metadata("total_duration", elapsed_str)

        cluster_status = self.health.get_cluster_status()
        self.resume.set_metadata("cluster_status", cluster_status)

        self._emit(f"  Total time: {elapsed_str}")
        self._emit("  URLs:")
        self._emit("    NameNode UI  → http://localhost:9870")
        self._emit("    YARN UI      → http://localhost:8088")
        self._emit("    History UI   → http://localhost:8188")
        self._emit("    DataNode UI  → http://localhost:9864")
        self._emit("")
        self._emit("  Hadoop cluster is fully operational! 🎉")

        summary = self.resume.get_summary()
        summary["cluster_urls"] = cluster_status.get("urls", {})
        summary["repairs_applied"] = self.resume.get_repairs()
        summary["elapsed"] = elapsed_str

        self.resume.transition_to(InstallState.COMPLETE)
        self.on_complete(True, summary)

    # ─── Utility ──────────────────────────────────────────────────────────────

    def get_elapsed(self) -> str:
        if not self._start_time:
            return "0s"
        elapsed = time.time() - self._start_time
        return f"{int(elapsed // 60)}m {int(elapsed % 60)}s"

    def get_current_state(self) -> str:
        return self.resume.current_state

    def retry_failed_step(self):
        """Retry from the last failed state."""
        failed = self.resume._state.get("failed_steps", [])
        if failed:
            last_failed = failed[-1]
            self._emit(f"Retrying from: {last_failed}")
            self.resume._state["current_state"] = last_failed
            self.resume.save()
            self._running = True
            self._run_state(last_failed)
        else:
            self._emit("No failed steps to retry.")
