"""Подключение игрока к выделенному серверу через pwntools."""

import hashlib

from pwn import remote

from minotaur.constants import PLAYER_ID_LENGTH
from minotaur.online.protocol import Protocol


class Client:
    """Сетевое соединение одного игрока.

    Attributes:
        player: Игрок, чей ник используется при регистрации.
        player_id: ID текущего соединения или None до подключения.
        protocol: Протокол текущего соединения или None.
    """

    def __init__(self, player):
        """Создать клиент для игрока.

        Args:
            player: Объект Player с ником для сетевой игры.
        """
        self.player = player
        self.player_id = None
        self.protocol = None

    def connect(self, host="46.23.98.58", port=1234):
        """Открыть TCP-соединение и дождаться ответа на system.hello.

        Args:
            host: Адрес сервера.
            port: TCP-порт сервера.

        Returns:
            Данные ответа сервера: ok и, при отказе, error и error_code.

        Raises:
            ValueError: Игроку ещё не задан ник.
            RuntimeError: У клиента уже открыто соединение.
        """
        if self.protocol is not None:
            raise RuntimeError("Клиент уже подключён.")
        nick = self.player.nick
        if type(nick) is not str or not nick:
            raise ValueError("Нужен ник игрока.")
        self.player.is_connected = False
        digest = hashlib.md5(nick.encode("utf-8")).hexdigest()
        tube = remote(host, port, timeout=3)
        self.protocol = Protocol(tube)
        self.player_id = digest[:PLAYER_ID_LENGTH]
        try:
            reply = self._system_request("hello", {"nick": nick})
            self.player.is_connected = reply.get("ok") is True
            return reply
        finally:
            if not self.player.is_connected:
                self._close()

    def disconnect(self):
        """Дождаться ответа на system.disconnect и закрыть соединение.

        Returns:
            Данные ответа сервера.

        Raises:
            RuntimeError: Клиент ещё не подключён.
        """
        if self.protocol is None:
            raise RuntimeError("Клиент ещё не подключён.")
        try:
            return self._system_request("disconnect", {})
        finally:
            self._close()

    def _system_request(self, cmd, data):
        """Отправить системную команду и дождаться ответа с её номером.

        Args:
            cmd: Имя команды.
            data: Данные команды.

        Returns:
            Словарь data из соответствующего ответа сервера.
        """
        num = self.protocol.request("system", cmd, self.player_id, data)
        while True:
            reply = self.protocol.receive(self._handle_request, self.player_id)
            if reply is not None and reply["num"] == num:
                return reply["data"]

    def _handle_request(self, packet):
        """Подготовить ответ на входящий запрос во время подключения и выхода.

        Args:
            packet: Проверенный пакет сервера.

        Returns:
            Имя команды и данные ответа для Protocol.
        """
        cmd = packet["cmdid"]
        if packet["topic"] == "system" and cmd == "error":
            return cmd, {"ok": True}
        return cmd, {"ok": False, "error": "Неизвестная команда.",
                     "error_code": "UnknownCommand"}

    def _close(self):
        """Закрыть соединение и очистить состояние клиента и игрока."""
        self.protocol.tube.close()
        self.protocol = None
        self.player_id = None
        self.player.is_connected = False
