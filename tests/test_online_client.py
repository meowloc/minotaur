"""Подключение и выход через локальный TCP-сервер."""

from threading import Thread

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
