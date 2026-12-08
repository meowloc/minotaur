"""Подключение игрока к выделенному серверу через pwntools."""

import hashlib
import random
from threading import Lock, Thread
from time import sleep

from pwn import remote
from pwnlib.exception import PwnlibException

from minotaur.constants import MAX_LEVEL, PLAYER_ID_LENGTH
from minotaur.exceptions import GenerationError, LevelError, PlaceError
from minotaur.levels import generate_level
from minotaur.online.protocol import Protocol


class Client:
    """Сетевое соединение одного игрока.

    Attributes:
        player: Игрок, чей ник используется при регистрации.
        player_id: ID текущего соединения или None до подключения.
        protocol: Протокол текущего соединения или None.
        error: Последнее сообщение system.error или сообщение об обрыве связи.
            Сбрасывается при новом подключении.
        lobby: Последний снимок своего лобби или None до входа.
        messages: История лобби по порядку, включая системные сообщения.
        level: Карта, полученная при загрузке или в последнем game.update.
        game: Последнее подтверждённое клиентом состояние партии.
        last_result: Последний снимок Win или Lose с номером уровня и очками.
            Доступен и после смены карты или возврата в то же лобби.
        _generation: Данные запроса генерации, ожидающего обработки после ACK.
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
        self.error = None
        self.lobby = None
        self.messages = []
        self.level = None
        self.game = None
        self.last_result = None
        self._generation = None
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
            ConnectionError: Не удалось открыть TCP-соединение с сервером.
        """
        with self._lock:
            if self.protocol is not None:
                raise RuntimeError("Клиент уже подключён.")
            nick = self.player.nick
            if type(nick) is not str or not nick:
                raise ValueError("Нужен ник игрока.")
            self.player.is_connected = False
            digest = hashlib.md5(nick.encode("utf-8")).hexdigest()
            self.error = None
            try:
                tube = remote(host, port, timeout=3)
            except (PwnlibException, OSError) as error:
                raise ConnectionError(
                    f"Не удалось подключиться к серверу {host}:{port}."
                ) from error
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
        return self._command("lobby", "list", {})

    def create_lobby(self):
        """Создать лобби и вернуть ответ со снимком или причиной отказа."""
        return self._command("lobby", "create", {})

    def join_lobby(self, lobby_id):
        """Войти в выбранное лобби.

        Args:
            lobby_id: Номер лобби из списка сервера.

        Returns:
            Ответ со снимком лобби либо причиной отказа.
        """
        return self._command("lobby", "join", {"lobby_id": lobby_id})

    def leave_lobby(self):
        """Выйти из лобби и вернуть ответ сервера, сохранив соединение."""
        return self._command("lobby", "leave", {})

    def configure_lobby(self, **settings):
        """Изменить настройки своего лобби с правами хозяина.

        Args:
            **settings: Имя name и/или целый seed. Значение seed=None
                возвращает случайную генерацию.

        Returns:
            Ответ сервера с ok или причиной отказа.
        """
        return self._command("lobby", "configure", settings)

    def ready(self):
        """Подтвердить готовность к старту и вернуть ответ сервера."""
        return self._command("lobby", "ready", {})

    def unready(self):
        """Отменить готовность к старту и вернуть ответ сервера."""
        return self._command("lobby", "unready", {})

    def start_game(self):
        """Запросить старт и вернуть ответ со start_id либо причиной отказа."""
        return self._command("lobby", "start", {})

    def won_campaign(self):
        """Вернуть True, если сервер подтвердил победу на последней карте."""
        result = self.last_result
        if result is None:
            return False
        return (result["state"] == "Win"
                and result["level_num"] == MAX_LEVEL - 1)

    def move(self, direction):
        """Попросить сервер переместить игрока на одну клетку.

        Args:
            direction: Направление up, down, left или right.

        Returns:
            Ответ с ok или причиной отказа. Новая позиция приходит
            отдельно в game.update после принятого хода.
        """
        return self._command("game", "move", {"direction": direction})

    def skip(self):
        """Пропустить свой ход и вернуть ответ сервера."""
        return self._command("game", "skip", {})

    def sync(self):
        """Запросить повтор ожидающего подтверждения game.update.

        Returns:
            Ответ с ok или причиной отказа. При успехе снимок придёт
            отдельно. Если всё уже подтверждено, код отказа — NoPendingUpdate.
        """
        return self._command("game", "sync", {})

    def send_message(self, text):
        """Отправить сообщение игрокам своего лобби, в том числе во время игры.

        Args:
            text: Текст сообщения.

        Returns:
            Ответ с message_id при успехе или причиной отказа.
        """
        return self._command("chat", "send", {"message": text})

    def get_history(self):
        """Обновить историю и вернуть ответ с messages или причиной отказа."""
        return self._command("chat", "history", {})

    def _command(self, topic, cmd, data):
        """Отправить команду лобби, чата или игры и обработать ответ.

        Args:
            topic: Топик команды.
            cmd: Имя команды.
            data: Данные команды.

        Returns:
            Данные ответа сервера.
        """
        with self._lock:
            if self.protocol is None:
                raise RuntimeError("Клиент ещё не подключён.")
            try:
                reply = self._request(topic, cmd, data)
            except (EOFError, OSError):
                self._close(lost=True)
                raise
            if reply.get("ok") and "lobby" in reply:
                self.lobby = reply["lobby"]
                self.player.is_ready = self.lobby["ready"][self.player_id]
            elif reply.get("ok") and cmd == "leave":
                self.lobby = None
                self.last_result = None
                self._clear_game()
                self.messages = []
                self.player.is_ready = False
            elif reply.get("ok") and cmd == "history":
                self.messages = reply["messages"].copy()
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
                    if self._generation is not None:
                        self._generate_level()
                    elif protocol.pending or protocol.tube.can_recv(timeout=0):
                        protocol.receive(self._handle_request, self.player_id)
                    elif protocol.tube.closed["recv"]:
                        self._close(lost=True)
                        return
                except (EOFError, OSError):
                    self._close(lost=True)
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
        if ((packet["topic"] == "lobby" and cmd in
             ("prepare", "generate", "level")) or
                (packet["topic"] == "game" and cmd == "update")):
            return self._game_request(cmd, packet["data"])
        if packet["topic"] == "lobby" and cmd == "update":
            lobby = packet["data"].get("lobby")
            if type(lobby) is not dict:
                return cmd, {"ok": False, "error": "Нет снимка лобби.",
                             "error_code": "InvalidData"}
            if self.lobby and lobby.get("lobby_id") == self.lobby["lobby_id"]:
                ready = lobby.get("ready")
                if type(ready) is not dict or self.player_id not in ready:
                    return cmd, {"ok": False, "error": "Нет готовности.",
                                 "error_code": "InvalidData"}
                self.lobby = lobby
                self.player.is_ready = ready[self.player_id]
                if lobby["state"] == "waiting":
                    self._clear_game()
            return cmd, {"ok": True}
        if packet["topic"] == "chat" and cmd in ("history", "recv"):
            data = packet["data"]
            if self.lobby and data.get("lobby_id") == self.lobby["lobby_id"]:
                if cmd == "history":
                    history = data.get("messages")
                    if type(history) is not list:
                        return cmd, {"ok": False, "error": "Нет истории чата.",
                                     "error_code": "InvalidData"}
                    if len(history) >= len(self.messages):
                        self.messages = history.copy()
                else:
                    message = data.get("message")
                    if (type(message) is not dict
                            or type(message.get("message_id")) is not int):
                        return cmd, {"ok": False, "error": "Нет сообщения.",
                                     "error_code": "InvalidData"}
                    last_id = 0
                    if self.messages:
                        last_id = self.messages[-1]["message_id"]
                    if message["message_id"] > last_id:
                        self.messages.append(message)
            return cmd, {"ok": True}
        if packet["topic"] == "system" and cmd == "error":
            self.error = packet["data"].get("error")
            return cmd, {"ok": True}
        return cmd, {"ok": False, "error": "Неизвестная команда.",
                     "error_code": "UnknownCommand"}

    def _game_request(self, cmd, data):
        """Принять этап запуска или снимок игры для текущей попытки старта.

        Args:
            cmd: prepare, generate, level или update.
            data: Данные запроса сервера.

        Returns:
            Команда и результат для подтверждения через Protocol.
        """
        if (not self.lobby or data.get("lobby_id") != self.lobby["lobby_id"]
                or data.get("start_id") != self.lobby["start_id"]):
            return cmd, {"ok": False, "error": "Устаревший запрос партии."}
        if cmd == "prepare":
            self.last_result = None
            self._clear_game()
        elif cmd == "generate":
            if self.lobby["host_id"] != self.player_id:
                return cmd, {"ok": False, "error": "Карту создаёт хозяин."}
            self._generation = data
        else:
            level = data.get("level")
            if type(level) is not dict or self.player_id not in level.get(
                    "players", {}):
                return cmd, {"ok": False, "error": "Нет игрока на карте."}
            self.level = level
            if cmd == "update":
                self.game = data
                if data["state"] in ("Win", "Lose"):
                    self.last_result = data
        return cmd, {"ok": True}

    def _generate_level(self):
        """Сгенерировать карту у хозяина после ACK и отправить её серверу."""
        data = self._generation
        self._generation = None
        result = {"start_id": data["start_id"]}
        try:
            players = data["players"].copy()
            del players[self.player_id]
            second_nick, = players.values()
            rng = random.Random(data["seed"])
            level = generate_level(data["level_num"], rng, self.player,
                                   second_nick)
            positions = {pid: {"pos": player.pos}
                         for pid, player in level.players.items()}
            result["level"] = {
                "maze": level.maze, "key": level.key, "exit": level.exit,
                "players": positions, "monsters": level.monsters,
                "bonuses": list(level.bonuses.items()),
            }
        except (GenerationError, LevelError, PlaceError, KeyError, ValueError):
            result["ok"] = False
        self.protocol.request("lobby", "level", self.player_id, result)

    def _clear_game(self):
        """Освободить карту и данные партии при выходе или отмене запуска."""
        self.level = None
        self.game = None
        self._generation = None

    def _close(self, lost=False):
        """Закрыть соединение и очистить состояние клиента и игрока.

        Args:
            lost: Связь прервалась во время обмена с сервером.
        """
        if lost and not self.error:
            self.error = "Соединение с сервером потеряно."
        self.lobby = None
        self.last_result = None
        self._clear_game()
        self.messages = []
        self.player.is_ready = False
        self.protocol.tube.close()
        self.protocol = None
        self.player_id = None
        self.player.is_connected = False
