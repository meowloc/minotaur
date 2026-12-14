"""Тесты сетевого интерфейса: лобби, чат, партия и ошибки соединения."""

import io

import pytest
from rich.console import Console

from minotaur import netplay
from minotaur.custom_types import Cell, Player

ME, ALLY = "6a0613", "5b71af"


def make_console() -> Console:
    """Создаёт консоль с буфером вместо экрана."""
    return Console(file=io.StringIO(), force_terminal=False, width=100)


def reader(keys):
    """Возвращает функцию, которая отдаёт клавиши по одной."""
    iterator = iter(keys)
    return lambda: next(iterator)


def lobby(**changes):
    """Собирает снимок лобби на двоих."""
    data = {"lobby_id": 1, "name": "Аня", "seed": None, "host_id": ME,
            "state": "waiting", "start_id": 0, "level_num": 0,
            "last_scores": {}, "players": {ME: "Аня", ALLY: "Боб"},
            "ready": {ME: False, ALLY: True}, "can_start": False}
    data.update(changes)
    return data


def snapshot(next_id=ME, state="Round", alive=True, escaped=()):
    """Собирает снимок партии в том виде, как его присылает сервер."""
    def info(pos, nick, is_alive=True):
        return {"pos": list(pos), "nick": nick, "is_alive": is_alive,
                "cells_status": {"active": [list(pos)], "discovered": []},
                "compass_path": [], "score": 0}
    maze = [list("#####"), list("#...#"), list("#####")]
    return {
        "state": state, "level_num": 0, "escaped": list(escaped),
        "round": 3, "score": 0, "message": "", "next_player_id": next_id,
        "minotaur_marks": [[1, 3]],
        "level": {"maze": maze, "exit": [1, 3], "key": None,
                  "players": {ME: info((1, 1), "Аня", alive),
                              ALLY: info((1, 2), "Боб")},
                  "monsters": [], "bonuses": [], "freeze_turns": 0},
    }


class FakeClient:
    """Клиент без сети: запоминает команды и отдаёт заготовленные ответы."""

    def __init__(self, player=None, lobbies=(), connect_reply=None,
                 connect_error=None):
        self.player = player or Player(pos=Cell(0, 0), nick="Аня")
        self.player_id = ME
        self.protocol = None
        self.error = None
        self.lobby = None
        self.messages = []
        self.game = None
        self.calls = []
        self.lobbies = list(lobbies)
        self.connect_reply = connect_reply or {"ok": True}
        self.connect_error = connect_error

    def connect(self, host, port):
        """Имитирует подключение."""
        self.calls.append(("connect", host, port))
        if self.connect_error:
            raise self.connect_error
        self.protocol = object() if self.connect_reply["ok"] else None
        return self.connect_reply

    def disconnect(self):
        """Имитирует выход."""
        self.calls.append(("disconnect",))
        self.protocol = None
        return {"ok": True}

    def list_lobbies(self):
        """Отдаёт список лобби."""
        return {"ok": True, "lobbies": self.lobbies}

    def create_lobby(self):
        """Создаёт лобби: игрок попадает в комнату."""
        self.calls.append(("create",))
        self.lobby = lobby(players={ME: "Аня"}, ready={ME: False})
        return {"ok": True}

    def join_lobby(self, lobby_id):
        """Входит в лобби."""
        self.calls.append(("join", lobby_id))
        self.lobby = lobby()
        return {"ok": True}

    def leave_lobby(self):
        """Выходит из лобби."""
        self.calls.append(("leave",))
        self.lobby = None
        return {"ok": True}

    def ready(self):
        """Готовность."""
        self.calls.append(("ready",))
        return {"ok": True}

    def start_game(self):
        """Отказ: нужны двое готовых."""
        self.calls.append(("start",))
        return {"ok": False, "error": "Нужны двое готовых."}

    def move(self, direction):
        """Ход."""
        self.calls.append(("move", direction))
        return {"ok": True}

    def skip(self):
        """Пропуск хода."""
        self.calls.append(("skip",))
        return {"ok": True}

    def send_message(self, text):
        """Сообщение чата."""
        self.calls.append(("chat", text))
        return {"ok": True}

    def configure_lobby(self, **settings):
        """Настройки."""
        self.calls.append(("configure", settings))
        return {"ok": True}

    def won_campaign(self):
        """Кампания не пройдена."""
        return False


@pytest.mark.parametrize("text,expected", [
    ("host", ("host", 1234)), ("host:99", ("host", 99)),
    ("1.2.3.4:1", ("1.2.3.4", 1)),
])
def test_parse_address(text, expected):
    """Адрес без порта получает порт по умолчанию."""
    assert netplay.parse_address(text) == expected


@pytest.mark.parametrize("func,text,ok", [
    (netplay.validate_message, "привет", True),
    (netplay.validate_message, "   ", False),
    (netplay.validate_message, "я" * 201, False),
    (netplay.validate_seed, "", True),
    (netplay.validate_seed, "-5", True),
    (netplay.validate_seed, "abc", False),
])
def test_validators(func, text, ok):
    """Сообщение и зерно проверяются до отправки."""
    assert (func(text) is None) is ok


def test_snapshot_to_game_roundtrip():
    """Снимок сервера превращается в игру: клетки, метки, выбывшие."""
    game, marks = netplay.snapshot_to_game(snapshot(escaped=[ALLY]))
    assert marks == {Cell(1, 3)}
    assert game.level.players[ME].pos == Cell(1, 1)
    assert game.escaped == [ALLY] and game.turn == 3
    assert game.level.players[ME].cells_status["active"] == [Cell(1, 1)]


def test_render_lobby_shows_players_and_notice():
    """Комната показывает игроков, готовность, зерно и ошибку."""
    client = FakeClient()
    client.lobby = lobby(seed=42)
    client.messages = [{"message_id": 1, "from": ALLY, "message": "Привет"}]
    text = netplay.render_lobby(client, "Нужны двое готовых.").plain
    for part in ("Аня (хозяин): не готов", "Боб: готов", "Зерно карты: 42",
                 "Боб: Привет", "Нужны двое готовых."):
        assert part in text


def test_online_session_connection_error_is_shown():
    """Недоступный сервер даёт сообщение, а не исключение."""
    console = make_console()
    client = FakeClient(connect_error=ConnectionError("Сервер недоступен."))
    netplay.online_session("Аня", "h:1", reader(["x"]), console,
                           lambda player: client)
    assert "Сервер недоступен." in console.file.getvalue()


def test_online_session_refused():
    """Отказ сервера (ник занят) показывается игроку."""
    console = make_console()
    client = FakeClient(connect_reply={"ok": False, "error": "Ник занят."})
    netplay.online_session("Аня", "h", reader(["x"]), console,
                           lambda player: client)
    assert "Ник занят." in console.file.getvalue()
    assert client.calls[0] == ("connect", "h", 1234)


def test_create_lobby_ready_start_chat_leave():
    """В комнате: готов, старт с отказом, чат, выход, затем назад."""
    client = FakeClient()
    keys = ["enter",                       # создать лобби
            "enter", "s", *"t", "enter",   # готов, старт, чат (пусто)
            "t", *"Привет", "enter",       # чат
            "esc",                         # выйти из лобби
            "down", "enter"]               # «Назад»
    keys = ["enter", "enter", "s", "t", *"Привет", "enter", "esc",
            "down", "down", "enter"]
    console = make_console()
    netplay.online_session("Аня", "h", reader(keys), console,
                           lambda player: client)
    names = [call[0] for call in client.calls]
    assert names[:2] == ["connect", "create"]
    assert ("chat", "Привет") in client.calls
    assert "start" in names and "leave" in names
    assert "Нужны двое готовых." in console.file.getvalue()
    assert names[-1] == "disconnect"


def test_join_listed_lobby():
    """Из списка можно войти только в лобби, где есть место."""
    full = lobby(lobby_id=2)
    open_lobby = lobby(lobby_id=3, players={ALLY: "Боб"},
                       ready={ALLY: False})
    client = FakeClient(lobbies=[full, open_lobby])
    keys = ["down", "enter", "esc", "esc"]
    netplay.online_session("Аня", "h", reader(keys), make_console(),
                           lambda player: client)
    assert ("join", 3) in client.calls


def test_game_key_moves_only_on_own_turn():
    """Ходить можно только в свой ход, чат работает всегда."""
    client = FakeClient()
    console = make_console()
    mine = snapshot(next_id=ME)
    other = snapshot(next_id=ALLY)
    assert netplay.game_key(client, other, "w", reader([]), console) == ""
    assert netplay.game_key(client, mine, "ц", reader([]), console) == ""
    assert netplay.game_key(client, mine, " ", reader([]), console) == ""
    assert client.calls == [("move", "up"), ("skip",)]
    keys = reader([*"Эй", "enter"])
    netplay.game_key(client, other, "t", keys, console)
    assert client.calls[-1] == ("chat", "Эй")


def test_game_view_spectator_when_caught():
    """Пойманный игрок видит экран наблюдения за напарником."""
    client = FakeClient()
    client.game = snapshot(alive=False)
    frame, _ = netplay.game_view(client, set())
    console = make_console()
    console.print(frame)
    out = console.file.getvalue()
    assert "наблюдение" in out and "Боб" in out
    assert "Минотавр целится" in out


def test_game_view_active_player():
    """Живой игрок видит свою карту, исследованные клетки копятся."""
    client = FakeClient()
    client.game = snapshot()
    explored = set()
    frame, _ = netplay.game_view(client, explored)
    assert Cell(1, 1) in explored
    console = make_console()
    console.print(frame)
    assert "наблюдение" not in console.file.getvalue()


def test_confirm_leave():
    """Выход из партии требует подтверждения."""
    console = make_console()
    assert netplay.confirm_leave(reader(["down", "enter"]), console)
    assert not netplay.confirm_leave(reader(["enter"]), console)
