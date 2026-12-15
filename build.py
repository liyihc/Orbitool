import contextlib
import subprocess
import sys
import zipfile
from pathlib import Path
from traceback import print_exc

import pytest

from Orbitool.version import VERSION
from tools import pyuic, setup
from tools.build_config import Config, read_config

try:
    import jedi
    assert False, "You should build in build environment"
except AssertionError:
    raise
except:
    pass


CWD = Path.cwd()
DIST_DIR = Path("dist")
EXE_DIR = DIST_DIR / "Orbitool"
ZIP_PATH = DIST_DIR / \
    f"Orbitool-{VERSION.replace('.','_')}.zip"
LOG_PATH = DIST_DIR / "build.log"
FAILURE_TAIL_LINES = 60


class BuildLog:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.file = path.open("w", encoding="utf-8", buffering=1)

    def stage(self, name, action):
        self.file.write(f"\n=== {name} ===\n")
        self.file.flush()
        with contextlib.redirect_stdout(self.file), contextlib.redirect_stderr(self.file):
            try:
                ok = action()
            except Exception:
                print_exc()
                ok = False
        self.file.flush()
        if ok:
            print(f"{name}: OK", flush=True)
            return True
        print(f"{name}: FAILED (full log: {self.path})", flush=True)
        with self.path.open(encoding="utf-8", errors="replace") as file:
            tail = file.readlines()[-FAILURE_TAIL_LINES:]
        print("".join(tail).rstrip(), flush=True)
        return False

    def close(self):
        self.file.close()


def run_pyuic(config: Config):
    pyuic.pyuic(CWD / "Orbitool/UI")
    return True


def run_compile(config: Config):
    try:
        for pyd in (CWD / "Orbitool").glob("**/*.pyd"):
            print("removing pyd", pyd)
            pyd.unlink()
        setup.main(CWD / "Orbitool")
    except:
        print_exc()
        return False
    return True


def run_test(config: Config):
    ret = pytest.main(["-c", "pytest.ini"])
    if ret != 0:
        print(f"pytest FAILED (exit {int(ret)}) - packaging stopped")
        return False
    print("pytest: OK (exit 0)")
    return True


def run_build(config: Config, log_file):
    if not config.upx_dir or not Path(config.upx_dir).exists():
        if not config.upx_dir:
            print("please provide upx path")
        else:
            print("cannot find upx path", config.upx_dir)
        return False
    upx = Path(config.upx_dir) / "upx.exe"
    if not upx.is_file():
        print("cannot find upx executable", upx)
        return False
    result = subprocess.run(
        [sys.executable, "-m", "PyInstaller", "main.spec", "--upx-dir", config.upx_dir, "-y"],
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    if result.returncode != 0:
        print(f"pyinstaller FAILED (exit {result.returncode}) - packaging stopped")
        return False
    exe = EXE_DIR / "Orbitool.exe"
    if not exe.is_file():
        print(f"pyinstaller did not produce {exe}")
        return False
    print(f"pyinstaller: OK ({exe})")
    return True


def run_package(config: Config):
    files = [path for path in EXE_DIR.glob("**/*") if path.is_file()]
    if not any(path.relative_to(EXE_DIR) == Path("Orbitool.exe") for path in files):
        print(f"missing Orbitool.exe in {EXE_DIR}")
        return False
    tmp_path = ZIP_PATH.with_name(ZIP_PATH.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp_path, "w") as file:
            for path in files:
                file.write(path, path.relative_to(EXE_DIR), zipfile.ZIP_DEFLATED)
        with zipfile.ZipFile(tmp_path) as file:
            if file.testzip() is not None:
                raise zipfile.BadZipFile("archive integrity check failed")
            if len(file.namelist()) != len(files):
                raise RuntimeError(f"packaged {len(file.namelist())} of {len(files)} files")
        tmp_path.replace(ZIP_PATH)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        print_exc()
        return False
    print(f"packaged {len(files)} files into {ZIP_PATH}")

    subprocess.Popen(
        f'explorer /select,"{ZIP_PATH.absolute()}"')
    return True


if __name__ == "__main__":
    exists, config = read_config()
    if not exists:
        print("build-config.json was created, please check it\n and rerun this script to continue")
        exit()
    log = BuildLog(LOG_PATH)
    print(f"building Orbitool {VERSION} (full log: {LOG_PATH})", flush=True)
    try:
        if config.compile:
            if not log.stage("pyuic", lambda: run_pyuic(config)):
                raise SystemExit(1)
            if not log.stage("compile", lambda: run_compile(config)):
                raise SystemExit(1)
        if config.test:
            if not log.stage("pytest", lambda: run_test(config)):
                raise SystemExit(1)
        if config.build:
            if not log.stage("pyinstaller", lambda: run_build(config, log.file)):
                raise SystemExit(1)
        if config.zip_file:
            if not log.stage("package", lambda: run_package(config)):
                raise SystemExit(1)
    finally:
        log.close()
