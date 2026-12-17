"""The pre-flight .NET runtime check and its download prompt text.

The check runs before the UI imports pythonnet; these tests drive the real
root-level ``dotnet_runtime`` module with injected registry/runtime answers.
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
    monkeypatch.setattr(dotnet_runtime, "netfx_release", lambda: None)
    problem = dotnet_runtime.check(".net framework")

    assert problem is not None
    assert "4.7.2" in problem.text
    assert "not found" in problem.reason
    assert problem.download_url == dotnet_runtime.NETFX_DOWNLOAD_URL
    assert problem.button.startswith("Open ")

    monkeypatch.setattr(dotnet_runtime, "netfx_release", lambda: 378389)
    problem = dotnet_runtime.check(".net framework")
    assert problem is not None
    assert "found release 378389" in problem.reason


def test_netfx_minimum_release_is_accepted(monkeypatch):
    monkeypatch.setattr(
        dotnet_runtime, "netfx_release",
        lambda: dotnet_runtime.MIN_NETFX_RELEASE)
    assert dotnet_runtime.check(".net framework") is None

    monkeypatch.setattr(
        dotnet_runtime, "netfx_release",
        lambda: dotnet_runtime.MIN_NETFX_RELEASE - 1)
    assert dotnet_runtime.check(".net framework") is not None


def test_coreclr_missing_offers_download(monkeypatch):
    monkeypatch.setattr(dotnet_runtime, "coreclr_available", lambda: False)
    problem = dotnet_runtime.check(".net core")

    assert problem is not None
    assert "3.1" in problem.text
    assert problem.download_url == dotnet_runtime.CORE_DOWNLOAD_URL


def test_coreclr_available_is_accepted(monkeypatch):
    monkeypatch.setattr(dotnet_runtime, "coreclr_available", lambda: True)
    assert dotnet_runtime.check(".net core") is None


def test_runtime_load_failure_recognises_pythonnet_errors_in_chain():
    direct = RuntimeError(
        "Failed to resolve Python.Runtime.Loader.Initialize from x.dll")
    assert dotnet_runtime.is_runtime_load_failure(direct)

    wrapped = ValueError("outer")
    wrapped.__cause__ = RuntimeError(
        "Failed to create a default .NET runtime, which would have been netfx")
    assert dotnet_runtime.is_runtime_load_failure(wrapped)

    assert not dotnet_runtime.is_runtime_load_failure(ValueError("unrelated"))


def test_load_failure_prompt_matches_driver():
    netfx = dotnet_runtime.load_failure(".net framework")
    assert netfx.download_url == dotnet_runtime.NETFX_DOWNLOAD_URL
    assert "4.7.2" in netfx.text

    core = dotnet_runtime.load_failure(".net core")
    assert core.download_url == dotnet_runtime.CORE_DOWNLOAD_URL
