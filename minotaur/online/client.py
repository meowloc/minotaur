"""Подключение игрока к выделенному серверу через pwntools."""

import hashlib
from threading import Lock, Thread
from time import sleep

from pwn import remote

from minotaur.constants import PLAYER_ID_LENGTH
from minotaur.online.protocol import Protocol


class Client:
    """Сетевое соединение одного игрока.

    Attributes:
        player: Игрок, чей ник используется при регистрации.
        player_id: ID текущего соединения или None до подключения.
        protocol: Протокол текущего соединения или None.
        lobby: Последний снимок своего лобби или None до входа.
        _lock: Блокировка доступа к соединению при обмене с сервером.
    """

    def __init__(self, player):
        """Создать клиент для игрока.

        Args:
            player: Объект Player с ником для сетевой игры.
        """
        self.player = player
        self.player_id = None
        self.protocol = None
        self.lobby = None
        self._lock = Lock()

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
        with self._lock:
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
                reply = self._request("system", "hello", {"nick": nick})
                self.player.is_connected = reply.get("ok") is True
                if self.player.is_connected:
                    Thread(target=self._listen, args=(self.protocol,),
                           daemon=True).start()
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
        with self._lock:
            if self.protocol is None:
                raise RuntimeError("Клиент ещё не подключён.")
            try:
                return self._request("system", "disconnect", {})
            finally:
                self._close()

    def list_lobbies(self):
        """Вернуть ответ сервера со списком лобби в поле lobbies."""
        return self._lobby_request("list", {})

    def create_lobby(self):
        """Создать лобби и вернуть ответ со снимком или причиной отказа."""
        return self._lobby_request("create", {})

    def join_lobby(self, lobby_id):
        """Войти в выбранное лобби.

        Args:
            lobby_id: Номер лобби из списка сервера.

        Returns:
            Ответ со снимком лобби либо причиной отказа.
        """
        return self._lobby_request("join", {"lobby_id": lobby_id})

    def _lobby_request(self, cmd, data):
        """Отправить команду лобби и сохранить полученный снимок.

        Args:
            cmd: Имя команды лобби.
            data: Данные команды.

        Returns:
            Данные ответа сервера.
        """
        with self._lock:
            if self.protocol is None:
                raise RuntimeError("Клиент ещё не подключён.")
            try:
                reply = self._request("lobby", cmd, data)
            except (EOFError, OSError):
                self._close()
                raise
            if reply.get("ok") and "lobby" in reply:
                self.lobby = reply["lobby"]
            return reply

    def _listen(self, protocol):
        """Обрабатывать запросы сервера в промежутках между командами игрока.

        Args:
            protocol: Протокол соединения, для которого запущен поток.
        """
        while True:
            with self._lock:
                if self.protocol is not protocol:
                    return
                try:
                    if protocol.pending or protocol.tube.can_recv(timeout=0):
                        protocol.receive(self._handle_request, self.player_id)
                    elif protocol.tube.closed["recv"]:
                        self._close()
                        return
                except (EOFError, OSError):
                    self._close()
                    return
            sleep(0.05)

    def _request(self, topic, cmd, data):
        """Отправить команду и дождаться ответа с её номером.

        Args:
            topic: Топик команды.
            cmd: Имя команды.
            data: Данные команды.

        Returns:
            Словарь data из соответствующего ответа сервера.
        """
        num = self.protocol.request(topic, cmd, self.player_id, data)
        while True:
            reply = self.protocol.receive(self._handle_request, self.player_id)
            if reply is not None and reply["num"] == num:
                return reply["data"]

    def _handle_request(self, packet):
        """Подготовить ответ на входящий запрос сервера.

        Args:
            packet: Проверенный пакет сервера.

        Returns:
            Имя команды и данные ответа для Protocol.
        """
        cmd = packet["cmdid"]
        if packet["topic"] == "lobby" and cmd == "update":
            lobby = packet["data"].get("lobby")
            if type(lobby) is not dict:
                return cmd, {"ok": False, "error": "Нет снимка лобби.",
                             "error_code": "InvalidData"}
            self.lobby = lobby
            return cmd, {"ok": True}
        if packet["topic"] == "system" and cmd == "error":
            return cmd, {"ok": True}
        return cmd, {"ok": False, "error": "Неизвестная команда.",
                     "error_code": "UnknownCommand"}

    def _close(self):
        """Закрыть соединение и очистить состояние клиента и игрока."""
        self.lobby = None
        self.protocol.tube.close()
        self.protocol = None
        self.player_id = None
        self.player.is_connected = False
