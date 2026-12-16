"""Сетевая игра на одном живом экране: комната или карта и чат рядом.

Клавиши читаются сразу, команды уходят серверу в фоне, а сообщение
набирается прямо в окне чата.
"""

import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from rich import box
from rich.align import Align
from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from minotaur import netplay
from minotaur.constants import LEVEL_SIZES, MAX_LEVEL, PALETTE
from minotaur.custom_types import Cell, Player
from minotaur.game import GameState
from minotaur.menus import read_key
from minotaur.netplay import (
    JOINABLE, LOST, MAX_MESSAGE_LENGTH, MOVES, PREPARING, REFUSED,
    WAITING_TURN, command_notice, parse_address, remember_seen, show_result,
    snapshot_to_game, validate_seed,
)
from minotaur.online.bot import choose_move
from minotaur.online.client import Client
from minotaur.render import (
    TITLE, TURN_FORMS, find_ally, jump_warning, plural, render_map,
)
from minotaur.tui.keyboard import Keyboard

POLL_SECONDS = 0.03
PENDING_RETRIES = 40
PENDING_DELAY = 0.05
BOT_DELAY = 0.2
RESULT_SECONDS = 4
# Рамка карты одна на все уровни: по самому большому лабиринту.
MAP_WIDTH = max(cols for _, cols in LEVEL_SIZES) + 4
MAP_HEIGHT = max(rows for rows, _ in LEVEL_SIZES) + 2
LOBBY_HEIGHT = 14
STATUS_HEIGHT = 8
SIDE_MIN, SIDE_MAX, SIDE_WIDE = 32, 46, 56
WIDE_SCREEN = 140
STACKED_CHAT_HEIGHT = 6
LEAVE_AGAIN = "Esc ещё раз — выйти из партии"
GAME_KEYS = "wasd/стрелки — шаг · пробел — ждать · Esc×2 — выход"
LOBBY_KEYS = "Enter — готов · T — чат · Esc — выйти"
HOST_KEYS = " · S — старт · E — зерно"
BOT_KEY = " · B — бот"
BOT_NICKS = ("Сергей Юрьевич", "Аркадий Аркадьевич")
MAIN_SCRIPT = Path(__file__).resolve().parents[2] / "main.py"
GAME_CHAT_HINT = "T/Enter — написать"
LOBBY_CHAT_HINT = "T — написать"


class LineInput:
    """Строка ввода в окне чата; ``purpose`` — ``chat``, ``seed`` или None."""

    def __init__(self) -> None:
        """Создаёт закрытую строку ввода."""
        self.purpose: str | None = None
        self.prompt = self.buffer = ""

    def open(self, purpose: str, prompt: str) -> None:
        """Открывает ввод с подписью ``prompt``."""
        self.purpose, self.prompt, self.buffer = purpose, prompt, ""

    def key(self, pressed: str) -> str | None:
        """Обрабатывает клавишу; после Enter возвращает введённый текст."""
        if pressed in ("esc", "enter"):
            self.purpose = None
            return self.buffer if pressed == "enter" else None
        if pressed == "backspace":
            self.buffer = self.buffer[:-1]
        elif (len(pressed) == 1 and pressed.isprintable()
              and len(self.buffer) < MAX_MESSAGE_LENGTH):
            self.buffer += pressed
        return None


class Sender:
    """Шлёт команды серверу в фоне по одной; ``notice`` — последняя ошибка."""

    def __init__(self) -> None:
        """Создаёт поток отправки."""
        self._pool = ThreadPoolExecutor(max_workers=1)
        self.notice = ""
        self.busy = False

    def send(self, command: Callable[..., dict[str, Any]], *args: Any,
             move: bool = False) -> None:
        """Ставит команду в очередь; ход не шлётся, пока прошлый в пути."""
        if move and self.busy:
            return
        self.busy = self.busy or move

        def attempt() -> dict[str, Any]:
            # Сервер принимает ход, только когда оба игрока подтвердили
            # прошлый снимок: при быстром нажатии ход повторяется.
            for _ in range(PENDING_RETRIES):
                reply = command(*args)
                if not move or reply.get("error_code") != "UpdatePending":
                    break
                time.sleep(PENDING_DELAY)
            return reply

        def done(future: Future) -> None:
            self.busy = self.busy and not move
            try:
                self.notice = command_notice(future.result())
            except (ConnectionError, EOFError, OSError, RuntimeError):
                self.notice = LOST

        self._pool.submit(attempt).add_done_callback(done)

    def close(self) -> None:
        """Останавливает поток, не дожидаясь неотправленных команд."""
        self._pool.shutdown(wait=False, cancel_futures=True)


def chat_lines(client: Client) -> Text:
    """Собирает историю чата цветным текстом: по строке на сообщение."""
    players = (client.lobby or {}).get("players", {})
    lines = []
    for message in client.messages:
        author = message.get("from")
        if author is None:
            lines.append(Text(str(message["message"]),
                              style=PALETTE["muted"]))
            continue
        color = PALETTE["player" if author == client.player_id else "ally"]
        line = Text(f"{players.get(author, '?')}: ", style=f"bold {color}")
        lines.append(line.append(str(message["message"]),
                                 style=PALETTE["text"]))
    return Text("\n").join(lines)


def render_chat(client: Client, line: LineInput, hint: str, width: int,
                height: int, console: Console) -> Panel:
    """Рисует окно чата размером с рамкой: сообщения и строка ввода внизу."""
    inner, rows = width - 4, max(1, height - 3)
    wrapped = list(chat_lines(client).wrap(console, inner))[-rows:]
    body = Text("\n" * (rows - len(wrapped)))
    body.append_text(Text("\n").join(wrapped))
    active = line.purpose is not None
    if active:
        visible = (line.prompt + line.buffer)[-(inner - 1):]
        entry = Text(visible + "▏", style=PALETTE["key"])
    else:
        entry = Text(hint, style=PALETTE["muted"])
    return frame_panel(Group(body, entry), "Чат", width, height, active)


def frame_panel(content: RenderableType, title: str, width: int,
                height: int, active: bool = False) -> Panel:
    """Рамка заданного размера в общем стиле экрана."""
    return Panel(content, title=Text(title, style=PALETTE["key"]),
                 box=box.ROUNDED, width=width, height=height, padding=(0, 1),
                 border_style=PALETTE["key" if active else "muted"])


def compose(left: Callable[[int], Panel],
            chat: Callable[[int, int], Panel], bar: Text, console: Console,
            side: Callable[[int], Panel] | None = None,
            rows: int = MAP_HEIGHT, least: int = MAP_HEIGHT
            ) -> RenderableType:
    """Раскладывает экран: слева рамка, справа статус и чат, внизу строка.

    Высота постоянная (``rows``) и не тянется за окном; сообщения и
    уведомления ничего не сдвигают. Только в низком окне рамки сжимаются,
    но не ниже ``least``.

    Args:
        left: Рисует левую рамку (карту или комнату) по высоте.
        chat: Рисует чат по ширине и высоте.
        bar: Нижняя строка: подсказка или уведомление.
        console: Консоль rich.
        side: Рисует панель статуса над чатом по ширине, если она нужна.
        rows: Высота рамок.
        least: Меньше этого рамку не сжимать даже в низком окне.
    """
    width, height = console.size
    column = rows if height > rows else max(height - 1, least)
    bar.no_wrap, bar.overflow, bar.justify = True, "ellipsis", "center"
    if width < MAP_WIDTH + 1 + SIDE_MIN:
        # Узкое окно: всё в столбик, чату остаются последние строки.
        size = min(width, SIDE_MAX)
        parts = [left(least), chat(size, STACKED_CHAT_HEIGHT)]
        if side is not None:
            parts.insert(1, side(size))
        return Group(*parts, bar)
    limit = SIDE_WIDE if width >= WIDE_SCREEN else SIDE_MAX
    size = max(SIDE_MIN, min(width - MAP_WIDTH - 3, limit))
    right: RenderableType = chat(size, column)
    if side is not None:
        right = Group(side(size), chat(size, column - STATUS_HEIGHT))
    grid = Table.grid(padding=(0, 1))
    grid.add_row(left(column), right)
    layout = Table.grid()
    layout.width = MAP_WIDTH + 1 + size
    layout.add_row(grid)
    layout.add_row(bar)
    return Align.center(layout, vertical="middle", height=height)


def render_room(client: Client, lobby: dict[str, Any], height: int) -> Panel:
    """Рисует комнату лобби: игроки, готовность, зерно и очки."""
    title = f"Лобби №{lobby['lobby_id']}"
    if lobby["state"] not in JOINABLE + ("started",):
        return frame_panel(Text(PREPARING, style=PALETTE["text"]), title,
                           MAP_WIDTH, height)
    text = Text()
    for player_id, nick in lobby["players"].items():
        host = " (хозяин)" if player_id == lobby["host_id"] else ""
        you = " — вы" if player_id == client.player_id else ""
        ready = lobby["ready"][player_id]
        text.append(f"{nick}{host}{you}\n", style=PALETTE["text"])
        text.append("  готов\n" if ready else "  не готов\n",
                    style=PALETTE["exit" if ready else "muted"])
    if len(lobby["players"]) < 2:
        text.append("Ждём второго игрока...\n", style=PALETTE["muted"])
    seed = "случайное" if lobby["seed"] is None else lobby["seed"]
    text.append(f"\nЗерно: {seed}\n", style=PALETTE["text"])
    if lobby["last_scores"]:
        total = sum(lobby["last_scores"].values())
        text.append(f"Очки прошлой партии: {total}\n", style=PALETTE["text"])
    return frame_panel(text, title, MAP_WIDTH, height)


def game_parts(client: Client, explored: set[Cell]
               ) -> tuple[GameState, str, set[Cell], str]:
    """Разбирает снимок партии: чью карту показать и с каким заголовком.

    Args:
        client: Клиент с полученным ``game.update``.
        explored: Накопленные исследованные клетки (меняется на месте).

    Returns:
        Состояние игры, ID того, чьими глазами смотрим, метки прыжка и
        заголовок рамки (выбывший наблюдает за напарником).
    """
    game, marks = snapshot_to_game(client.game, explored)
    me, title = client.player_id, TITLE
    remember_seen(game, me)
    explored |= game.explored
    viewer = me
    if not game.level.players[me].is_alive or me in game.escaped:
        ally = find_ally(game, me)
        if ally is not None:
            viewer = ally
            title = f"наблюдение: {game.level.players[ally].nick}"
    return game, viewer, marks, title


def render_map_box(game: GameState, viewer: str, marks: set[Cell],
                   title: str, height: int) -> Panel:
    """Рисует карту по центру рамки постоянного размера."""
    rows = render_map(game, viewer, marks)
    rows.rstrip()
    lines = rows.split("\n")
    # Отступ ставим сами: rich обрезает пробелы в конце строк с туманом.
    pad = Text(" " * ((MAP_WIDTH - 4 - max(x.cell_len for x in lines)) // 2))
    body = Text("\n").join(pad + line for line in lines)
    return frame_panel(Align(body, vertical="middle", height=height - 2),
                       title, MAP_WIDTH, height)


def render_status(game: GameState, viewer: str, marks: set[Cell],
                  width: int) -> Panel:
    """Рисует панель статуса: уровень, очки, предметы и предупреждения."""
    level, player = game.level, game.level.players[viewer]
    freeze = (plural(level.freeze_turns, TURN_FORMS)
              if level.freeze_turns > 0 else "нет")
    text = Text("\n".join([
        f"Ур. {game.level_num + 1}/{MAX_LEVEL} · Очки {game.score} · "
        f"{plural(game.turn, TURN_FORMS)}",
        f"Ключ: {'есть' if level.is_key_taken else 'нет'} · "
        f"Заморозка: {freeze}",
        f"Факел: {'да' if player.torch_active else 'нет'} · "
        f"Компас: {'да' if player.compass_active else 'нет'}",
        " · ".join(f"{other.nick}: {other.score}"
                   + ("" if other.is_alive else " (пойман)")
                   for other in level.players.values()),
    ]), style=PALETTE["text"])
    # Предупреждение выше сообщения: длинное сообщение обрежется по
    # высоте панели, а предупреждение о прыжке останется видно.
    warning = jump_warning(marks)
    if warning:
        text.append(f"\n{warning}", style=f"bold {PALETTE['jump']}")
    text.append(f"\n{game.message}", style=PALETTE["key"])
    return frame_panel(text, "Статус", width, STATUS_HEIGHT)


class Room:
    """Комната лобби и партия в ней на одном живом экране."""

    def __init__(self, client: Client, keyboard: Keyboard | None,
                 console: Console, autopilot: bool = False,
                 seed: int | None = None, address: str | None = None,
                 follow: bool = False) -> None:
        """Готовит экран для клиента, уже вошедшего в лобби.

        Args:
            client: Клиент в лобби.
            keyboard: Клавиатура сессии или None для бота без терминала.
            console: Консоль rich.
            autopilot: Играет бот: сам готов, стартует (хозяин) и ходит.
            seed: Зерно карты, которое бот-хозяин ставит в лобби.
            address: Адрес сервера; нужен, чтобы позвать бота клавишей B.
            follow: Бот пришёл по зову и уходит, когда остался один.
        """
        self.client, self.keyboard, self.console = client, keyboard, console
        self.autopilot, self.seed = autopilot, seed
        self.bot_at = 0.0
        self.acted: Any = None
        self.line = LineInput()
        self.sender = Sender()
        self.explored: set[Cell] = set()
        self.level_key: Any = None
        self.shown: Any = None
        self.confirm = False
        self.address, self.follow = address, follow
        self.bot: subprocess.Popen | None = None

    def run(self) -> None:
        """Показывает комнату и партии, пока игрок не выйдет из лобби."""
        try:
            if self.keyboard is None:
                self._loop(None)
                return
            while True:
                with Live(console=self.console, screen=True,
                          auto_refresh=False) as live:
                    game = self._loop(live)
                if game is None:
                    return
                self.keyboard.clear()
                show_result(self.client, game, self._result_key,
                            self.console)
        finally:
            self.sender.close()
            if self.bot is not None:
                self.bot.terminate()
                self.bot.wait()

    def _can_call_bot(self, lobby: dict[str, Any]) -> bool:
        """Можно ли позвать напарника в это лобби."""
        return (self.address is not None and lobby["state"] == "waiting"
                and len(lobby["players"]) == 1)

    def call_bot(self, lobby: dict[str, Any]) -> None:
        """Запускает бота фоновым процессом и зовёт его в это лобби."""
        if self.bot is not None or not self._can_call_bot(lobby):
            return
        nick = next(n for n in BOT_NICKS if n not in lobby["players"].values())
        self.sender.notice = ""
        try:
            self.bot = subprocess.Popen(
                [sys.executable, str(MAIN_SCRIPT), "--bot", nick, "--headless",
                 "--server", self.address, "--join", str(lobby["lobby_id"])],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
        except OSError:
            self.sender.notice = "Не удалось запустить бота. B — повторить"

    def _loop(self, live: Live | None):
        """Рисует экран и разбирает клавиши до итога уровня или выхода.

        Raises:
            ConnectionError: Связь с сервером оборвалась.
        """
        client, last = self.client, None
        while True:
            lobby = client.lobby
            if lobby is None:
                if client.protocol is None:
                    raise ConnectionError(client.error or LOST)
                return None
            snapshot = client.game if lobby["state"] in (
                "started", "paused") else None
            # Сервер может успеть сменить карту до следующего кадра.
            result = client.last_result
            if result is not None and result is not self.shown:
                self.shown = result
                if live is None:
                    time.sleep(RESULT_SECONDS)
                    continue
                return snapshot_to_game(result)[0]
            if snapshot is not None and snapshot["state"] != "Round":
                snapshot = None
            if self.autopilot:
                self._autoplay(lobby, snapshot)
            if live is None:
                time.sleep(POLL_SECONDS)
                continue
            if self.bot is not None and self.bot.poll() is not None:
                if self.bot.returncode and self._can_call_bot(lobby):
                    self.sender.notice = "Бот не подключился. B — повторить"
                self.bot = None
            view = (repr(lobby), id(snapshot), len(client.messages),
                    self.line.purpose, self.line.buffer, self.sender.notice,
                    self.bot, self.confirm, self.console.size)
            if view != last:
                live.update(self._frame(lobby, snapshot), refresh=True)
                last = view
            pressed = self.keyboard.poll(POLL_SECONDS)
            if pressed is not None:
                self._key(pressed, lobby, snapshot)

    def _result_key(self) -> str:
        """Клавиша для экрана итога; у бота он сам закрывается."""
        if not self.autopilot:
            return self.keyboard.read()
        return self.keyboard.poll(RESULT_SECONDS) or "enter"

    def _autoplay(self, lobby: dict[str, Any],
                  snapshot: dict[str, Any] | None) -> None:
        """Делает за бота следующее действие, не чаще ``BOT_DELAY``."""
        now = time.monotonic()
        if self.sender.busy or now < self.bot_at:
            return
        self.bot_at = now + BOT_DELAY
        client, send, me = self.client, self.sender.send, self.client.player_id
        if self.follow and len(lobby["players"]) < 2:
            # Бота позвали в это лобби: игрок ушёл — уходит и он.
            send(client.leave_lobby)
            return
        if snapshot is None:
            if lobby["state"] != "waiting":
                return
            host = lobby["host_id"] == me
            if not lobby["ready"].get(me):
                if host and self.seed not in (None, lobby["seed"]):
                    send(lambda: client.configure_lobby(seed=self.seed))
                send(client.ready)
            elif host and lobby["can_start"]:
                send(client.start_game)
            return
        if lobby["state"] != "started" or snapshot["next_player_id"] != me:
            return
        if snapshot is self.acted and not self.sender.notice:
            return
        self.acted = snapshot
        move = choose_move(snapshot, me)
        if move is None:
            send(client.skip, move=True)
        else:
            send(self._bot_move, move, move=True)

    def _bot_move(self, move: str) -> dict[str, Any]:
        """Пропускает ход, если сервер отклонил выбранное направление."""
        reply = self.client.move(move)
        if reply.get("error_code") == "InvalidMove":
            return self.client.skip()
        return reply

    def _frame(self, lobby: dict[str, Any],
               snapshot: dict[str, Any] | None) -> RenderableType:
        """Собирает кадр: комната или карта со статусом, чат и строка."""
        bar = self._bar(lobby, snapshot)
        if snapshot is None:
            return compose(
                lambda height: render_room(self.client, lobby, height),
                self._chat(LOBBY_CHAT_HINT), bar, self.console,
                rows=LOBBY_HEIGHT, least=LOBBY_HEIGHT)
        key = (lobby["start_id"], snapshot["level_num"])
        if key != self.level_key:
            self.level_key, self.explored = key, set()
        game, viewer, marks, title = game_parts(self.client, self.explored)
        return compose(
            lambda height: render_map_box(game, viewer, marks, title,
                                          height),
            self._chat(GAME_CHAT_HINT), bar, self.console,
            lambda width: render_status(game, viewer, marks, width),
            least=max(len(game.level.maze) + 2, STATUS_HEIGHT + 4))

    def _chat(self, hint: str) -> Callable[[int, int], Panel]:
        """Возвращает функцию, рисующую чат по ширине и высоте."""
        return lambda width, height: render_chat(
            self.client, self.line, hint, width, height, self.console)

    def _bar(self, lobby: dict[str, Any],
             snapshot: dict[str, Any] | None) -> Text:
        """Нижняя строка: уведомление, если есть, иначе подсказка клавиш."""
        alert = PALETTE["hunter"]
        if snapshot is not None and self.confirm:
            return Text(LEAVE_AGAIN, style=alert)
        if self.sender.notice:
            return Text(self.sender.notice, style=alert)
        if snapshot is None:
            host = lobby["host_id"] == self.client.player_id
            alone = self._can_call_bot(lobby)
            if alone and self.bot is not None:
                return Text("Зовём бота...", style=PALETTE["muted"])
            return Text(LOBBY_KEYS + (BOT_KEY if alone else "")
                        + (HOST_KEYS if host else ""),
                        style=PALETTE["muted"])
        wait = snapshot["next_player_id"] != self.client.player_id
        return Text((f"{WAITING_TURN} · " if wait else "") + GAME_KEYS,
                    style=PALETTE["muted"])

    def _key(self, pressed: str, lobby: dict[str, Any],
             snapshot: dict[str, Any] | None) -> None:
        """Выполняет клавишу: ввод в чат, команда лобби или ход."""
        client, send = self.client, self.sender.send
        if self.line.purpose is not None:
            purpose, text = self.line.purpose, self.line.key(pressed)
            text = None if text is None else text.strip()
            if text and purpose == "chat":
                send(client.send_message, text)
            elif text is not None and purpose == "seed":
                self.sender.notice = validate_seed(text) or ""
                if not self.sender.notice:
                    send(lambda: client.configure_lobby(
                        seed=int(text) if text else None))
            return
        pressed = pressed.lower()
        confirm, self.confirm = self.confirm, False
        is_host = lobby["host_id"] == client.player_id
        if pressed in ("t", "е") or (snapshot and pressed == "enter"):
            self.line.open("chat", "> ")
        elif snapshot is None and pressed == "esc":
            send(client.leave_lobby)
        elif snapshot is None and pressed == "enter":
            ready = lobby["ready"].get(client.player_id)
            send(client.unready if ready else client.ready)
        elif snapshot is None and pressed in ("s", "ы") and is_host:
            send(client.start_game)
        elif snapshot is None and pressed in ("b", "и"):
            self.call_bot(lobby)
        elif snapshot is None and pressed in ("e", "у") and is_host:
            self.line.open("seed", "Зерно (пусто: случайное): ")
        elif snapshot is None:
            return
        elif pressed == "esc":
            if confirm:
                send(client.leave_lobby)
            self.confirm = not confirm
        elif snapshot["next_player_id"] != client.player_id:
            return
        elif pressed in MOVES:
            send(client.move, MOVES[pressed], move=True)
        elif pressed == " ":
            send(client.skip, move=True)


def online_session(nick: str, address: str,
                   key_reader: Callable[[], str] = read_key,
                   console: Console | None = None,
                   client_factory: Callable[[Player], Client] = Client
                   ) -> None:
    """Как ``netplay.online_session``, но с ``Keyboard`` и экраном ``Room``.

    ``key_reader`` не используется и оставлен для совместимости подписи.
    """
    console = console or Console()
    with Keyboard() as keyboard:
        netplay.online_session(
            nick, address, keyboard.read, console, client_factory,
            lambda client, _, console: Room(client, keyboard, console,
                                            address=address).run())


def _enter_lobby(client: Client) -> dict[str, Any]:
    """Ищет ожидающего напарника или создаёт своё лобби."""
    for lobby in client.list_lobbies().get("lobbies", []):
        if lobby["state"] == "waiting" and len(lobby["players"]) == 1:
            return client.join_lobby(lobby["lobby_id"])
    return client.create_lobby()


def bot_session(nick: str, address: str, seed: int | None = None,
                headless: bool = False, lobby_id: int | None = None) -> None:
    """Играет ботом: входит в ждущее лобби или создаёт своё и играет.

    Так играют два бота на показе (каждый в своём окне) или бот с
    человеком. Работает до Ctrl+C.

    Args:
        nick: Ник бота.
        address: Адрес сервера ``host`` или ``host:port``.
        seed: Зерно карты, если бот станет хозяином лобби.
        headless: Не рисовать экран.
        lobby_id: Войти только в это лобби (бота позвали клавишей B) и
            выйти, когда игрок из него ушёл.

    Raises:
        ConnectionError: Сервер недоступен или отклонил подключение.
    """
    console = Console(quiet=headless)
    client = Client(Player(pos=Cell(0, 0), nick=nick))
    with nullcontext() if headless else Keyboard() as keyboard:
        server = parse_address(address)
        reply = client.connect(*server)
        if (lobby_id is not None and nick == BOT_NICKS[0]
                and reply.get("error_code") == "PlayerAlreadyConnected"):
            # Ник может быть занят и за пределами нашего лобби.
            client.player.nick = BOT_NICKS[1]
            reply = client.connect(*server)
        if not reply.get("ok"):
            raise ConnectionError(str(reply.get("error", REFUSED)))
        try:
            if lobby_id is not None:
                reply = client.join_lobby(lobby_id)
                if not reply.get("ok"):
                    raise ConnectionError(command_notice(reply))
                Room(client, keyboard, console, True, seed,
                     follow=True).run()
                return
            while client.protocol is not None:
                reply = _enter_lobby(client)
                if reply.get("ok"):
                    Room(client, keyboard, console, True, seed).run()
                else:
                    time.sleep(1)
        finally:
            if client.protocol is not None:
                client.disconnect()
