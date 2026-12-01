"""Подключение и выход через локальный TCP-сервер."""

from threading import Thread
from time import monotonic, sleep

from pwn import listen

from minotaur.custom_types import Cell, Player
from minotaur.online.client import Client
from minotaur.online.server import GameServer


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
