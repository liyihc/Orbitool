"""The post-failure .NET runtime diagnosis and its prompt text.

There is no start-up preflight: when importing the UI raises a pythonnet load
failure, ``dotnet_runtime.load_failure`` checks bundled files and the machine.
These tests drive the real root-level module with injected answers.
"""

from importlib import resources
import json

import dotnet_runtime

# .NET Framework floor per target framework named in Python.Runtime.deps.json.
NETFX_FLOOR_BY_TARGET = {
    ".NETStandard,Version=v2.0/": 461808,
}


def test_netfx_floor_matches_pythonnet_target_framework():
    deps = resources.files("pythonnet") / "runtime" / "Python.Runtime.deps.json"
    target = json.loads(deps.read_text(encoding="utf-8"))["runtimeTarget"]["name"]

    assert target in NETFX_FLOOR_BY_TARGET, (
        f"pythonnet now targets {target!r}; review dotnet_runtime.MIN_NETFX_RELEASE")
    assert dotnet_runtime.MIN_NETFX_RELEASE == NETFX_FLOOR_BY_TARGET[target]


def test_netfx_missing_or_old_offers_download(monkeypatch):
    monkeypatch.setattr(dotnet_runtime, "missing_runtime_files", lambda: [])
    monkeypatch.setattr(dotnet_runtime, "netfx_release", lambda: None)
    problem = dotnet_runtime.load_failure(".net framework")

    assert problem.title == "Orbitool needs .NET Framework"
    assert "4.7.2" in problem.text
    assert "not found" in problem.reason
    assert problem.download_url == dotnet_runtime.NETFX_DOWNLOAD_URL

    monkeypatch.setattr(dotnet_runtime, "netfx_release", lambda: 378389)
    problem = dotnet_runtime.load_failure(".net framework")
    assert problem is not None
    assert "found release 378389" in problem.reason


def test_netfx_old_is_reported_but_new_falls_back_to_load_failure(monkeypatch):
    monkeypatch.setattr(dotnet_runtime, "missing_runtime_files", lambda: [])
    monkeypatch.setattr(
        dotnet_runtime, "netfx_release",
        lambda: dotnet_runtime.MIN_NETFX_RELEASE - 1)
    assert dotnet_runtime.load_failure(".net framework").title == (
        "Orbitool needs .NET Framework")

    monkeypatch.setattr(
        dotnet_runtime, "netfx_release",
        lambda: dotnet_runtime.MIN_NETFX_RELEASE)
    problem = dotnet_runtime.load_failure(".net framework")
    assert problem.title == "Orbitool could not load .NET Framework"
    assert problem.download_url == dotnet_runtime.NETFX_DOWNLOAD_URL
    assert "antivirus" in problem.text.lower()
    assert problem.reason == "netfx load failed"


def test_coreclr_missing_offers_download(monkeypatch):
    monkeypatch.setattr(dotnet_runtime, "missing_runtime_files", lambda: [])
    monkeypatch.setattr(dotnet_runtime, "coreclr_available", lambda: False)
    problem = dotnet_runtime.load_failure(".net core")

    assert problem.title == "Orbitool needs .NET Runtime"
    assert "3.1" in problem.text
    assert problem.download_url == dotnet_runtime.CORE_DOWNLOAD_URL


def test_coreclr_available_falls_back_to_load_failure(monkeypatch):
    monkeypatch.setattr(dotnet_runtime, "missing_runtime_files", lambda: [])
    monkeypatch.setattr(dotnet_runtime, "coreclr_available", lambda: True)
    problem = dotnet_runtime.load_failure(".net core")

    assert problem.title == "Orbitool could not load .NET Runtime"
    assert problem.download_url == dotnet_runtime.CORE_DOWNLOAD_URL


def test_runtime_load_failure_recognises_pythonnet_errors_in_chain():
    direct = RuntimeError(
        "Failed to resolve Python.Runtime.Loader.Initialize from x.dll")
    assert dotnet_runtime.is_runtime_load_failure(direct)

    wrapped = ValueError("outer")
    wrapped.__cause__ = RuntimeError(
        "Failed to create a default .NET runtime, which would have been netfx")
    assert dotnet_runtime.is_runtime_load_failure(wrapped)

    assert not dotnet_runtime.is_runtime_load_failure(ValueError("unrelated"))


def test_missing_bundled_file_is_reported_before_runtime_fallback(
        monkeypatch, tmp_path):
    monkeypatch.setattr(
        dotnet_runtime, "_package_dir", lambda package: tmp_path / package)

    problem = dotnet_runtime.load_failure(".net framework")

    assert problem.title == "Orbitool files are missing"
    assert problem.download_url is None
    assert "Python.Runtime.dll" in problem.text
    assert "ClrLoader.dll" in problem.text
    assert "antivirus" in problem.text.lower()
