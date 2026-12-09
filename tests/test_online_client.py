"""Подключение и выход через локальный TCP-сервер."""

from threading import Thread
from time import monotonic, sleep

from pwn import listen

from minotaur.constants import DIRECTIONS, MAX_LEVEL
from minotaur.custom_types import Cell, Player
from minotaur.online.client import Client
from minotaur.online.server import GameServer
from minotaur.pathfinding import get_neighbors


def connect_player(server, client):
    """Принять одно соединение и зарегистрировать клиента на сервере."""
    listener = listen(0, bindaddr="127.0.0.1", fam="ipv4")

    def serve():
        server.serve_client(listener.wait_for_connection())

    Thread(target=serve, daemon=True).start()
    return client.connect("127.0.0.1", listener.lport)


def test_connect_and_disconnect():
    """Два игрока входят и независимо освобождают свои места."""
    server = GameServer()
    max_client = Client(Player(pos=Cell(0, 0), nick="Max"))
    mira = Client(Player(pos=Cell(0, 0), nick="Mira"))
    assert connect_player(server, max_client)["ok"]
    assert connect_player(server, mira)["ok"]
    assert max_client.player.is_connected and mira.player.is_connected
    assert server.players[max_client.player_id] == "Max"
    assert max_client.disconnect()["ok"]
    assert not max_client.player.is_connected
    assert max_client.error is None
    assert server.players == {mira.player_id: "Mira"}
    assert mira.disconnect()["ok"]


def test_hello_refused():
    """После отказа из-за занятого ника тот же клиент может войти позже."""
    server = GameServer()
    first = Client(Player(pos=Cell(0, 0), nick="Max"))
    second = Client(Player(pos=Cell(0, 0), nick="Max"))
    assert connect_player(server, first)["ok"]
    reply = connect_player(server, second)
    assert reply["error_code"] == "PlayerAlreadyConnected"
    assert second.protocol is None and not second.player.is_connected
    assert first.disconnect()["ok"]
    assert connect_player(server, second)["ok"]
    assert second.disconnect()["ok"]


def test_join_updates_idle_host():
    """Гость входит, и хозяин видит его в лобби без нового запроса."""
    server = GameServer()
    host = Client(Player(pos=Cell(0, 0), nick="Max"))
    guest = Client(Player(pos=Cell(0, 0), nick="Mira"))
    connect_player(server, host)
    connect_player(server, guest)
    try:
        assert guest.list_lobbies()["lobbies"] == []
        assert guest.join_lobby(42)["error_code"] == "LobbyNotFound"
        assert guest.lobby is None
        assert host.create_lobby()["ok"]
        assert guest.list_lobbies()["lobbies"] == [host.lobby]
        assert guest.join_lobby(host.lobby["lobby_id"])["ok"]
        assert guest.player_id in guest.lobby["players"]

        deadline = monotonic() + 4
        while guest.player_id not in host.lobby["players"]:
            assert monotonic() < deadline, "Хозяин не получил lobby.update"
            sleep(0.02)
        assert host.lobby == guest.lobby
        guest.disconnect()
        deadline = monotonic() + 4
        while len(host.lobby["players"]) != 1:
            assert monotonic() < deadline, "Хозяин не увидел выход игрока"
            sleep(0.02)
    finally:
        if guest.player.is_connected:
            guest.disconnect()
        host.disconnect()
    assert host.lobby is None and guest.lobby is None


def wait_for_field(client, field, value):
    """Дождаться обновления одного поля лобби от сервера."""
    deadline = monotonic() + 4
    while client.lobby[field] != value:
        assert monotonic() < deadline, f"Не пришло обновление {field}"
        sleep(0.02)


def test_chat_history_and_delivery():
    """Гость видит историю, а новое сообщение приходит обоим ровно раз."""
    server = GameServer()
    host = Client(Player(pos=Cell(0, 0), nick="Max"))
    guest = Client(Player(pos=Cell(0, 0), nick="Mira"))
    connect_player(server, host)
    connect_player(server, guest)
    try:
        assert guest.send_message("Привет")["error_code"] == "NotInLobby"
        lobby_id = host.create_lobby()["lobby"]["lobby_id"]
        assert host.send_message("Жду")["message_id"] == 1
        assert guest.join_lobby(lobby_id)["ok"]
        assert guest.send_message("На месте")["message_id"] == 3
        for client in (host, guest):
            deadline = monotonic() + 4
            while len(client.messages) < 3:
                assert monotonic() < deadline, "Чат не обновился"
                sleep(0.02)
            assert [m["message"] for m in client.messages] == [
                "Жду", "Игрок Mira вошёл в лобби.", "На месте"]
            assert client.messages[1]["from"] is None
            assert client.messages[2]["from"] == guest.player_id
        assert guest.get_history()["messages"] == host.messages
        assert guest.leave_lobby()["ok"]
        assert guest.messages == []
        assert guest.create_lobby()["ok"]
        assert guest.get_history()["messages"] == []
    finally:
        guest.disconnect()
        host.disconnect()


def test_lobby_settings_and_ready():
    """Настройки и готовность видны обоим; выход сохраняет соединение."""
    server = GameServer()
    host = Client(Player(pos=Cell(0, 0), nick="Max"))
    guest = Client(Player(pos=Cell(0, 0), nick="Mira"))
    connect_player(server, host)
    connect_player(server, guest)
    try:
        assert guest.ready()["error_code"] == "NotInLobby"
        lobby_id = host.create_lobby()["lobby"]["lobby_id"]
        assert guest.join_lobby(lobby_id)["ok"]
        reply = guest.configure_lobby(name="Maze")
        assert reply["error_code"] == "HostRequired"
        assert host.configure_lobby(name="Maze", seed=17)["ok"]
        for client in (host, guest):
            wait_for_field(client, "seed", 17)
            assert client.lobby["name"] == "Maze"
        assert host.configure_lobby(seed=None)["ok"]
        wait_for_field(guest, "seed", None)
        assert guest.lobby["name"] == "Maze"
        assert host.ready()["ok"]
        assert guest.ready()["ok"]
        for client in (host, guest):
            wait_for_field(client, "can_start", True)
            assert client.player.is_ready
        assert host.unready()["ok"]
        for client in (host, guest):
            wait_for_field(client, "can_start", False)
        assert guest.leave_lobby()["ok"]
        assert guest.lobby is None and not guest.player.is_ready
        assert guest.player.is_connected and guest.join_lobby(lobby_id)["ok"]
        assert guest.leave_lobby()["ok"]
        wait_for_field(host, "players", {host.player_id: "Max"})
    finally:
        guest.disconnect()
        host.disconnect()


def test_host_starts_game():
    """Хозяин запускает готовую пару, оба получают одну карту и очередь."""
    server = GameServer()
    host = Client(Player(pos=Cell(0, 0), nick="Max"))
    guest = Client(Player(pos=Cell(0, 0), nick="Mira"))
    connect_player(server, host)
    connect_player(server, guest)
    try:
        lobby_id = host.create_lobby()["lobby"]["lobby_id"]
        assert guest.join_lobby(lobby_id)["ok"]
        assert host.start_game()["error_code"] == "CannotStart"
        assert guest.start_game()["error_code"] == "HostRequired"
        assert host.configure_lobby(seed=17)["ok"]
        assert host.ready()["ok"] and guest.ready()["ok"]
        start = host.start_game()
        assert start["ok"]
        deadline = monotonic() + 10
        while host.game is None or guest.game is None:
            assert monotonic() < deadline, "Клиенты не получили game.update"
            sleep(0.02)
        assert host.game == guest.game
        assert host.game["start_id"] == start["start_id"]
        assert host.game["next_player_id"] in (host.player_id, guest.player_id)
        assert set(host.level["players"]) == {host.player_id, guest.player_id}
        assert host.game["level_num"] == 0
    finally:
        guest.disconnect()
        host.disconnect()


def wait_for_game_ack(server, lobby_id, *clients):
    """Дождаться снимка у клиентов и подтверждения от каждого на сервере."""
    deadline = monotonic() + 10
    while monotonic() < deadline:
        with server.lock:
            lobby = server.lobbies[lobby_id]
            if lobby["state"] == "started" and not lobby["game_waiting"]:
                update_id = lobby["game_update_id"]
                if all(c.game and c.game["update_id"] == update_id
                       for c in clients):
                    return
        sleep(0.02)
    raise AssertionError("Не все клиенты подтвердили состояние партии")


def test_moves_and_replacement():
    """Оба видят ход; после обрыва новый игрок занимает место гостя."""
    server = GameServer()
    host = Client(Player(pos=Cell(0, 0), nick="Max"))
    guest = Client(Player(pos=Cell(0, 0), nick="Mira"))
    new = Client(Player(pos=Cell(0, 0), nick="Alex"))
    connect_player(server, host)
    connect_player(server, guest)
    try:
        lobby_id = host.create_lobby()["lobby"]["lobby_id"]
        assert guest.join_lobby(lobby_id)["ok"]
        # На карте с seed=17 гость стоит в коридоре справа от хозяина.
        host.configure_lobby(seed=17)
        host.ready()
        guest.ready()
        assert host.start_game()["ok"]
        wait_for_game_ack(server, lobby_id, host, guest)
        old = host.game
        assert host.skip()["error_code"] == "NotYourTurn"
        assert guest.move("up")["error_code"] == "InvalidMove"
        assert guest.game == old
        assert guest.move("right")["ok"]
        wait_for_game_ack(server, lobby_id, host, guest)
        assert host.game == guest.game
        assert host.game["next_player_id"] == host.player_id
        old_pos = old["level"]["players"][guest.player_id]["pos"]
        new_pos = guest.level["players"][guest.player_id]["pos"]
        assert new_pos == [old_pos[0], old_pos[1] + 1]
        assert host.skip()["ok"]
        wait_for_game_ack(server, lobby_id, host, guest)
        assert host.sync()["error_code"] == "NoPendingUpdate"

        with guest._lock:
            guest.protocol.tube.close()
        wait_for_field(host, "state", "paused")
        connect_player(server, new)
        assert new.join_lobby(lobby_id)["ok"]
        wait_for_game_ack(server, lobby_id, host, new)
        assert new.level["players"][new.player_id]["pos"] == new_pos
        assert new.game == host.game
        assert new.skip()["ok"]
    finally:
        if new.player.is_connected:
            new.disconnect()
        host.disconnect()


def walk_into_monster(client, lobby):
    """Поставить игрока рядом с монстром и сделать смертельный ход по TCP."""
    level = lobby["game"].level
    monster = lobby["monsters"][0]
    target = monster.position
    start = get_neighbors(level.maze, target)[0]
    if any(p.pos == target for p in level.players.values()):
        # Монстр сходит с клетки погибшего на соседнюю.
        target, start = start, target
        monster.position = target
    level.players[client.player_id].pos = start
    for direction, offset in DIRECTIONS.items():
        if offset == (target.row - start.row, target.col - start.col):
            assert client.move(direction)["ok"]
            return
    raise AssertionError("Монстр должен находиться в соседней клетке")


def check_finished_lobby(client, lobby_id, state):
    """Проверить итог после прихода обновления лобби."""
    wait_for_field(client, "state", "waiting")
    assert client.lobby["lobby_id"] == lobby_id
    assert not any(client.lobby["ready"].values())
    assert client.game is None
    result = client.last_result
    assert result["state"] == state
    scores = {pid: p["score"] for pid, p in result["level"]["players"].items()}
    assert client.lobby["last_scores"] == scores


def test_campaign_and_restart():
    """Семь побед, новая партия и общее поражение по двум TCP-соединениям."""
    server = GameServer()
    host = Client(Player(pos=Cell(0, 0), nick="Max"))
    guest = Client(Player(pos=Cell(0, 0), nick="Mira"))
    connect_player(server, host)
    connect_player(server, guest)
    try:
        lobby_id = host.create_lobby()["lobby"]["lobby_id"]
        guest.join_lobby(lobby_id)
        host.configure_lobby(seed=17)
        host.ready()
        guest.ready()
        assert host.start_game()["ok"]
        lobby = server.lobbies[lobby_id]
        for number in range(MAX_LEVEL):
            wait_for_game_ack(server, lobby_id, host, guest)
            for client in (host, guest):
                assert client.game["level_num"] == number
                assert not client.won_campaign()
                players = client.level["players"]
                assert all(p["is_alive"] for p in players.values())
                if number:
                    result = client.last_result
                    assert result["state"] == "Win"
                    assert result["level_num"] == number - 1
                    for pid, previous in result["level"]["players"].items():
                        assert players[pid]["score"] == previous["score"]
            first, second = host, guest
            if host.game["next_player_id"] == guest.player_id:
                first, second = guest, host
            # Подготовить конец карты: ключ взят, первый игрок уже на выходе.
            level = lobby["game"].level
            level.key = None
            level.players[first.player_id].pos = level.exit
            assert first.skip()["ok"]
            wait_for_game_ack(server, lobby_id, host, guest)
            assert second.game["escaped"] == [first.player_id]
            walk_into_monster(second, lobby)
        for client in (host, guest):
            check_finished_lobby(client, lobby_id, "Win")
            assert client.won_campaign()
            assert client.last_result["level_num"] == MAX_LEVEL - 1
        assert host.last_result == guest.last_result

        host.ready()
        guest.ready()
        assert host.start_game()["ok"]
        wait_for_game_ack(server, lobby_id, host, guest)
        for client in (host, guest):
            assert client.last_result is None and client.game["level_num"] == 0
            assert not client.won_campaign()
            players = client.level["players"]
            assert all(p["score"] == 0 for p in players.values())
        first, second = host, guest
        if host.game["next_player_id"] == guest.player_id:
            first, second = guest, host
        walk_into_monster(first, lobby)
        wait_for_game_ack(server, lobby_id, host, guest)
        walk_into_monster(second, lobby)
        for client in (host, guest):
            check_finished_lobby(client, lobby_id, "Lose")
            assert not client.won_campaign()
        assert host.last_result == guest.last_result
    finally:
        guest.disconnect()
        host.disconnect()
