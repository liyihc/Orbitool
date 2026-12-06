"""The failure path must never be hidden by a reporting failure.

These tests drive the extracted crash helper (`crash.py`, repo root) and the
logger through their public behaviour: the text that reaches the log, the one
native message box, and the quiet exit of a spawn child.  Reporting failures
(the log unwritable, stderr missing, the message box raising) must not escape.
"""

import subprocess
import sys
from pathlib import Path

import crash

ROOT = Path(__file__).resolve().parents[4]
ZH_MESSAGE = "页面文件太小，无法完成操作。"


def _zh_exc_info():
    try:
        raise OSError(ZH_MESSAGE)
    except OSError:
        return sys.exc_info()


def _record(monkeypatch, target, calls):
    def recorder(*args):
        calls.append(args)

    monkeypatch.setattr(crash, target, recorder)


def test_format_crash_text_keeps_localized_error_and_is_utf8():
    text = crash.format_crash_text(*_zh_exc_info())

    text.encode("utf-8")  # must not raise
    header, body = text.split("\n", 1)
    assert header  # timestamp
    assert body.startswith("Traceback (most recent call last):")
    assert ZH_MESSAGE in body
    assert "OSError" in body
    assert text.endswith("\n")


def test_format_crash_text_replaces_unencodable_characters():
    try:
        raise ValueError("bad \udcff name")
    except ValueError:
        exc_info = sys.exc_info()

    text = crash.format_crash_text(*exc_info)

    text.encode("utf-8")  # must not raise
    assert "\udcff" not in text
    assert "bad" in text and "name" in text


def test_spawn_child_detected_from_the_fork_argument():
    assert crash.is_spawn_child(["python", "-c", "x", "--multiprocessing-fork", "7"])
    assert not crash.is_spawn_child(["python", "Main.py"])


def test_spawn_child_detection_defaults_to_sys_argv(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["exe", "--multiprocessing-fork"])
    assert crash.is_spawn_child()


def test_spawn_child_detection_finds_the_fork_argument_in_orig_argv(
        monkeypatch):
    # A real spawn child on Python 3.14 can already have sys.argv rewritten to
    # the parent's argv; sys.orig_argv still carries the fork argument.
    monkeypatch.setattr(sys, "argv", ["Orbitool.exe"])
    monkeypatch.setattr(
        sys, "orig_argv", ["Orbitool.exe", "--multiprocessing-fork", "7"])

    assert crash.is_spawn_child()


def test_main_failure_logs_utf8_and_shows_one_message_naming_error_and_log(
        tmp_path, monkeypatch):
    log_path = tmp_path / "log.txt"
    messages = []
    _record(monkeypatch, "show_native_message", messages)

    exit_code = crash.handle_main_exception(*_zh_exc_info(), log_path=log_path)

    assert exit_code != 0
    logged = log_path.read_text(encoding="utf-8")
    assert "Traceback (most recent call last):" in logged
    assert ZH_MESSAGE in logged

    assert len(messages) == 1
    title, body = messages[0]
    assert title
    assert ZH_MESSAGE in body
    assert str(log_path) in body


def test_main_failure_never_raises_without_stderr(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "stderr", None)
    messages = []
    _record(monkeypatch, "show_native_message", messages)

    exit_code = crash.handle_main_exception(
        *_zh_exc_info(), log_path=tmp_path / "log.txt")

    assert exit_code != 0
    assert len(messages) == 1


def test_main_failure_never_raises_when_the_log_cannot_be_written(tmp_path, monkeypatch):
    unwritable = tmp_path / "a_directory"
    unwritable.mkdir()
    messages = []
    _record(monkeypatch, "show_native_message", messages)

    exit_code = crash.handle_main_exception(*_zh_exc_info(), log_path=unwritable)

    assert exit_code != 0
    assert len(messages) == 1


def test_main_failure_never_raises_when_the_message_box_fails(tmp_path):
    def broken_message(title, body):
        raise RuntimeError("no desktop")

    exit_code = crash.handle_main_exception(
        *_zh_exc_info(), log_path=tmp_path / "log.txt",
        message_func=broken_message)

    assert exit_code != 0
    assert "页面文件太小" in (tmp_path / "log.txt").read_text(encoding="utf-8")


def test_a_spawn_child_logs_quietly_without_a_message_box(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["exe", "--multiprocessing-fork"])
    messages = []
    _record(monkeypatch, "show_native_message", messages)
    log_path = tmp_path / "child.log"

    exit_code = crash.handle_main_exception(*_zh_exc_info(), log_path=log_path)

    assert exit_code != 0
    assert messages == []
    assert ZH_MESSAGE in log_path.read_text(encoding="utf-8")


def test_show_native_message_uses_exactly_one_message_box(monkeypatch):
    calls = []

    class FakeUser32:
        def MessageBoxW(self, hwnd, text, title, flags):
            calls.append((hwnd, text, title, flags))

    class FakeWindll:
        user32 = FakeUser32()

    monkeypatch.setattr(crash.ctypes, "windll", FakeWindll())

    crash.show_native_message("title", "body")

    assert calls == [(None, "body", "title", crash.MB_ICONERROR)]


def test_logger_without_stdout_attaches_no_console_handler():
    script = """
import sys, types
sys.modules["pytest"] = types.ModuleType("pytest")
sys.stdout = None

import logging
import Orbitool.logger as logger_module

handlers = logging.getLogger("Orbitool").handlers
assert not any(type(h) is logging.StreamHandler for h in handlers), handlers
logger_module.logger.error("Test", "boom")
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120)

    assert proc.returncode == 0, (
        f"logger import with sys.stdout=None failed\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")


def test_main_installs_the_child_log_sink_when_run_as_a_spawn_child(tmp_path):
    log_path = tmp_path / "main-child.log"
    script = f"""
import sys
sys.path.insert(0, {str(ROOT)!r})
import crash
crash.paths.LOG_PATH = {str(log_path)!r}
sys.argv = ["Main.py", "--multiprocessing-fork"]
import Main

assert sys.stderr is not None
sys.stderr.write("child stderr reached the log\\n")
sys.stderr.flush()
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120)

    assert proc.returncode == 0, (
        f"importing Main as a spawn child failed\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
    assert proc.stderr == ""
    assert "child stderr reached the log" in log_path.read_text(encoding="utf-8")


def test_spawn_child_writes_traceback_and_exits_quietly(tmp_path):
    log_path = tmp_path / "child.log"
    script = f"""
import sys
sys.path.insert(0, {str(ROOT)!r})
import crash

assert crash.is_spawn_child()
crash.install_child_logging({str(log_path)!r})
raise RuntimeError({ZH_MESSAGE!r})
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-c", script, "--multiprocessing-fork"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120)

    assert proc.returncode != 0
    assert proc.stdout == ""
    assert proc.stderr == ""
    logged = log_path.read_text(encoding="utf-8")
    assert "Traceback (most recent call last):" in logged
    assert ZH_MESSAGE in logged
