"""Тесты бота сетевой игры."""

from threading import Event
from unittest.mock import Mock, call

import pytest

import main
from minotaur.custom_types import Cell
from minotaur.exceptions import LevelError, MovementError
from minotaur.online.bot import (
    choose_move, direction, monster_distance, monsters_at, retreat,
)
from minotaur.tui import online

MAZE = ["#######",
        "#.....#",
        "#.###.#",
        "#.....#",
        "#######"]


def snapshot(me=(1, 1), key=(1, 5), monsters=(), marks=(), ally=(3, 5),
             alive=True):
    """Снимок партии на маленькой карте с двумя путями к ключу."""
    return {
        "level": {
            "maze": [list(row) for row in MAZE], "key": key,
            "exit": (3, 1), "monsters": list(monsters),
            "players": {"bot": {"pos": me, "is_alive": alive},
                        "ally": {"pos": ally, "is_alive": True}},
        },
        "escaped": [], "minotaur_marks": list(marks),
    }


def test_monster_distance_without_level():
    with pytest.raises(LevelError, match="Нет данных уровня"):
        monster_distance({})


def test_choose_move_empty_player_id():
    with pytest.raises(ValueError, match="Не указан ID бота"):
        choose_move(snapshot(), "")


def test_monsters_at_without_monster_list():
    state = snapshot()
    del state["level"]["monsters"]
    with pytest.raises(LevelError, match="Нет списка монстров"):
        monsters_at(state)


def test_retreat_empty_maze():
    with pytest.raises(LevelError, match="Лабиринт пуст"):
        retreat([], Cell(1, 1), set(), lambda cell: 2)


def test_direction_diagonal_step():
    with pytest.raises(MovementError, match="Недопустимый шаг"):
        direction(Cell(1, 1), Cell(2, 2))


def test_bot_walks_to_key_then_to_exit():
    assert choose_move(snapshot(), "bot") == "right"
    assert choose_move(snapshot(me=(3, 3), key=None), "bot") == "left"


def test_bot_takes_detour_around_monster():
    state = snapshot(monsters=[("H", (1, 3))])
    state["escaped"] = ["ally"]  # напарник ушёл и не загораживает обход
    assert choose_move(state, "bot") == "down"


def test_bot_waits_when_only_path_is_dangerous():
    marks = [(1, 2), (2, 1)]
    assert choose_move(snapshot(marks=marks), "bot") is None


def test_bot_skips_when_out_of_game():
    assert choose_move(snapshot(alive=False), "bot") is None


def test_bot_flags_and_nick_check():
    args = main.parse_args(["--bot", "Сергей Юрьевич", "--headless"])
    assert args.bot == "Сергей Юрьевич" and args.headless
    assert main.check_args(args) is None
    assert main.check_args(main.parse_args(["--bot", " x"])) is not None
    assert main.check_args(main.parse_args(["--headless"])) is not None


def test_bot_leaves_jump_area():
    state = snapshot(marks=[(1, 1), (1, 2), (2, 1)], ally=(3, 1))
    assert choose_move(state, "bot") == "right"


def test_bot_joins_only_waiting_lobby():
    client = Mock()
    client.list_lobbies.return_value = {"lobbies": [
        {"state": "paused", "players": {"a": "A"}, "lobby_id": 1},
        {"state": "waiting", "players": {"b": "B"}, "lobby_id": 2},
    ]}
    online._enter_lobby(client)
    client.join_lobby.assert_called_once_with(2)
    client.create_lobby.assert_not_called()
    client.list_lobbies.return_value = {"lobbies": []}
    online._enter_lobby(client)
    client.create_lobby.assert_called_once_with()


def test_bot_host_sets_seed_before_ready_and_start():
    client = Mock(player_id="bot")
    room = online.Room(client, None, Mock(), autopilot=True, seed=0)
    room.sender.send = lambda command: command()
    lobby = {"state": "waiting", "host_id": "bot", "ready": {"bot": False},
             "seed": None, "can_start": False}
    room._autoplay(lobby, None)
    lobby.update(ready={"bot": True}, can_start=True)
    room.bot_at = 0
    room._autoplay(lobby, None)
    assert client.method_calls == [
        call.configure_lobby(seed=0), call.ready(), call.start_game()]


def test_bot_waits_for_turn_and_new_snapshot():
    client = Mock(player_id="bot")
    room = online.Room(client, None, Mock(), autopilot=True)
    room.sender.send = Mock()
    turn = dict(snapshot(), next_player_id="bot")
    room._autoplay({"state": "paused"}, turn)
    lobby = {"state": "started"}
    room.bot_at = 0
    room._autoplay(lobby, dict(turn, next_player_id="ally"))
    room.sender.send.assert_not_called()
    for _ in range(2):
        room.bot_at = 0
        room._autoplay(lobby, turn)
    room.sender.send.assert_called_once_with(room._bot_move, "right",
                                             move=True)


def test_bot_retries_pending_move_until_accepted():
    client = Mock(player_id="bot")
    room = online.Room(client, None, Mock(), autopilot=True)
    done = Event()

    def move(direction):
        if client.move.call_count == 1:
            return {"ok": False, "error_code": "UpdatePending"}
        done.set()
        return {"ok": True}

    client.move.side_effect = move
    try:
        room._autoplay({"state": "started"},
                       dict(snapshot(), next_player_id="bot"))
        assert done.wait(timeout=2)
    finally:
        room.sender.close()
    assert client.move.call_args_list == [call("right"), call("right")]
    client.skip.assert_not_called()


def test_headless_bot_uses_no_terminal(monkeypatch):
    client = Mock(player_id="bot", last_result=None,
                  lobby={"state": "started"})
    client.connect.return_value = {"ok": True}
    client.list_lobbies.return_value = {"lobbies": []}
    client.create_lobby.return_value = {"ok": True}
    client.game = dict(snapshot(), state="Round", next_player_id="ally")
    monkeypatch.setattr(online, "Client", lambda player: client)
    monkeypatch.setattr(online, "Keyboard", pytest.fail)
    monkeypatch.setattr(online, "Live", pytest.fail)
    monkeypatch.setattr(online.time, "sleep",
                        Mock(side_effect=KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        online.bot_session("Бот", "localhost:1235", headless=True)
    client.connect.assert_called_once_with("localhost", 1235)
    client.create_lobby.assert_called_once_with()
    client.disconnect.assert_called_once_with()
