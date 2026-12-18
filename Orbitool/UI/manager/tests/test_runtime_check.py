"""The post-failure .NET runtime diagnosis and its prompt text.

There is no start-up preflight: when importing the UI raises a .NET load
failure, ``dotnet_runtime.diagnose_load_failure`` checks bundled files (missing,
damaged, Windows-blocked) and the machine.  The tests drive the real root-level
module with injected answers.
"""

from importlib import resources
import json
import sys

import pytest

import dotnet_runtime

# .NET Framework floor per target framework named in Python.Runtime.deps.json.
NETFX_FLOOR_BY_TARGET = {
    ".NETStandard,Version=v2.0/": 461808,
}


def _clear_files(monkeypatch):
    monkeypatch.setattr(dotnet_runtime, "missing_runtime_files", lambda: [])
    monkeypatch.setattr(dotnet_runtime, "blocked_runtime_files", lambda: [])


def test_netfx_floor_matches_pythonnet_target_framework():
    deps = resources.files("pythonnet") / "runtime" / "Python.Runtime.deps.json"
    target = json.loads(deps.read_text(encoding="utf-8"))["runtimeTarget"]["name"]

    assert target in NETFX_FLOOR_BY_TARGET, (
        f"pythonnet now targets {target!r}; review dotnet_runtime.MIN_NETFX_RELEASE")
    assert dotnet_runtime.MIN_NETFX_RELEASE == NETFX_FLOOR_BY_TARGET[target]


def test_dev_checkout_bundled_files_exist():
    assert dotnet_runtime.missing_runtime_files() == []


def test_netfx_missing_or_old_offers_download(monkeypatch):
    _clear_files(monkeypatch)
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
    _clear_files(monkeypatch)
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
    _clear_files(monkeypatch)
    monkeypatch.setattr(dotnet_runtime, "coreclr_available", lambda: False)
    problem = dotnet_runtime.load_failure(".net core")

    assert problem.title == "Orbitool needs .NET Runtime"
    assert "3.1" in problem.text
    assert problem.download_url == dotnet_runtime.CORE_DOWNLOAD_URL


def test_coreclr_available_falls_back_to_load_failure(monkeypatch):
    _clear_files(monkeypatch)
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

    class FileLoadException(Exception):
        pass

    assert dotnet_runtime.is_runtime_load_failure(FileLoadException("blocked"))
    assert not dotnet_runtime.is_runtime_load_failure(ValueError("unrelated"))


def test_unrelated_exception_is_not_handled():
    assert dotnet_runtime.diagnose_load_failure(
        ValueError("unrelated"), ".net framework") is None


def test_missing_bundled_files_are_reported_before_runtime_fallback(
        monkeypatch, tmp_path):
    monkeypatch.setattr(
        dotnet_runtime, "_package_dir", lambda package: tmp_path / package)
    monkeypatch.setattr(
        dotnet_runtime, "_readers_dir", lambda: tmp_path / "readers")

    problem = dotnet_runtime.load_failure(".net framework")

    assert problem.title == "Orbitool files are missing or damaged"
    assert problem.download_url is None
    assert "Python.Runtime.dll" in problem.text
    assert "ClrLoader.dll" in problem.text
    assert "ThermoFisher.CommonCore.RawFileReader.dll" in problem.text
    assert "(missing)" in problem.text
    assert "antivirus" in problem.text.lower()


def test_damaged_bundled_file_is_reported(monkeypatch, tmp_path):
    bad = tmp_path / "ThermoFisher.CommonCore.Data.dll"
    bad.write_text("not a dll", encoding="utf-8")
    monkeypatch.setattr(dotnet_runtime, "_required_paths", lambda: [bad])

    assert dotnet_runtime.missing_runtime_files() == [f"{bad} (damaged)"]
    problem = dotnet_runtime.load_failure(".net framework")
    assert problem.title == "Orbitool files are missing or damaged"
    assert "(damaged)" in problem.text


def test_blocked_bundled_file_is_reported(monkeypatch, tmp_path):
    if sys.platform != "win32":
        pytest.skip("Zone.Identifier streams are Windows-only")
    dll = tmp_path / "Python.Runtime.dll"
    dll.write_bytes(b"MZ" + b"\0" * 64)
    try:
        with open(f"{dll}:Zone.Identifier", "wb") as stream:
            stream.write(b"[ZoneTransfer]\r\nZoneId=3\r\n")
    except OSError as error:
        pytest.skip(f"cannot create Zone.Identifier stream: {error}")
    monkeypatch.setattr(dotnet_runtime, "_required_paths", lambda: [dll])

    assert dotnet_runtime.blocked_runtime_files() == [str(dll)]
    problem = dotnet_runtime.load_failure(".net framework")

    assert problem.title == "Windows blocked Orbitool files"
    assert problem.download_url is None
    assert "Unblock" in problem.text
    assert "0x80131515" in problem.text
    assert str(dll) in problem.text
    assert str(dll) in problem.reason


def test_blocked_exception_without_visible_zone_is_still_reported(monkeypatch):
    _clear_files(monkeypatch)
    exc = RuntimeError("Could not load file (Exception from HRESULT: 0x80131515)")

    problem = dotnet_runtime.diagnose_load_failure(exc, ".net framework")

    assert problem is not None
    assert problem.title == "Windows blocked Orbitool files"
    assert "0x80131515" in problem.text


def test_thermo_reader_dependency_failure_has_its_own_prompt(monkeypatch):
    _clear_files(monkeypatch)
    monkeypatch.setattr(
        dotnet_runtime, "netfx_release",
        lambda: dotnet_runtime.MIN_NETFX_RELEASE)
    exc = RuntimeError(
        "Could not load ThermoFisher.CommonCore.RawFileReader.dll")

    problem = dotnet_runtime.diagnose_load_failure(exc, ".net framework")

    assert problem is not None
    assert problem.title == "Orbitool could not load Thermo RAW reader"
    assert problem.reason == "thermo reader load failed"


def test_legacy_net_core_setting_migrates_to_netfx():
    from Orbitool.config import File

    assert File.model_validate(
        {"dotnet_driver": ".net core"}).dotnet_driver == ".net framework"
    assert File.model_validate({}).dotnet_driver == ".net framework"
