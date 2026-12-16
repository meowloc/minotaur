"""Тесты отзывчивого интерфейса сетевой игры."""

from unittest.mock import Mock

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


def test_bot_hint_fits_narrow_lobby():
    from minotaur.tui import online
    console = Console(width=50, height=24, record=True)
    room = online.Room(FakeClient(), None, console, address="localhost")
    lobby = {"lobby_id": 7, "players": {"me": "Аня"}, "host_id": "me",
             "state": "waiting", "ready": {"me": False},
             "seed": None, "last_scores": {}}
    console.print(room._frame(lobby, None))
    assert online.BOT_KEY in console.export_text()
    room.sender.close()


def test_call_bot_starts_headless_bot_for_this_lobby(monkeypatch):
    """B в лобби запускает бота с номером этого лобби."""
    from minotaur.tui import online
    start = Mock()
    monkeypatch.setattr(online.subprocess, "Popen", start)
    room = online.Room(Mock(player_id="a", lobby=None), None, Console(),
                       address="127.0.0.1:1234")
    lobby = {"lobby_id": 7, "players": {"a": "Сергей Юрьевич"},
             "host_id": "a", "state": "waiting"}
    assert online.BOT_KEY in room._bar(lobby, None).plain
    room._key("И", lobby, None)
    room._key("B", lobby, None)
    start.assert_called_once()
    command, = start.call_args.args
    assert command[command.index("--join") + 1] == "7"
    assert command[command.index("--server") + 1] == room.address
    assert command[command.index("--bot") + 1] == "Аркадий Аркадьевич"
    assert "--headless" in command
    lobby["players"]["b"] = "Аркадий Аркадьевич"
    bar = room._bar(lobby, None).plain
    assert "Enter" in bar and online.BOT_KEY not in bar
    room.run()
    start.return_value.terminate.assert_called_once_with()
    start.return_value.wait.assert_called_once_with()
