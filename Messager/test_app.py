"""Drives the real app through its keys. Run with: python -m pytest"""
import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

import Messager as M
import locksmith as kr

# Every shape older Windows console fonts can draw, beyond plain ASCII.
SAFE = set("▀▄█")


@pytest.fixture(autouse=True)
def alone(tmp_path, monkeypatch):
    """Never touch the real keys, settings or clipboard."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(M.clipboard, "copy", lambda text: False)
    monkeypatch.setattr(M.clipboard, "paste", lambda: None)
    monkeypatch.setattr(M, "home", lambda: tmp_path)


def drive(folder, steps, size=(120, 32), **options):
    async def run():
        app = M.build_app()(folder=folder, **options)
        async with app.run_test(size=size) as pilot:
            await pilot.pause(0.05)
            await steps(app, pilot)
    asyncio.run(run())


def screen(app):
    lines = app.screen._compositor.render_strips()
    return "\n".join("".join(seg.text for seg in line) for line in lines)


def test_lock_copy_and_unlock_with_whichever_key_fits(tmp_path):
    kr.generate(tmp_path / "private.key")
    kr.generate(tmp_path / "squad.key")

    async def steps(app, pilot):
        await pilot.press(*"hi", "ctrl+j", *"you", "enter")
        await pilot.pause(0.05)
        token = app.clipboard
        assert token == app.locked
        assert kr.unlock([app.key], token)[0] == "hi\nyou"
        await pilot.press("f4", "f2", "ctrl+v")
        await pilot.pause(0.8)
        assert app.key.name == "squad.key"
        assert app.opened == "hi\nyou" and "Opened with private.key" in screen(app)
        await pilot.press("enter")
        assert app.clipboard == "hi\nyou"
        await pilot.press("escape")
        await pilot.pause(0.05)
        assert app.opened == "" and "Paste a locked message above" in screen(app)
        await pilot.press("ctrl+z")
        await pilot.pause(0.05)
        assert app.opened == "hi\nyou"
    drive(tmp_path, steps)

    async def later(app, pilot):
        assert app.key.name == "squad.key"  # remembered
    drive(tmp_path, later)


def test_messages_that_will_not_open(tmp_path):
    kr.generate(tmp_path / "private.key")
    stranger = kr.lock(kr.Key(kr.Fernet.generate_key().decode(), "x.key"), "hi")

    async def steps(app, pilot):
        await pilot.press("f2")
        for text, answer in ((stranger, "None of your keys"), ("hello", "isn't a locked message"),
                             ("\u00e9\U0001f600", "isn't a locked message")):
            app.query_one("#token").text = text
            await pilot.pause(0.05)
            assert answer in screen(app) and app.opened == ""
    drive(tmp_path, steps)


def test_keys_page_never_replaces_a_key(tmp_path):
    first = kr.generate(tmp_path / "private.key").text
    friend = kr.Fernet.generate_key().decode()
    (tmp_path / "junk.key").write_text("nope")

    async def steps(app, pilot):
        await pilot.press("f3", "n", "escape")
        assert app.form is None and app.page == "keys"
        assert "junk.key" in screen(app)

        await pilot.press("n", *"private", "enter")
        await pilot.pause(0.05)
        assert "already exists" in screen(app) and app.form == "new"
        await pilot.press("escape", "n", *"../sneaky", "enter")
        await pilot.pause(0.05)
        assert "Use only letters" in screen(app)
        await pilot.press("escape", "a", *"Kai", "down")
        app.copy_to_clipboard(friend)
        await pilot.press("ctrl+v", "enter")
        await pilot.pause(0.05)
        assert app.form is None and app.key.name == "Kai.key"
        assert (tmp_path / "Kai.key").read_text() == friend
        await pilot.press("a", *"again", "down", "ctrl+v", "enter")
        await pilot.pause(0.05)
        assert "already have that key: Kai.key" in screen(app)
        await pilot.press("escape", "c")
        assert app.clipboard == friend
        await pilot.press("home", "up", "down")
        assert app.key is app.keys[app.query_one("#list").highlighted]
    drive(tmp_path, steps)
    assert (tmp_path / "private.key").read_text() == first
    assert not (tmp_path / "again.key").exists()


def test_first_start_without_a_key(tmp_path):
    async def steps(app, pilot):
        assert app.page == "keys"
        await pilot.press("n", "enter")
        await pilot.pause(0.05)
        assert (tmp_path / "private.key").exists()
        await pilot.press("f1", *"hey")
        await pilot.pause(0.05)
        assert kr.unlock(app.keys, app.locked)[0] == "hey"
    drive(tmp_path, steps)


def test_messages_from_elsewhere():
    key = kr.Key(kr.Fernet.generate_key().decode(), "a.key")
    token = kr.lock(key, "caf\u00e9 \U0001f600")
    wrapped = "`" + token[:40] + "\r\n  " + token[40:] + "`"
    assert kr.unlock([key], wrapped)[0] == "caf\u00e9 \U0001f600"
    assert kr.printable("a\x1b[2Jb\tc\n") == "a?[2Jb    c\n"


def test_same_key_same_picture():
    text = kr.Fernet.generate_key().decode()
    a, b = kr.Key(text, "mine.key"), kr.Key(text, "theirs.key")
    assert (a.picture, a.color) == (b.picture, b.color)
    assert len({str(kr.Key(kr.Fernet.generate_key().decode(), "x").picture) for _ in range(50)}) == 50


@pytest.mark.parametrize("size", [(160, 50), (120, 30), (80, 24), (60, 20), (30, 8), (10, 3)])
def test_every_page_draws_with_safe_letters(tmp_path, size):
    kr.generate(tmp_path / "private.key")

    async def steps(app, pilot):
        app.query_one("#message").text = "word " * 5000
        await pilot.pause(0.1)
        app.query_one("#token").text = app.locked
        for key in ("f1", "f2", "f3", "a", "f1", "escape", "f2"):
            await pilot.press(key)
            await pilot.pause(0.1)
            assert not {c for c in screen(app) if ord(c) > 126} - SAFE
    drive(tmp_path, steps, size)


def one_line(folder, *args):
    script = Path(__file__).with_name("Messager.py").resolve()
    return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, cwd=folder)


def test_one_line_mode(tmp_path):
    assert one_line(tmp_path, "-genkey").returncode == 0
    before = (tmp_path / "private.key").read_bytes()
    again = one_line(tmp_path, "--genkey")
    assert again.returncode == 1 and "already exists" in again.stdout
    assert (tmp_path / "private.key").read_bytes() == before
    bars, token, _ = one_line(tmp_path, "-encode", "hello there").stdout.splitlines()
    assert bars == "=" * 25
    assert one_line(tmp_path, "-decode", token).stdout.splitlines()[1] == "hello there"
    assert one_line(tmp_path, "-g", "-k", "other.key").returncode == 0
    wrong = one_line(tmp_path, "-d", token, "-k", "other.key")
    assert wrong.returncode == 1 and "Invalid Key or Message!" in wrong.stdout
    assert "not found" in one_line(tmp_path, "-e", "x", "-k", "missing.key").stdout
