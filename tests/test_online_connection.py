"""Ошибки подключения и потеря связи на клиенте."""

import socket
from threading import Thread

import pytest
from pwn import listen, remote

from minotaur.custom_types import Cell, Player
from minotaur.online.client import Client
from minotaur.online.protocol import Protocol


def test_connect_to_unavailable_server():
    """Порт занят, но соединения на нём никто не принимает."""
    client = Client(Player(pos=Cell(0, 0), nick="Max"))
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        with pytest.raises(ConnectionError, match="Не удалось подключиться"):
            client.connect(*port.getsockname())
    assert client.protocol is None
    assert not client.player.is_connected


@pytest.mark.parametrize("reason", [None, "Неверный номер пакета."])
def test_idle_client_loses_connection(reason):
    """После обрыва доступен текст сервера или сообщение о потере связи."""
    client = Client(Player(pos=Cell(0, 0), nick="Max"))
    with listen(0, bindaddr="127.0.0.1", fam="ipv4") as server:
        tube = remote("127.0.0.1", server.lport)
        client.protocol = Protocol(tube)
        client.player_id = "000042"
        client.player.is_connected = True
        server.wait_for_connection()
        if reason:
            Protocol(server).request("system", "error", client.player_id,
                                     {"error": reason})
        server.shutdown("send")
        listener = Thread(target=client._listen, args=(client.protocol,),
                          daemon=True)
        listener.start()
        listener.join(timeout=4)
        assert not listener.is_alive()
    assert not client.player.is_connected
    assert client.error == (reason or "Соединение с сервером потеряно.")
