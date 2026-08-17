"""
build.py — One-command build script for HadoopDoctor.exe

Usage:
    python build.py              # Build onedir distribution (default, fast startup)
    python build.py --clean      # Remove build/ dist/ first, then build
    python build.py --installer  # Also create Inno Setup installer (needs ISCC on PATH)
    python build.py --zip        # Create distributable ZIP after build (default: yes)

Output:
    dist/HadoopDoctor/HadoopDoctor.exe    — runnable application folder
    installer/HadoopDoctor-v*.zip          — portable ZIP (no install needed)
    installer/HadoopDoctor-Setup-v*.exe   — installer (only with --installer)
"""

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

APP_DIR   = Path(__file__).parent.resolve()
DIST_DIR  = APP_DIR / "dist"
BUILD_DIR = APP_DIR / "build"
INST_DIR  = APP_DIR / "installer"
SPEC_FILE = APP_DIR / "HadoopDoctor.spec"
VERSION   = "1.0.0"


def clean():
    print("─── Cleaning build artefacts ───────────────────────────")
    for d in [DIST_DIR, BUILD_DIR]:
        if d.exists():
            shutil.rmtree(d)
            print(f"  Removed: {d}")
    print()


def build():
    print("─── Building HadoopDoctor.exe with PyInstaller ─────────")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        str(SPEC_FILE),
        "--noconfirm",
    ]
    result = subprocess.run(cmd, cwd=str(APP_DIR))
    if result.returncode not in (0, 1):   # PyInstaller exits 1 even on success (warns)
        # Check if the exe was actually produced
        exe = DIST_DIR / "HadoopDoctor" / "HadoopDoctor.exe"
        if not exe.exists():
            print("\n✗ Build FAILED — HadoopDoctor.exe not found in dist/")
            sys.exit(1)
    exe = DIST_DIR / "HadoopDoctor" / "HadoopDoctor.exe"
    if exe.exists():
        size_mb = exe.stat().st_size / (1024 * 1024)
        print(f"\n✓ Build complete:  {exe}  ({size_mb:.1f} MB)")
    else:
        print("\n✗ Build FAILED — HadoopDoctor.exe not found")
        sys.exit(1)


def create_zip():
    print("\n─── Creating distributable ZIP ─────────────────────────")
    INST_DIR.mkdir(exist_ok=True)
    src    = DIST_DIR / "HadoopDoctor"
    out    = INST_DIR / f"HadoopDoctor-v{VERSION}-Windows-x64.zip"
    skip   = {"logs", "reports"}

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in src.rglob("*"):
            # Skip runtime-generated folders
            parts = set(f.relative_to(src).parts)
            if parts & skip:
                continue
            if f.is_file():
                zf.write(f, f.relative_to(src))

    size_mb = out.stat().st_size / (1024 * 1024)
    print(f"  ✓ ZIP:  {out}  ({size_mb:.1f} MB)")
    return out


def build_installer():
    print("\n─── Building Inno Setup installer ──────────────────────")
    iscc = shutil.which("ISCC") or shutil.which("ISCC.exe")
    if not iscc:
        # Common install locations
        for candidate in [
            r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
            r"C:\Program Files\Inno Setup 6\ISCC.exe",
        ]:
            if Path(candidate).exists():
                iscc = candidate
                break
    if not iscc:
        print("  ⚠ Inno Setup not found — skipping installer.")
        print("    Install from: https://jrsoftware.org/isinfo.php")
        return
    INST_DIR.mkdir(exist_ok=True)
    result = subprocess.run([iscc, str(APP_DIR / "HadoopDoctor.iss")], cwd=str(APP_DIR))
    if result.returncode == 0:
        candidates = list(INST_DIR.glob("HadoopDoctor-Setup-*.exe"))
        if candidates:
            p = candidates[0]
            print(f"  ✓ Installer: {p}  ({p.stat().st_size/1024/1024:.1f} MB)")
    else:
        print("  ✗ Inno Setup build failed.")


def main():
    parser = argparse.ArgumentParser(description="Build HadoopDoctor.exe")
    parser.add_argument("--clean",     action="store_true", help="Clean before building")
    parser.add_argument("--installer", action="store_true", help="Build Inno Setup installer")
    parser.add_argument("--no-zip",    action="store_true", help="Skip ZIP creation")
    args = parser.parse_args()

    print("═" * 56)
    print("  🐘  HADOOP DOCTOR  —  Build Script")
    print("═" * 56)

    if args.clean:
        clean()

    build()

    if not args.no_zip:
        create_zip()

    if args.installer:
        build_installer()

    print("\n═" * 56)
    print("  Done!  Distributable files are in:  installer/")
    print("═" * 56)


if __name__ == "__main__":
    main()
