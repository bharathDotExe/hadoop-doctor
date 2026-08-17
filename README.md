# 🐘 Hadoop Doctor — One-Click Hadoop Installer

> Automates the complete installation of Apache Hadoop on Windows using WSL 2 and Docker Desktop.

![Python 3.12+](https://img.shields.io/badge/Python-3.12+-blue)
![PySide6](https://img.shields.io/badge/GUI-PySide6-green)
![Windows 10+](https://img.shields.io/badge/OS-Windows%2010%2B-blue)

---

## What It Does

Hadoop Doctor handles **everything** needed to run a full Hadoop cluster locally:

| Step | Action |
|------|--------|
| 1 | Check Windows compatibility (build 19041+) |
| 2 | Install WSL if missing |
| 3 | Update WSL kernel |
| 4 | Set WSL default to version 2 |
| 5 | Enable Hyper-V / VirtualMachinePlatform |
| 6 | Detect reboot requirement → auto-resume after reboot |
| 7 | Install Docker Desktop (if missing) |
| 8 | Start Docker Desktop & wait for daemon |
| 9 | Create `C:\hadoop-docker` directory |
| 10 | Generate `docker-compose.yml` (NameNode, DataNode, YARN, History) |
| 11 | Validate YAML — auto-regenerate if malformed |
| 12 | `docker compose up -d` |
| 13 | Verify all 4 containers running |
| 14 | Verify NameNode UI (`http://localhost:9870`) |
| 15 | Verify YARN UI (`http://localhost:8088`) |
| 16 | Generate HTML installation report |

---

## Requirements

- **Windows 10** build 19041+ or **Windows 11**
- **Python 3.12+**
- **Administrator privileges** (required for WSL/Hyper-V installation)
- **Internet connection** (for Docker image pulls)
- **4GB+ RAM** recommended (8GB+ ideal)
- **15GB+ free disk** space

---

## Quick Start

### 1. Install dependencies

```bat
cd hadoop-doctor
pip install -r requirements.txt
```

### 2. Run the GUI

```bat
python app.py
```

Click **"▶ Install Hadoop"** and let the installer handle everything.

### 3. Run headless (optional)

```bat
python app.py --headless
```

---

## CLI Options

```
python app.py              Launch GUI (default)
python app.py --headless   Headless installation mode
python app.py --verify     Verification checks only (no install)
python app.py --report     Generate report from last run
python app.py --reset      Reset installation state
python app.py --log-level DEBUG  Verbose logging
```

---

## Architecture

```
hadoop-doctor/
├── app.py                     Entry point + CLI
├── core/
│   ├── orchestrator.py        State machine — drives entire workflow
│   ├── command_runner.py      Executes PS/CMD/WSL commands with retry
│   ├── resume_manager.py      State persistence + post-reboot resume
│   ├── windows_manager.py     Windows OS checks, Hyper-V, ports
│   ├── wsl_manager.py         WSL install/configure/detect
│   ├── docker_manager.py      Docker Desktop + container management
│   ├── yaml_generator.py      docker-compose.yml generation + validation
│   ├── health_checker.py      HTTP checks on Hadoop UIs
│   ├── repair_engine.py       Self-healing rules + AI error analyzer
│   └── verifier.py            Structured verification checks
├── ui/
│   ├── main_window.py         Main GUI window (PySide6)
│   ├── progress_view.py       Step tracker + progress bar
│   └── log_view.py            Live terminal output panel
├── diagnostics/
│   └── report_generator.py   HTML/PDF report generation
├── templates/
│   └── docker-compose.yml    Reference template
├── tests/                     pytest test suite
├── logs/                      Installation logs (auto-created)
├── reports/                   HTML reports (auto-created)
└── requirements.txt
```

---

## State Machine

The installer uses a **persistent state machine** that survives reboots:

```
NOT_STARTED → PRECHECK → INSTALL_WSL → UPDATE_WSL → CONFIGURE_WSL2
    → ENABLE_HYPERV → REBOOT_REQUIRED → WAIT_FOR_REBOOT
    → CHECK_DOCKER → START_DOCKER → CREATE_DIRECTORY
    → GENERATE_COMPOSE → VALIDATE_COMPOSE → START_CLUSTER
    → VERIFY_CONTAINERS → VERIFY_HDFS → VERIFY_YARN → COMPLETE
```

State is persisted to `hadoop-doctor-state.json`. After reboot, the app re-registers itself
via Windows startup registry and resumes automatically.

---

## Self-Healing Rules

The Repair Engine automatically fixes:

| Problem | Fix |
|---------|-----|
| WSL not installed | `wsl --install` |
| WSL version != 2 | `wsl --set-default-version 2` |
| Docker not running | Launch Docker Desktop + wait |
| Container exited | Inspect logs → restart |
| Port conflict | Identify PID → stop process |
| Invalid compose YAML | Regenerate from template |
| Hyper-V disabled | Enable via PowerShell + bcdedit |
| Image pull failure | Retry with exponential backoff |

---

## Hadoop Cluster

The deployed cluster includes:

| Service | Port | URL |
|---------|------|-----|
| NameNode (HDFS UI) | 9870 | http://localhost:9870 |
| DataNode | 9864 | http://localhost:9864 |
| ResourceManager (YARN) | 8088 | http://localhost:8088 |
| NodeManager | 8042 | http://localhost:8042 |
| History Server | 8188 | http://localhost:8188 |

---

## Running Tests

```bat
pytest tests/ -v
```

---

## Building an Executable

```bat
pip install pyinstaller
python build.py --onefile
```

Output: `dist/HadoopDoctor.exe`

Or for a directory distribution (faster startup):
```bat
python build.py
```

---

## Logging

Each run creates a timestamped log in `logs/`:
```
logs/install-20260814-183014.log
```

---

## Report

After installation completes, an HTML report is generated in `reports/`:
```
reports/hadoop-doctor-report-20260814-183500.html
```

Contains: system info, completed steps, repairs applied, container status, cluster URLs.

---

## Troubleshooting

**"Docker daemon not responding"**
→ Open Docker Desktop manually and wait for it to fully initialize.

**"WSL 2 requires kernel update"**
→ Run: `wsl --update` in an admin PowerShell.

**"Port already in use"**
→ The repair engine will attempt to free the port. If it fails, manually stop the conflicting process:
```powershell
netstat -ano | findstr :9870
taskkill /F /PID <pid>
```

**"Hyper-V cannot be enabled"**
→ Ensure virtualization is enabled in your BIOS/UEFI firmware settings.

---

## License

MIT License — use freely for personal and commercial projects.
