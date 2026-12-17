"""Detect the .NET runtime Orbitool needs before the UI imports pythonnet.

The UI import chain reaches the Thermo RAW reader, which imports ``clr`` at
start-up.  When the selected runtime (.NET Framework by default, or .NET Core)
is missing, that previously failed with an opaque pythonnet traceback; this
module checks the machine first and describes what to install.  Stdlib-only and
Qt-free so ``Main.py`` can call it before importing ``Orbitool.UI``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Driver = Literal[".net framework", ".net core"]

# Derived from pythonnet's Python.Runtime.deps.json target; test_runtime_check
# fails when a pythonnet upgrade changes it.
MIN_NETFX_RELEASE = 461808  # .NET Framework 4.7.2
MIN_CORE_VERSION = (3, 1)
NETFX_DOWNLOAD_URL = "https://dotnet.microsoft.com/en-us/download/dotnet-framework"
CORE_DOWNLOAD_URL = "https://dotnet.microsoft.com/en-us/download/dotnet"
_NETFX_REGISTRY_KEY = r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full"

_RUNTIME_LOAD_FAILURE_MARKERS = (
    "Failed to resolve Python.Runtime.Loader.Initialize",
    "Failed to initialize Python.Runtime.dll",
    "Failed to create a default .NET runtime",
    "Failed to create a .NET runtime",
    "Failed to find a suitable runtime",
    "Can not determine dotnet root",
    "Could not find a suitable hostfxr",
)


@dataclass(frozen=True)
class RuntimeRequirement:
    """A missing runtime and the prompt that explains how to get it."""

    title: str
    text: str
    button: str
    download_url: str
    reason: str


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


def check(driver: str) -> RuntimeRequirement | None:
    """Return the missing-runtime prompt for ``driver``, or None when usable."""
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
            button="Open download page",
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
        button="Open download page",
        download_url=NETFX_DOWNLOAD_URL,
        reason=f"netfx {found}",
    )


def is_runtime_load_failure(exc: BaseException) -> bool:
    """Whether ``exc``'s chain looks like pythonnet failing to load a runtime."""
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        text = str(current)
        if any(marker in text for marker in _RUNTIME_LOAD_FAILURE_MARKERS):
            return True
        current = current.__cause__ or current.__context__
    return False


def load_failure(driver: str) -> RuntimeRequirement:
    """The prompt for a runtime that passed the check but still failed to load."""
    if driver == ".net core":
        return RuntimeRequirement(
            title="Orbitool could not load .NET Runtime",
            text=(
                "Orbitool could not start the .NET runtime it is set to use "
                "(.NET Core).\n\n"
                "Install the latest .NET Runtime, then start Orbitool again."
            ),
            button="Open download page",
            download_url=CORE_DOWNLOAD_URL,
            reason="coreclr load failed",
        )
    return RuntimeRequirement(
        title="Orbitool could not load .NET Framework",
        text=(
            "Orbitool could not start .NET Framework, which it needs to read "
            "Thermo .RAW files.\n\n"
            "Make sure .NET Framework 4.7.2 or newer is installed and enabled, "
            "then start Orbitool again."
        ),
        button="Open download page",
        download_url=NETFX_DOWNLOAD_URL,
        reason="netfx load failed",
    )
