"""Проверки протокола, сервера и клиента на локальных соединениях."""

import socket
from threading import Thread
from time import monotonic, sleep

import pytest
from pwn import listen, remote

from minotaur.constants import MAX_LEVEL
from minotaur.custom_types import Cell, Player
from minotaur.monsters import Minotaur
from minotaur.online.client import Client
from minotaur.online.game import create_game, game_snapshot
from minotaur.online.protocol import Protocol, encode_packet, read_packet
from minotaur.online.server import GameServer, Session


def test_protocol_starts_at_one():
    protocol = Protocol(None)
    assert protocol.next_num == 1


def test_protocol_rejects_zero_attempts():
    with pytest.raises(ValueError):
        Protocol(None, attempts=0)


def test_encode_packet():
    result = encode_packet({"message": "Привет"})
    assert result.decode() == '{"message": "Привет"}'


def test_encode_packet_with_bytes():
    with pytest.raises(TypeError):
        encode_packet({"message": b"hi"})


def test_read_packet():
    """Пакет сохраняет поля после передачи."""
    ping = {"num": 1, "type": "req", "topic": "system", "cmdid": "ping",
            "id": "000042", "data": {}}
    with listen(0, bindaddr="127.0.0.1", fam="ipv4") as server:
        with remote("127.0.0.1", server.lport) as client:
            connection = server.wait_for_connection()
            client.sendline(encode_packet(ping))
            assert read_packet(connection, 1) == ping


def test_read_invalid_json():
    with listen(0, bindaddr="127.0.0.1", fam="ipv4") as server:
        with remote("127.0.0.1", server.lport) as client:
            client.sendline(b"{")
            with pytest.raises(ValueError, match="JSON"):
                read_packet(server.wait_for_connection(), 1)


def test_request():
    with listen(0, bindaddr="127.0.0.1", fam="ipv4") as server:
        with remote("127.0.0.1", server.lport) as tube:
            client = Protocol(tube)
            num = client.request("lobby", "list", "000042", {})
            packet = read_packet(server.wait_for_connection(), 1)
            assert packet == {"num": num, "type": "req", "topic": "lobby",
                              "cmdid": "list", "id": "000042", "data": {}}


def test_request_with_bytes():
    with listen(0, bindaddr="127.0.0.1", fam="ipv4") as server:
        with remote("127.0.0.1", server.lport) as tube:
            server.wait_for_connection()
            client = Protocol(tube)
            with pytest.raises(TypeError):
                client.request("chat", "send", "000042", {"message": b"hi"})


def test_timeout_without_ack():
    with listen(0, bindaddr="127.0.0.1", fam="ipv4") as server:
        with remote("127.0.0.1", server.lport) as client:
            protocol = Protocol(server.wait_for_connection(), 0.1, 1)
            protocol.request("system", "ping", "000042", {})
            read_packet(client, 1)
            session = Session(GameServer())
            with pytest.raises(TimeoutError):
                protocol.receive(session.handle_request)


def test_receive_duplicate():
    """Повтор send получает прежний ответ и сохраняется в истории один раз."""
    server = GameServer()
    session = Session(server)
    server.register(session, "6a0613", "Max")
    server.lobby_command(session, "create", {})
    packet = {"num": 1, "type": "req", "topic": "chat", "cmdid": "send",
              "id": "6a0613", "data": {"message": "Привет"}}

    with listen(0, bindaddr="127.0.0.1", fam="ipv4") as listener:
        with remote("127.0.0.1", listener.lport) as client:
            protocol = Protocol(listener.wait_for_connection())
            client.sendline(encode_packet(packet))
            protocol.receive(session.handle_request)
            first = read_packet(client, 1)
            client.sendline(encode_packet(packet))
            protocol.receive(session.handle_request)
            assert read_packet(client, 1) == first
            assert first["data"] == {"ok": True, "message_id": 1}
    assert len(server.histories[1]) == 1
    assert len(session.chat_updates) == 1


def test_register():
    """Свободный ID добавляется в словари игроков и сессий."""
    server = GameServer()
    session = Session(server)

    assert server.register(session, "6a0613", "Max") is True
    assert server.players == {"6a0613": "Max"}
    assert server.sessions == {"6a0613": session}
    assert session.player_id == "6a0613"


def test_register_duplicate():
    """Второй клиент с занятым ID получает отказ."""
    server = GameServer()
    first = Session(server)
    second = Session(server)
    server.register(first, "6a0613", "Max")

    assert server.register(second, "6a0613", "Max") is False
    assert server.sessions["6a0613"] is first
    assert second.player_id is None


def test_unregister_unknown_session():
    server = GameServer()
    player = Session(server)
    server.register(player, "6a0613", "Max")
    Session(server).unregister()
    assert server.sessions == {"6a0613": player}


def test_handle_request_wrong_id():
    session = Session(GameServer())
    packet = {"topic": "system", "cmdid": "hello", "id": "000000",
              "data": {"nick": "Max"}}
    cmd, data = session.handle_request(packet)
    assert data["error_code"] == "InvalidPlayerId"


def lobby_with_guest():
    server = GameServer()
    host = Session(server)
    guest = Session(server)
    server.register(host, "6a0613", "Max")
    server.register(guest, "5b71af", "Mira")
    server.lobby_command(host, "create", {})
    server.lobby_command(guest, "join", {"lobby_id": 1})
    return server, host, guest


def test_lobby_update():
    server, host, guest = lobby_with_guest()
    host.updates.clear()
    guest.updates.clear()
    assert server.lobby_command(host, "update", {}) == {"ok": True}
    assert host.updates == guest.updates
    assert host.updates[0]["players"] == server.players


def test_lobby_command_without_lobby():
    """update вне лобби получает отказ и не создаёт обновлений."""
    server = GameServer()
    session = Session(server)
    server.register(session, "6a0613", "Max")

    result = server.lobby_command(session, "update", {})
    assert result["ok"] is False
    assert result["error_code"] == "NotInLobby"
    assert session.updates == []


def test_host_leaves():
    server, host, guest = lobby_with_guest()
    server.lobby_command(host, "leave", {})
    assert guest.updates[-1]["host_id"] == guest.player_id
    assert guest.updates[-1]["players"] == {"5b71af": "Mira"}
    assert host.lobby_id is None
    assert host.updates == []


def test_last_player_leaves():
    server, host, guest = lobby_with_guest()
    server.lobby_command(host, "leave", {})
    server.lobby_command(guest, "leave", {})
    assert server.lobby_command(guest, "list", {})["lobbies"] == []
    assert server.histories == {}


def test_unready_keeps_previous_snapshot():
    server, host, guest = lobby_with_guest()
    server.lobby_command(host, "ready", {})
    server.lobby_command(guest, "ready", {})
    previous = host.updates[-1]
    server.lobby_command(guest, "unready", {})
    assert not host.updates[-1]["can_start"]
    assert previous["ready"][guest.player_id]


def test_chat_send():
    server, host, guest = lobby_with_guest()
    stranger = Session(server)
    server.register(stranger, "000001", "Другой")
    server.lobby_command(stranger, "create", {})
    server.chat_command(host, "send", {"message": "Привет"})
    assert guest.chat_updates[-1][1]["message"]["message"] == "Привет"
    assert stranger.chat_updates == []


def test_empty_message():
    server = GameServer()
    session = Session(server)
    server.register(session, "6a0613", "Max")
    server.lobby_command(session, "create", {})
    result = server.chat_command(session, "send", {"message": "   "})
    assert result["ok"] is False
    assert result["error_code"] == "InvalidMessage"
    assert server.histories[1] == []
    assert session.chat_updates == []


def ready_lobby():
    """Создать сервер с двумя готовыми игроками для проверок запуска."""
    server, host, guest = lobby_with_guest()
    server.lobby_command(host, "ready", {})
    server.lobby_command(guest, "ready", {})
    return server, host, guest


def test_prepare_refused():
    server, host, guest = ready_lobby()
    server.lobby_command(host, "start", {})
    server.start_response(guest, 1, 1, "prepare", {"ok": False})
    assert server.lobbies[1]["state"] == "waiting"
    assert not host.start_updates


def test_generation_failed():
    server, host, guest = ready_lobby()
    server.lobby_command(host, "start", {})
    server.start_response(host, 1, 1, "prepare", {"ok": True})
    server.start_response(guest, 1, 1, "prepare", {"ok": True})
    result = server.lobby_command(host, "level", {"start_id": 1, "ok": False})
    assert result == {"ok": True}
    assert server.lobbies[1]["state"] == "waiting"
    assert server.lobbies[1]["level"] is None


def started_game(second_row="#.....#"):
    """Запустить игру на маленькой карте с известными позициями."""
    server, host, guest = ready_lobby()
    server.lobby_command(host, "configure", {"seed": 1})
    server.lobby_command(host, "start", {})
    server.start_response(host, 1, 1, "prepare", {"ok": True})
    server.start_response(guest, 1, 1, "prepare", {"ok": True})
    level = {
        "maze": [list(row) for row in [
            "#######", "#.....#", second_row, "#.....#",
            "#.....#", "#.....#", "#######",
        ]],
        "players": {"6a0613": {"pos": [1, 1]}, "5b71af": {"pos": [1, 2]}},
        "exit": [5, 4], "key": [1, 5],
        "monsters": [["H", [5, 5]]], "bonuses": [],
    }
    assert server.lobby_command(
        host, "level", {"start_id": 1, "level": level})["ok"]
    server.start_response(host, 1, 1, "level", {"ok": True})
    server.start_response(guest, 1, 1, "level", {"ok": True})
    server.game_response(host, 1, 1, 1, {"ok": True})
    server.game_response(guest, 1, 1, 1, {"ok": True})
    first = server.sessions[server.lobbies[1]["next_player_id"]]
    second = guest if first is host else host
    return server, first, second


def test_first_turn_in_corridor():
    """Хозяин в тупике, поэтому первым ходит перекрывший проход гость."""
    server, first, second = started_game(second_row="#####.#")
    assert first.player_id == "5b71af"
    assert second.game_updates[-1]["next_player_id"] == first.player_id
    assert server.game_command(first, "move", {"direction": "right"})["ok"]


def test_create_game_unknown_monster():
    server, first, second = started_game()
    lobby = server.lobbies[1]
    lobby["level"]["monsters"] = [["?", [5, 5]]]
    with pytest.raises(KeyError):
        create_game(lobby["level"], lobby["players"], 1)


def test_snapshot_with_jump_mark():
    server, first, second = started_game()
    game = server.lobbies[1]["game"]
    monster = Minotaur(Cell(5, 5))
    monster.mark = {Cell(4, 4)}
    snapshot = game_snapshot(game, [monster], first.player_id)
    assert snapshot["minotaur_marks"] == [Cell(4, 4)]


def test_snapshot_without_jump_mark():
    server, first, second = started_game()
    assert first.game_updates[-1]["minotaur_marks"] == []


def test_missing_ack_blocks_next_turn():
    server, first, second = started_game()
    server.game_command(first, "move", {"direction": "down"})
    result = server.game_command(second, "skip", {})
    assert result["error_code"] == "UpdatePending"
    server.game_response(first, 1, 1, 2, {"ok": True})
    assert server.game_command(second, "skip", {})["error_code"] == (
        "UpdatePending")


def test_skip_finishes_round():
    server, first, second = started_game()
    lobby = server.lobbies[1]
    game = lobby["game"]
    monster = lobby["monsters"][0]
    old_position = monster.position
    server.game_command(first, "move", {"direction": "down"})
    server.game_response(first, 1, 1, 2, {"ok": True})
    server.game_response(second, 1, 1, 2, {"ok": True})
    assert server.game_command(second, "skip", {})["ok"]
    assert game.turn == 1
    assert monster.position != old_position
    assert lobby["next_player_id"] == first.player_id


def test_one_escapes_partner_dies():
    """Гибель второго после выхода первого сохраняет победу и старые очки."""
    server, first, second = started_game()
    lobby = server.lobbies[1]
    game = lobby["game"]
    game.level.key = None
    a = game.level.players[first.player_id]
    b = game.level.players[second.player_id]
    a.pos, b.pos = Cell(5, 3), Cell(4, 5)
    b.score = 75
    assert server.game_command(first, "move", {"direction": "right"})["ok"]
    assert game.state == "Round"
    for member in (first, second):
        server.game_response(member, 1, 1, 2, {"ok": True})
    assert server.game_command(second, "move", {"direction": "down"})["ok"]
    assert game.state == "Win" and a.is_alive and not b.is_alive
    assert a.score > 0 and b.score == 75
    assert game.score == a.score + 75
    assert second.game_updates[-1]["next_player_id"] is None


def test_death_and_return_to_lobby():
    """Шаг на монстра убивает; поражение возвращает обоих в то же лобби."""
    server, first, second = started_game()
    lobby = server.lobbies[1]
    game = lobby["game"]
    game.level.players[second.player_id].is_alive = False
    player = game.level.players[first.player_id]
    lobby["monsters"][0].position = Cell(player.pos.row + 1, player.pos.col)

    assert server.game_command(first, "move", {"direction": "down"})["ok"]
    assert not player.is_alive
    assert first.game_updates[-1]["state"] == "Lose"
    server.game_response(first, 1, 1, 2, {"ok": True})
    server.game_response(second, 1, 1, 2, {"ok": True})
    assert lobby["state"] == "waiting"
    assert lobby["level"] is None
    assert lobby["game"] is None
    assert not any(lobby["ready"].values())
    assert lobby["last_scores"][first.player_id] == player.score
    assert first.lobby_id == second.lobby_id == 1


def test_old_ack_ignored():
    server, first, second = started_game()
    lobby = server.lobbies[1]
    server.game_command(first, "skip", {})
    server.game_response(first, 1, 1, 1, {"ok": True})
    assert len(lobby["game_waiting"]) == 2


def test_replace_player_mid_round():
    server, first, second = started_game()
    lobby = server.lobbies[1]
    server.game_command(first, "move", {"direction": "down"})
    old_id = first.player_id
    position = lobby["game"].level.players[old_id].pos
    server.lobby_command(first, "leave", {})

    new = Session(server)
    server.register(new, "111111", "Alex")
    server.lobby_command(new, "join", {"lobby_id": 1})
    players = new.game_updates[-1]["level"]["players"]
    assert old_id not in players
    assert players[new.player_id]["pos"] == position
    assert new.player_id in lobby["game"].players_old_pos
    assert lobby["next_player_id"] == second.player_id


def test_disconnect_between_levels():
    server, first, second = started_game()
    lobby = server.lobbies[1]
    game = lobby["game"]
    game.level_num = 2
    game.state = "Win"
    server._queue_game(lobby)
    update = lobby["game_update_id"]
    server.game_response(first, 1, 1, update, {"ok": True})
    server.game_response(second, 1, 1, update, {"ok": True})
    assert lobby["level_num"] == 3
    second.unregister()
    assert lobby["state"] == "paused"
    assert lobby["level_num"] == 2
    assert lobby["game"] is game


def test_seven_levels():
    """Оба переходят дальше с очками, после последней карты ждут в лобби."""
    server, first, second = started_game()
    lobby = server.lobbies[1]
    host = server.sessions[lobby["host_id"]]
    level = lobby["level"]
    for level_num in range(MAX_LEVEL):
        game = lobby["game"]
        assert game.level_num == level_num
        winner = lobby["next_player_id"]
        partner = second if winner == first.player_id else first
        game.level.players[partner.player_id].is_alive = False
        game.level.players[winner].pos = Cell(5, 3)
        game.level.key = None
        result = server.game_command(server.sessions[winner], "move",
                                     {"direction": "right"})
        assert result["ok"] and game.state == "Win"
        scores = {pid: p.score for pid, p in game.level.players.items()}
        start_id = lobby["start_id"]
        update = lobby["game_update_id"]
        server.game_response(first, 1, start_id, update, {"ok": True})
        assert lobby["state"] == "started"
        server.game_response(second, 1, start_id, update, {"ok": True})
        if level_num + 1 == MAX_LEVEL:
            break
        cmd, request = host.start_updates[-1]
        assert cmd == "generate" and request["level_num"] == level_num + 1
        start_id = request["start_id"]
        assert server.lobby_command(host, "level", {
            "start_id": start_id, "level": level})["ok"]
        server.start_response(first, 1, start_id, "level", {"ok": True})
        assert lobby["state"] == "loading"
        server.start_response(second, 1, start_id, "level", {"ok": True})
        for member in (first, second):
            player = lobby["game"].level.players[member.player_id]
            assert player.is_alive and player.score == scores[member.player_id]
            server.game_response(member, 1, start_id, lobby["game_update_id"],
                                 {"ok": True})

    assert lobby["state"] == "waiting"
    for member in (first, second):
        assert member.lobby_id == 1 and not lobby["ready"][member.player_id]
        assert member.updates[-1]["last_scores"] == scores


def connect_player(server, client):
    """Принять одно соединение и зарегистрировать клиента на сервере."""
    listener = listen(0, bindaddr="127.0.0.1", fam="ipv4")

    def serve():
        server.serve_client(listener.wait_for_connection())

    Thread(target=serve, daemon=True).start()
    return client.connect("127.0.0.1", listener.lport)


def connected_player(server, nick="Max"):
    client = Client(Player(pos=Cell(0, 0), nick=nick))
    assert connect_player(server, client)["ok"]
    return client


def lobby_pair(server):
    host = connected_player(server)
    guest = connected_player(server, "Mira")
    assert host.create_lobby()["ok"]
    assert guest.join_lobby(host.lobby["lobby_id"])["ok"]
    return host, guest


def wait_for_field(client, field, value):
    """Дождаться обновления одного поля лобби от сервера."""
    deadline = monotonic() + 4
    while client.lobby[field] != value:
        assert monotonic() < deadline, f"Не пришло обновление {field}"
        sleep(0.02)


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


def start_pair(server, host, guest):
    # При seed=17 гость ходит первым и может шагнуть вправо.
    assert host.configure_lobby(seed=17)["ok"]
    assert host.ready()["ok"]
    assert guest.ready()["ok"]
    result = host.start_game()
    assert result["ok"]
    wait_for_game_ack(server, host.lobby["lobby_id"], host, guest)
    return result["start_id"]


def test_connect():
    server = GameServer()
    client = connected_player(server)
    try:
        assert client.player.is_connected
        assert server.players[client.player_id] == "Max"
    finally:
        client.disconnect()


def test_connect_to_unavailable_server():
    """Порт занят, но соединения на нём никто не принимает."""
    client = Client(Player(pos=Cell(0, 0), nick="Max"))
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        with pytest.raises(ConnectionError, match="Не удалось подключиться"):
            client.connect(*port.getsockname())
    assert client.protocol is None
    assert not client.player.is_connected


def test_disconnect():
    server = GameServer()
    client = connected_player(server)
    assert client.disconnect()["ok"]
    assert not client.player.is_connected
    assert server.players == {}


def test_disconnect_before_connect():
    client = Client(Player(pos=Cell(0, 0), nick="Max"))
    with pytest.raises(RuntimeError):
        client.disconnect()


def test_list_lobbies():
    client = connected_player(GameServer())
    try:
        client.create_lobby()
        assert client.list_lobbies()["lobbies"] == [client.lobby]
    finally:
        client.disconnect()


def test_list_before_connect():
    client = Client(Player(pos=Cell(0, 0), nick="Max"))
    with pytest.raises(RuntimeError):
        client.list_lobbies()


def test_create_lobby():
    client = connected_player(GameServer())
    try:
        assert client.create_lobby()["lobby"]["host_id"] == client.player_id
    finally:
        client.disconnect()


def test_create_twice():
    client = connected_player(GameServer())
    try:
        client.create_lobby()
        result = client.create_lobby()
        assert result["error_code"] == "AlreadyInLobby"
    finally:
        client.disconnect()


def test_join_updates_idle_host():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        wait_for_field(host, "players", guest.lobby["players"])
        assert host.lobby == guest.lobby
    finally:
        guest.disconnect()
        host.disconnect()


def test_join_missing_lobby():
    client = connected_player(GameServer())
    try:
        result = client.join_lobby(42)
        assert result["error_code"] == "LobbyNotFound"
        assert client.lobby is None
    finally:
        client.disconnect()


def test_leave_keeps_connection():
    client = connected_player(GameServer())
    try:
        client.create_lobby()
        assert client.leave_lobby()["ok"]
        assert client.lobby is None
        assert client.player.is_connected
    finally:
        client.disconnect()


def test_leave_without_lobby():
    client = connected_player(GameServer())
    try:
        result = client.leave_lobby()
        assert result["error_code"] == "NotInLobby"
    finally:
        client.disconnect()


def test_configure_lobby():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        host.configure_lobby(name="Maze", seed=17)
        wait_for_field(guest, "seed", 17)
        assert guest.lobby["name"] == "Maze"
    finally:
        guest.disconnect()
        host.disconnect()


def test_guest_cannot_configure():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        result = guest.configure_lobby(name="Maze")
        assert result["error_code"] == "HostRequired"
    finally:
        guest.disconnect()
        host.disconnect()


def test_both_ready():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        host.ready()
        guest.ready()
        for client in (host, guest):
            wait_for_field(client, "can_start", True)
            assert client.player.is_ready
    finally:
        guest.disconnect()
        host.disconnect()


def test_ready_without_lobby():
    client = connected_player(GameServer())
    try:
        result = client.ready()
        assert result["error_code"] == "NotInLobby"
    finally:
        client.disconnect()


def test_unready_cancels_start():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        host.ready()
        guest.ready()
        wait_for_field(guest, "can_start", True)
        host.unready()
        wait_for_field(guest, "can_start", False)
        assert not host.player.is_ready
    finally:
        guest.disconnect()
        host.disconnect()


def test_unready_without_lobby():
    client = connected_player(GameServer())
    try:
        result = client.unready()
        assert result["error_code"] == "NotInLobby"
    finally:
        client.disconnect()


def test_host_starts_game():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        start_id = start_pair(server, host, guest)
        assert host.game == guest.game
        assert host.game["start_id"] == start_id
        assert set(host.level["players"]) == {host.player_id, guest.player_id}
        assert host.game["level_num"] == 0
    finally:
        guest.disconnect()
        host.disconnect()


def test_start_before_ready():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        assert host.start_game()["error_code"] == "CannotStart"
    finally:
        guest.disconnect()
        host.disconnect()


def test_move_updates_both_players():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        start_pair(server, host, guest)
        old = guest.level["players"][guest.player_id]["pos"]
        assert guest.move("right")["ok"]
        wait_for_game_ack(server, host.lobby["lobby_id"], host, guest)
        assert host.game == guest.game
        assert host.game["next_player_id"] == host.player_id
        assert guest.level["players"][guest.player_id]["pos"] == [
            old[0], old[1] + 1]
    finally:
        guest.disconnect()
        host.disconnect()


def test_move_into_wall():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        start_pair(server, host, guest)
        old = guest.game
        assert guest.move("up")["error_code"] == "InvalidMove"
        assert guest.game == old
    finally:
        guest.disconnect()
        host.disconnect()


def test_skip():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        start_pair(server, host, guest)
        assert guest.skip()["ok"]
        wait_for_game_ack(server, 1, host, guest)
        assert host.game["next_player_id"] == host.player_id
    finally:
        guest.disconnect()
        host.disconnect()


def test_skip_out_of_turn():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        start_pair(server, host, guest)
        assert host.skip()["error_code"] == "NotYourTurn"
    finally:
        guest.disconnect()
        host.disconnect()


def test_sync_pending_update():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        start_pair(server, host, guest)
        lobby_id = host.lobby["lobby_id"]
        with server.lock:
            server.lobbies[lobby_id]["game_waiting"] = [host.player_id]
        host.game = None
        assert host.sync()["ok"]
        wait_for_game_ack(server, lobby_id, host, guest)
        assert host.game == guest.game
    finally:
        guest.disconnect()
        host.disconnect()


def test_sync_without_pending_update():
    server = GameServer()
    host, guest = lobby_pair(server)
    try:
        start_pair(server, host, guest)
        assert host.sync()["error_code"] == "NoPendingUpdate"
    finally:
        guest.disconnect()
        host.disconnect()


def test_send_message():
    host, guest = lobby_pair(GameServer())
    try:
        assert host.send_message("Привет")["ok"]
        deadline = monotonic() + 4
        while len(guest.messages) < 2:
            assert monotonic() < deadline, "Чат не обновился"
            sleep(0.02)
        assert guest.messages[-1]["message"] == "Привет"
    finally:
        guest.disconnect()
        host.disconnect()


def test_send_without_lobby():
    client = connected_player(GameServer())
    try:
        result = client.send_message("Привет")
        assert result["error_code"] == "NotInLobby"
    finally:
        client.disconnect()


def test_get_history():
    client = connected_player(GameServer())
    try:
        client.create_lobby()
        client.send_message("Привет")
        assert client.get_history()["messages"][0]["message"] == "Привет"
    finally:
        client.disconnect()


def test_history_without_lobby():
    client = connected_player(GameServer())
    try:
        result = client.get_history()
        assert result["error_code"] == "NotInLobby"
    finally:
        client.disconnect()


def test_invalid_lobby_update():
    client = Client(Player(pos=Cell(0, 0), nick="Max"))
    packet = {"topic": "lobby", "cmdid": "update", "data": {}}
    cmd, reply = client._handle_request(packet)
    assert reply["error_code"] == "InvalidData"
    assert client.lobby is None


def test_outdated_game_update():
    client = Client(Player(pos=Cell(0, 0), nick="Max"))
    client.lobby = {"lobby_id": 1, "start_id": 2}
    data = {"lobby_id": 1, "start_id": 1}
    cmd, reply = client._game_request("update", data)
    assert not reply["ok"]
    assert client.game is None


def test_clear_empty_game_keeps_result():
    client = Client(Player(pos=Cell(0, 0), nick="Max"))
    client.last_result = {"state": "Win"}
    client._clear_game()
    assert client.last_result == {"state": "Win"}
    assert client.game is None
    assert client.level is None
    assert client._generation is None


def test_failed_generation_reports_error():
    client = Client(Player(pos=Cell(0, 0), nick="Max", is_connected=True))
    client.player_id = "6a0613"
    client._generation = {
        "start_id": 1, "level_num": -1, "seed": 17,
        "players": {"6a0613": "Max", "5b71af": "Mira"},
    }
    with listen(0, bindaddr="127.0.0.1", fam="ipv4") as server:
        with remote("127.0.0.1", server.lport) as tube:
            client.protocol = Protocol(tube)
            server.wait_for_connection()
            client._generate_level()
            packet = read_packet(server, 1)
            assert packet["data"] == {"start_id": 1, "ok": False}


def test_command_after_server_closed_socket():
    client = Client(Player(pos=Cell(0, 0), nick="Max", is_connected=True))
    with listen(0, bindaddr="127.0.0.1", fam="ipv4") as server:
        with remote("127.0.0.1", server.lport) as tube:
            client.protocol = Protocol(tube)
            client.player_id = "6a0613"
            server.wait_for_connection()
            server.shutdown("send")
            with pytest.raises(EOFError):
                client.list_lobbies()
            assert client.protocol is None
            assert not client.player.is_connected


def test_campaign_won():
    client = Client(Player(pos=Cell(0, 0), nick="Max"))
    client.last_result = {"state": "Win", "level_num": MAX_LEVEL - 1}
    assert client.won_campaign()


def test_first_level_is_not_campaign_victory():
    client = Client(Player(pos=Cell(0, 0), nick="Max"))
    client.last_result = {"state": "Win", "level_num": 0}
    assert not client.won_campaign()


def test_connection_lost():
    client = connected_player(GameServer())
    with client._lock:
        client.protocol.tube.close()
    deadline = monotonic() + 4
    while client.player.is_connected:
        assert monotonic() < deadline
        sleep(0.02)
    assert client.error == "Соединение с сервером потеряно."
