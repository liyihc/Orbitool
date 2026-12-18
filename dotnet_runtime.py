"""Diagnose the .NET runtime failure when the UI imports pythonnet.

The UI import chain reaches the Thermo RAW reader, which imports ``clr`` at
start-up.  When the selected runtime (.NET Framework, or .NET Core from an old
setting) or a bundled DLL is missing, damaged or blocked by Windows, that
previously failed with an opaque pythonnet traceback; on that failure this
module checks the bundled files and the machine and describes how to fix it.
There is no start-up preflight, so nothing runs on a healthy start.  Stdlib-only
and Qt-free so ``Main.py`` can use it without importing ``Orbitool.UI``.
"""
from __future__ import annotations

from dataclasses import dataclass
import importlib.util
from pathlib import Path
import sys
from typing import Literal

Driver = Literal[".net framework", ".net core"]

# Derived from pythonnet's Python.Runtime.deps.json target; test_runtime_check
# fails when a pythonnet upgrade changes it.
MIN_NETFX_RELEASE = 461808  # .NET Framework 4.7.2
MIN_CORE_VERSION = (3, 1)
NETFX_DOWNLOAD_URL = "https://dotnet.microsoft.com/en-us/download/dotnet-framework"
CORE_DOWNLOAD_URL = "https://dotnet.microsoft.com/en-us/download/dotnet"
_NETFX_REGISTRY_KEY = r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full"
_THERMO_DLLS = (
    "ThermoFisher.CommonCore.BackgroundSubtraction.dll",
    "ThermoFisher.CommonCore.Data.dll",
    "ThermoFisher.CommonCore.MassPrecisionEstimator.dll",
    "ThermoFisher.CommonCore.RawFileReader.dll",
)
_BLOCKED_HRESULT = "0x80131515"

_RUNTIME_LOAD_FAILURE_MARKERS = (
    "Failed to resolve Python.Runtime.Loader.Initialize",
    "Failed to initialize Python.Runtime.dll",
    "Failed to create a default .NET runtime",
    "Failed to create a .NET runtime",
    "Failed to find a suitable runtime",
    "Can not determine dotnet root",
    "Could not find a suitable hostfxr",
    _BLOCKED_HRESULT,
    # A missing/damaged Thermo reader DLL surfaces with this path in its error.
    "ThermoFisher.CommonCore",
)
_DOTNET_DLL_EXCEPTION_NAMES = (
    "FileLoadException",
    "FileNotFoundException",
    "BadImageFormatException",
)


@dataclass(frozen=True)
class RuntimeRequirement:
    """A failed .NET prerequisite and the prompt that explains how to fix it."""

    title: str
    text: str
    reason: str
    download_url: str | None = None


def netfx_release() -> int | None:
    """The installed .NET Framework 4.x ``Release`` value, or None if absent."""
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            _NETFX_REGISTRY_KEY,
            0,
            winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
        ) as key:
            value, _ = winreg.QueryValueEx(key, "Release")
        return int(value)
    except (OSError, TypeError, ValueError):
        return None


def _package_dir(package: str) -> Path | None:
    try:
        spec = importlib.util.find_spec(package)
    except Exception:
        return None
    if spec is None:
        return None
    locations = list(spec.submodule_search_locations or ())
    if locations:
        return Path(locations[0])
    if spec.origin:
        return Path(spec.origin).parent
    return None


def _readers_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "Orbitool" / "utils" / "readers"
    return Path(__file__).resolve().parent / "Orbitool" / "utils" / "readers"


def _required_paths() -> list[Path]:
    arch = "amd64" if sys.maxsize > 2**32 else "x86"
    pythonnet_dir = _package_dir("pythonnet") or Path("pythonnet")
    clr_loader_dir = _package_dir("clr_loader") or Path("clr_loader")
    paths = [
        pythonnet_dir / "runtime" / "Python.Runtime.dll",
        clr_loader_dir / "ffi" / "dlls" / arch / "ClrLoader.dll",
    ]
    readers = _readers_dir()
    paths.extend(readers / name for name in _THERMO_DLLS)
    return paths


def _file_problem(path: Path) -> str | None:
    try:
        if not path.is_file():
            return "missing"
        if path.stat().st_size < 2:
            return "damaged"
        with open(path, "rb") as file:
            if file.read(2) != b"MZ":
                return "damaged"
    except OSError:
        return "damaged"
    return None


def missing_runtime_files() -> list[str]:
    """Bundled .NET DLLs that are missing, empty or not a PE file."""
    missing = []
    for path in _required_paths():
        problem = _file_problem(path)
        if problem is not None:
            missing.append(f"{path} ({problem})")
    return missing


def _zone_id(path: Path) -> int | None:
    try:
        with open(f"{path}:Zone.Identifier", "rb") as stream:
            content = stream.read(4096).decode("ascii", "replace")
    except OSError:
        return None
    for line in content.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip().lower() == "zoneid":
            try:
                return int(value.strip())
            except ValueError:
                return None
    return None


def blocked_runtime_files() -> list[str]:
    """Bundled .NET DLLs marked as downloaded from the internet (MOTW)."""
    blocked = []
    for path in _required_paths():
        try:
            if not path.is_file():
                continue
        except OSError:
            continue
        zone = _zone_id(path)
        if zone is not None and zone >= 3:
            blocked.append(str(path))
    return blocked


def _missing_files_problem(missing: list[str]) -> RuntimeRequirement:
    files = "\n".join(f"  - {path}" for path in missing)
    return RuntimeRequirement(
        title="Orbitool files are missing or damaged",
        text=(
            "Orbitool cannot find or use files it needs to read Thermo .RAW "
            f"files:\n\n{files}\n\n"
            "This usually means antivirus software quarantined them or the "
            "Orbitool zip was not fully extracted.\n\n"
            "Re-extract the full zip (or restore the files and add the Orbitool "
            "folder to your antivirus exclusions), then start Orbitool again."
        ),
        reason=f"missing/damaged files: {', '.join(missing)}",
    )


def _blocked_files_problem(blocked: list[str]) -> RuntimeRequirement:
    files = "\n".join(f"  - {path}" for path in blocked)
    if not files:
        files = "  (a .NET DLL loaded by Orbitool)"
    return RuntimeRequirement(
        title="Windows blocked Orbitool files",
        text=(
            "Windows marked these files as downloaded from the internet and "
            "prevented .NET from loading them:\n\n"
            f"{files}\n\n"
            "Fix: right-click the Orbitool zip, open Properties, check "
            "\"Unblock\", apply, then extract it to a new folder and start "
            "Orbitool again.\n\n"
            "Or run this in PowerShell, then start Orbitool again:\n"
            "  Get-ChildItem -LiteralPath '<Orbitool folder>\\_internal' "
            "-Recurse -File | Unblock-File\n\n"
            f"(Error code {_BLOCKED_HRESULT})"
        ),
        reason=f"blocked files: {', '.join(blocked) or _BLOCKED_HRESULT}",
    )


def _thermo_problem() -> RuntimeRequirement:
    return RuntimeRequirement(
        title="Orbitool could not load Thermo RAW reader",
        text=(
            "Orbitool could not load its Thermo .RAW reader files "
            "(ThermoFisher.CommonCore.*.dll).\n\n"
            "Re-extract the full Orbitool zip to a new folder. If the files are "
            "present, check whether antivirus software quarantined or blocked "
            "them and add the Orbitool folder to your antivirus exclusions, "
            "then start Orbitool again.\n\n"
            "Details were written to log.txt next to Orbitool.exe."
        ),
        reason="thermo reader load failed",
    )


def coreclr_available() -> bool:
    """Whether a .NET runtime (Microsoft.NETCore.App >= 3.1) is installed."""
    try:
        from clr_loader.util.find import find_runtimes

        return any(
            spec.name == "Microsoft.NETCore.App"
            and spec.version_info[:2] >= MIN_CORE_VERSION
            for spec in find_runtimes()
        )
    except Exception:
        return False


def _missing_runtime_requirement(driver: str) -> RuntimeRequirement | None:
    """The runtime-install prompt for ``driver``, or None when usable."""
    if driver == ".net core":
        if coreclr_available():
            return None
        return RuntimeRequirement(
            title="Orbitool needs .NET Runtime",
            text=(
                "Orbitool is set to use .NET Core, but no usable .NET runtime "
                "(Microsoft.NETCore.App 3.1 or newer) was found.\n\n"
                "Install the latest .NET Runtime, then start Orbitool again."
            ),
            download_url=CORE_DOWNLOAD_URL,
            reason="coreclr not found",
        )

    release = netfx_release()
    if release is not None and release >= MIN_NETFX_RELEASE:
        return None
    found = f"found release {release}" if release is not None else "not found"
    return RuntimeRequirement(
        title="Orbitool needs .NET Framework",
        text=(
            "Orbitool needs .NET Framework 4.7.2 or newer to read Thermo .RAW "
            f"files, but a suitable version was not found ({found}).\n\n"
            "Install .NET Framework 4.8, then start Orbitool again."
        ),
        download_url=NETFX_DOWNLOAD_URL,
        reason=f"netfx {found}",
    )


def _exception_chain(exc: BaseException):
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _is_blocked_exception(exc: BaseException) -> bool:
    for current in _exception_chain(exc):
        if _BLOCKED_HRESULT in str(current):
            return True
        hresult = getattr(current, "HResult", None)
        if isinstance(hresult, int) and (hresult & 0xFFFFFFFF) == 0x80131515:
            return True
    return False


def _is_thermo_failure(exc: BaseException) -> bool:
    return any("ThermoFisher" in str(current) for current in _exception_chain(exc))


def is_runtime_load_failure(exc: BaseException) -> bool:
    """Whether ``exc``'s chain looks like pythonnet failing to load its DLLs."""
    for current in _exception_chain(exc):
        text = str(current)
        if any(marker in text for marker in _RUNTIME_LOAD_FAILURE_MARKERS):
            return True
        if type(current).__name__ in _DOTNET_DLL_EXCEPTION_NAMES:
            return True
    return False


def diagnose_load_failure(
    exc: BaseException, driver: str
) -> RuntimeRequirement | None:
    """Return a fix prompt if ``exc`` is a handled .NET load failure, else None."""
    if not is_runtime_load_failure(exc):
        return None
    return load_failure(driver, exc)


def load_failure(
    driver: str, exc: BaseException | None = None
) -> RuntimeRequirement:
    """The prompt after pythonnet failed to load; checks files then runtime."""
    missing = missing_runtime_files()
    if missing:
        return _missing_files_problem(missing)
    blocked = blocked_runtime_files()
    if blocked or (exc is not None and _is_blocked_exception(exc)):
        return _blocked_files_problem(blocked)
    problem = _missing_runtime_requirement(driver)
    if problem is not None:
        return problem
    if exc is not None and _is_thermo_failure(exc):
        return _thermo_problem()
    if driver == ".net core":
        return RuntimeRequirement(
            title="Orbitool could not load .NET Runtime",
            text=(
                "Orbitool could not start the .NET runtime it is set to use "
                "(.NET Core).\n\n"
                "Install the latest .NET Runtime. If it is already installed, "
                "check whether antivirus software quarantined files in the "
                "Orbitool folder or re-extract the zip, then start Orbitool again."
            ),
            download_url=CORE_DOWNLOAD_URL,
            reason="coreclr load failed",
        )
    return RuntimeRequirement(
        title="Orbitool could not load .NET Framework",
        text=(
            "Orbitool could not start .NET Framework, which it needs to read "
            "Thermo .RAW files.\n\n"
            "Make sure .NET Framework 4.7.2 or newer is installed and enabled. "
            "If it is already installed, check whether antivirus software "
            "quarantined files in the Orbitool folder or re-extract the zip, "
            "then start Orbitool again."
        ),
        download_url=NETFX_DOWNLOAD_URL,
        reason="netfx load failed",
    )
