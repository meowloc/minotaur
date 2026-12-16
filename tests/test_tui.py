"""Тесты отзывчивого интерфейса сетевой игры."""

from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from minotaur.tui.keyboard import parse_keys
from minotaur.tui.online import LineInput, compose, render_chat


class FakeClient:
    """Клиент с историей чата без сети."""

    player_id = "me"
    lobby = {"players": {"me": "Аня", "ally": "Боря"}}
    messages = [{"from": None, "message": "Боря вошёл"},
                {"from": "ally", "message": "привет"},
                {"from": "me", "message": "го"}]


def test_parse_keys():
    assert parse_keys("\x1b[Aw\x1bOD\rж\x7f\x1b[3~\x1bb\x1b") == [
        "up", "w", "left", "enter", "ж", "backspace", "esc", "b", "esc"]


def test_line_input_edits_submits_and_cancels():
    line = LineInput()
    line.open("chat", "> ")
    for pressed in ("h", "i", "!", "backspace", "up"):
        assert line.key(pressed) is None
    assert line.key("enter") == "hi" and line.purpose is None
    line.open("seed", "Зерно: ")
    assert line.key("esc") is None and line.purpose is None


def test_render_chat_shows_last_messages_and_entry():
    console, line = Console(width=80, record=True), LineInput()
    line.open("chat", "> ")
    line.key("x")
    console.print(render_chat(FakeClient(), line, "hint", 30, 5, console))
    text = console.export_text()
    assert "Аня: го" in text and "> x" in text and "вошёл" not in text


def test_compose_keeps_size_and_fits_small_screens():
    for width, height, beside in ((120, 30, True), (80, 24, True),
                                  (50, 40, False)):
        console = Console(width=width, height=height, record=True)
        console.print(compose(
            lambda h: Panel("MAP", height=h, width=27),
            lambda w, h: render_chat(FakeClient(), LineInput(), "hint", w,
                                     h, console),
            Text("BAR"), console))
        lines = console.export_text().splitlines()
        row = next(line for line in lines if "MAP" in line)
        assert (row.count("│") > 2 or "╭" in row) is beside
        assert len(lines) <= height and any("BAR" in line for line in lines)
        assert any("hint" in line for line in lines)


def test_call_bot_starts_headless_bot_for_this_lobby(monkeypatch):
    """B в лобби запускает бота с номером этого лобби."""
    from minotaur.tui import online
    started = []
    monkeypatch.setattr(online.subprocess, "Popen",
                        lambda command, **_: started.append(command))
    room = online.Room.__new__(online.Room)
    room.address, room.bots = "127.0.0.1:1234", []
    room.sender = online.Sender()
    room.call_bot({"lobby_id": 7, "players": {"a": "Сергей Юрьевич"}})
    command, = started
    assert command[command.index("--join") + 1] == "7"
    assert command[command.index("--bot") + 1] == "Аркадий Аркадьевич"
    assert "--headless" in command
    room.sender.close()
