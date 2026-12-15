"""Сетевая игра в консоли: список лобби, комната, чат и партия вдвоём.

Модуль только рисует и читает клавиши. Всё общение с сервером делает
``minotaur.online.client.Client``: он сам принимает обновления в фоновом
потоке, а экраны здесь по таймеру перерисовываются по его полям.
"""

import random
from collections.abc import Callable
from typing import Any

from rich.console import Console
from rich.text import Text

from minotaur import constants
from minotaur.custom_types import Cell, Level, Player
from minotaur.game import GameState
from minotaur.menus import (
    ask_text, choose, poll_key, read_key, show_animated, show_error,
    show_screen,
)
from minotaur.online.client import Client
from minotaur.render import (
    boxed, draw, jump_warning, plural, render_credits, render_end,
    render_screen, render_spectator,
)

DEFAULT_ADDRESS = "46.23.98.58:1234"
DEFAULT_PORT = 1234
POLL_SECONDS = 0.15
MAX_MESSAGE_LENGTH = 200
LOBBY_ROWS = 6
LOST = "Соединение с сервером потеряно."
REFUSED = "Сервер отклонил подключение."
PREPARING = "Подготовка партии..."
WAITING_TURN = "Ход напарника..."
LOBBY_HINT = ("Enter готов/не готов, S старт (хозяин), E зерно (хозяин), "
              "T чат, Esc выйти")
GAME_HINT = ("w/a/s/d или стрелки шаг, пробел ждать, T чат, Esc выйти "
             "из партии")
MOVES = {"w": "up", "a": "left", "s": "down", "d": "right",
         "up": "up", "left": "left", "down": "down", "right": "right",
         "ц": "up", "ф": "left", "ы": "down", "в": "right"}
JOINABLE = ("waiting", "paused")
STATE_NAMES = {
    "waiting": "ждёт игроков", "paused": "ждёт замену",
    "preparing": "запускается", "generating": "запускается",
    "loading": "запускается", "started": "идёт игра",
}


def parse_address(text: str) -> tuple[str, int]:
    """Разбирает адрес сервера вида ``host`` или ``host:port``.

    Args:
        text: Адрес, уже прошедший ``validate_address``.

    Returns:
        Хост и порт (по умолчанию ``DEFAULT_PORT``).
    """
    host, separator, port = text.strip().rpartition(":")
    if not separator:
        return text.strip(), DEFAULT_PORT
    return host, int(port)


def validate_message(text: str) -> str | None:
    """Проверяет сообщение чата.

    Args:
        text: Введённый текст.

    Returns:
        Текст ошибки или None, если сообщение годится.
    """
    if not text.strip():
        return "Сообщение не может быть пустым"
    if len(text) > MAX_MESSAGE_LENGTH:
        return f"Сообщение длиннее {MAX_MESSAGE_LENGTH} символов"
    return None


def validate_seed(text: str) -> str | None:
    """Проверяет зерно генерации лобби.

    Args:
        text: Введённый текст; пустая строка возвращает случайную карту.

    Returns:
        Текст ошибки или None, если зерно годится.
    """
    if text and not text.lstrip("-").isdecimal():
        return "Зерно должно быть целым числом"
    return None


def to_cells(items: list[Any]) -> list[Cell]:
    """Превращает пары из JSON в клетки.

    Args:
        items: Список пар ``[row, col]``.

    Returns:
        Список клеток.
    """
    return [Cell(*item) for item in items]


def snapshot_to_game(snapshot: dict[str, Any],
                     explored: set[Cell] | None = None
                     ) -> tuple[GameState, set[Cell]]:
    """Собирает состояние для отрисовки из ``game.update`` сервера.

    Args:
        snapshot: Последний снимок партии из ``Client.game``.
        explored: Клетки, которые игрок уже видел (копится на клиенте:
            сервер их не присылает).

    Returns:
        Состояние игры (с полем ``escaped``) и клетки метки прыжка.
    """
    data = snapshot["level"]
    players = {}
    for player_id, info in data["players"].items():
        fields = dict(info)
        fields["pos"] = Cell(*fields["pos"])
        fields["cells_status"] = {
            name: to_cells(cells)
            for name, cells in fields["cells_status"].items()}
        fields["compass_path"] = to_cells(fields["compass_path"])
        players[player_id] = Player(**fields)
    key = None if data["key"] is None else Cell(*data["key"])
    level = Level(
        maze=data["maze"], exit=Cell(*data["exit"]), key=key,
        players=players,
        monsters=[(symbol, Cell(*pos)) for symbol, pos in data["monsters"]],
        bonuses={Cell(*pos): symbol for pos, symbol in data["bonuses"]},
        freeze_turns=data["freeze_turns"],
    )
    game = GameState(
        level=level, level_num=snapshot["level_num"], rng=random.Random(0),
        state=snapshot["state"], explored=set(explored or ()),
        turn=snapshot["round"], score=snapshot["score"],
        message=snapshot["message"])
    game.escaped = list(snapshot["escaped"])
    return game, set(to_cells(snapshot["minotaur_marks"]))


def remember_seen(game: GameState, player_id: str) -> None:
    """Добавляет клетки, видимые игроку сейчас, к исследованным.

    Args:
        game: Состояние игры, собранное из снимка.
        player_id: ID игрока, чья карта рисуется.
    """
    status = game.level.players[player_id].cells_status
    game.explored |= set(status["active"]) | set(status["discovered"])


def describe_lobby(lobby: dict[str, Any]) -> str:
    """Описывает лобби одной строкой для списка.

    Args:
        lobby: Снимок лобби с сервера.

    Returns:
        Строка вида «№3 Аня, 1 из 2, ждёт игроков».
    """
    state = STATE_NAMES.get(lobby["state"], lobby["state"])
    return (f"№{lobby['lobby_id']} {lobby['name']}, "
            f"{len(lobby['players'])} из 2, {state}")


def chat_line(client: Client, message: dict[str, Any]) -> str:
    """Форматирует сообщение чата.

    Args:
        client: Клиент: из него берутся ники участников.
        message: Сообщение истории лобби.

    Returns:
        Строка «Ник: текст» или просто текст для системных сообщений.
    """
    author = message.get("from")
    players = (client.lobby or {}).get("players", {})
    if author is None:
        return str(message["message"])
    return f"{players.get(author, '?')}: {message['message']}"


def render_lobby(client: Client, notice: str = "") -> Text:
    """Собирает экран комнаты лобби.

    Args:
        client: Клиент в лобби.
        notice: Сообщение об ошибке последней команды.

    Returns:
        Текст комнаты: игроки, зерно, последние сообщения и подсказка.
    """
    palette = constants.PALETTE
    lobby = client.lobby
    text = Text(f"Лобби №{lobby['lobby_id']}\n\n", style=palette["key"])
    for player_id, nick in lobby["players"].items():
        host = " (хозяин)" if player_id == lobby["host_id"] else ""
        ready = lobby["ready"][player_id]
        text.append(f"{nick}{host}: ", style=palette["text"])
        text.append("готов\n" if ready else "не готов\n",
                    style=palette["exit"] if ready else palette["muted"])
    if len(lobby["players"]) < 2:
        text.append("Ждём второго игрока...\n", style=palette["muted"])
    seed = "случайное" if lobby["seed"] is None else lobby["seed"]
    text.append(f"\nЗерно карты: {seed}\n", style=palette["text"])
    scores = lobby["last_scores"]
    if scores:
        total = sum(scores.values())
        text.append(f"Очки прошлой партии: {total}\n",
                    style=palette["text"])
    text.append("\n")
    for message in client.messages[-LOBBY_ROWS:]:
        text.append(chat_line(client, message) + "\n",
                    style=palette["muted"])
    text.append("\n" * max(0, LOBBY_ROWS - len(client.messages[-LOBBY_ROWS:]))
                + f"{notice}\n", style=palette["hunter"])
    text.append("\n" + LOBBY_HINT, style=palette["muted"])
    return text


def command_notice(reply: dict[str, Any]) -> str:
    """Достаёт из ответа сервера текст ошибки.

    Args:
        reply: Ответ сервера на команду.

    Returns:
        Пустая строка при успехе, иначе понятное сообщение.
    """
    if reply.get("ok"):
        return ""
    return str(reply.get("error", "Команда отклонена."))


def lobby_room(client: Client, key_reader: Callable[[], str],
               console: Console) -> None:
    """Показывает комнату лобби, пока игрок в ней.

    Экран перерисовывается сам, когда сервер присылает новое состояние.

    Args:
        client: Клиент, уже вошедший в лобби.
        key_reader: Функция чтения клавиши.
        console: Консоль rich.

    Raises:
        ConnectionError: Связь с сервером оборвалась.
    """
    notice, last = "", None
    while True:
        lobby = client.lobby
        if lobby is None:
            if client.protocol is None:
                raise ConnectionError(client.error or LOST)
            return
        if lobby["state"] in ("started", "paused") and client.game:
            play_online(client, key_reader, console)
            notice, last = "", None
            continue
        if lobby["state"] not in ("waiting", "started", "paused"):
            view: Any = ("busy", lobby["state"])
            if view != last:
                draw(boxed(Text(PREPARING, style=constants.PALETTE["text"])),
                     console)
                last = view
            poll_key(key_reader, POLL_SECONDS)
            continue
        view = (repr(lobby), len(client.messages), notice)
        if view != last:
            draw(boxed(render_lobby(client, notice)), console)
            last = view
        pressed = poll_key(key_reader, POLL_SECONDS)
        if pressed is None:
            continue
        notice = lobby_key(client, lobby, pressed, key_reader, console)
        if client.lobby is None and client.protocol is not None:
            return


def lobby_key(client: Client, lobby: dict[str, Any], pressed: str,
              key_reader: Callable[[], str], console: Console) -> str:
    """Выполняет команду клавиши в комнате лобби.

    Args:
        client: Клиент в лобби.
        lobby: Текущий снимок лобби.
        pressed: Нажатая клавиша.
        key_reader: Функция чтения клавиши.
        console: Консоль rich.

    Returns:
        Сообщение об ошибке для показа или пустая строка.
    """
    is_host = lobby["host_id"] == client.player_id
    pressed = pressed.lower()
    if pressed == "esc":
        return command_notice(client.leave_lobby())
    if pressed == "enter":
        if lobby["ready"].get(client.player_id):
            return command_notice(client.unready())
        return command_notice(client.ready())
    if pressed in ("s", "ы") and is_host:
        return command_notice(client.start_game())
    if pressed in ("e", "у") and is_host:
        text = ask_text("Зерно (пусто: случайное): ", validate_seed,
                        key_reader, console)
        if text is None:
            return ""
        seed = int(text) if text else None
        return command_notice(client.configure_lobby(seed=seed))
    if pressed in ("t", "е"):
        text = ask_text("Сообщение: ", validate_message, key_reader,
                        console)
        return command_notice(client.send_message(text)) if text else ""
    return ""


def game_view(client: Client, explored: set[Cell]):
    """Готовит кадр партии для игрока по последнему снимку сервера.

    Args:
        client: Клиент с полученным ``game.update``.
        explored: Накопленные исследованные клетки (меняется на месте).

    Returns:
        Кадр для печати и состояние игры.
    """
    snapshot = client.game
    game, marks = snapshot_to_game(snapshot, explored)
    me = client.player_id
    if me in game.level.players:
        remember_seen(game, me)
    explored |= game.explored
    warning = jump_warning(marks)
    player = game.level.players[me]
    if not player.is_alive or me in game.escaped:
        return render_spectator(game, me, marks, warning), game
    return render_screen(game, me, marks, warning), game


def show_result(client: Client, game: GameState,
                key_reader: Callable[[], str], console: Console) -> None:
    """Показывает итог уровня: победа, титры или поражение.

    Args:
        client: Клиент: по нему видно, пройдена ли вся кампания.
        game: Последнее состояние партии.
        key_reader: Функция чтения клавиши.
        console: Консоль rich.
    """
    if game.state == "Lose":
        show_screen(render_end(game, False), key_reader, console)
    elif client.won_campaign():
        show_animated(lambda n: render_end(game, True, n), key_reader,
                      console)
        show_animated(render_credits, key_reader, console)
    else:
        total = plural(game.level_num + 1, ("уровень", "уровня", "уровней"))
        show_screen(Text(f"Пройдено: {total}. Очки: {game.score}.\n"),
                    key_reader, console)


def play_online(client: Client, key_reader: Callable[[], str],
                console: Console) -> None:
    """Играет сетевую партию, пока она идёт.

    Args:
        client: Клиент в начатой партии.
        key_reader: Функция чтения клавиши.
        console: Консоль rich.
    """
    explored: set[Cell] = set()
    last, notice = None, ""
    while client.lobby is not None and client.game is not None:
        snapshot = client.game
        if snapshot["state"] != "Round":
            game, _ = snapshot_to_game(snapshot)
            show_result(client, game, key_reader, console)
            return
        view = (id(snapshot), notice, len(client.messages))
        if view != last:
            frame, game = game_view(client, explored)
            draw(frame, console)
            line = notice or (chat_line(client, client.messages[-1])
                              if client.messages else "")
            wait = snapshot["next_player_id"] != client.player_id
            console.print(Text(
                (WAITING_TURN + "  " if wait else "") + line,
                style=constants.PALETTE["muted"], justify="center"))
            last = view
        pressed = poll_key(key_reader, POLL_SECONDS)
        if pressed is None:
            continue
        notice = game_key(client, snapshot, pressed, key_reader, console)
        if notice == "leave":
            client.leave_lobby()
            return


def game_key(client: Client, snapshot: dict[str, Any], pressed: str,
             key_reader: Callable[[], str], console: Console) -> str:
    """Выполняет клавишу в партии.

    Args:
        client: Клиент в партии.
        snapshot: Последний снимок партии.
        pressed: Нажатая клавиша.
        key_reader: Функция чтения клавиши.
        console: Консоль rich.

    Returns:
        Сообщение об ошибке, пустая строка или ``"leave"``.
    """
    pressed = pressed.lower()
    if pressed == "esc":
        return "leave" if confirm_leave(key_reader, console) else ""
    if pressed in ("t", "е"):
        text = ask_text("Сообщение: ", validate_message, key_reader,
                        console)
        return command_notice(client.send_message(text)) if text else ""
    if snapshot["next_player_id"] != client.player_id:
        return ""
    if pressed in MOVES:
        return command_notice(client.move(MOVES[pressed]))
    if pressed == " ":
        return command_notice(client.skip())
    return ""


def confirm_leave(key_reader: Callable[[], str], console: Console) -> bool:
    """Спрашивает, действительно ли выйти из партии.

    Args:
        key_reader: Функция чтения клавиши.
        console: Консоль rich.

    Returns:
        True, если игрок выбрал выход.
    """
    index = choose("Выйти из партии?", ["Остаться", "Выйти"], (),
                   key_reader, console)
    return index == 1


def browse_lobbies(client: Client, key_reader: Callable[[], str],
                   console: Console, room: Callable[..., None] | None = None
                   ) -> None:
    """Показывает список лобби и ведёт игрока в комнату.

    Args:
        client: Подключённый клиент.
        key_reader: Функция чтения клавиши.
        console: Консоль rich.
        room: Экран комнаты (по умолчанию ``lobby_room``).

    Raises:
        ConnectionError: Связь с сервером оборвалась.
    """
    while True:
        reply = client.list_lobbies()
        lobbies = [lobby for lobby in reply.get("lobbies", [])
                   if lobby["state"] in JOINABLE
                   and len(lobby["players"]) < 2]
        items = (["Создать лобби"] + [describe_lobby(x) for x in lobbies]
                 + ["Обновить список", "Назад"])
        index = choose("Игра по сети", items, (), key_reader, console)
        if index is None or index == len(items) - 1:
            return
        if index == len(items) - 2:
            continue
        if index == 0:
            reply = client.create_lobby()
        else:
            reply = client.join_lobby(lobbies[index - 1]["lobby_id"])
        if not reply.get("ok"):
            show_error(command_notice(reply), console, key_reader)
            continue
        (room or lobby_room)(client, key_reader, console)


def online_session(nick: str, address: str,
                   key_reader: Callable[[], str] = read_key,
                   console: Console | None = None,
                   client_factory: Callable[[Player], Client] = Client,
                   room: Callable[..., None] | None = None) -> None:
    """Подключается к серверу и ведёт игрока по лобби до выхода.

    Любая сетевая ошибка превращается в понятное сообщение: игра не падает.

    Args:
        nick: Ник игрока.
        address: Адрес сервера ``host`` или ``host:port``.
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.
        client_factory: Создаёт клиента (подменяется в тестах).
        room: Экран комнаты лобби (по умолчанию ``lobby_room``).
    """
    console = console or Console()
    client = client_factory(Player(pos=Cell(0, 0), nick=nick))
    host, port = parse_address(address)
    try:
        reply = client.connect(host, port)
        if not reply.get("ok"):
            show_error(str(reply.get("error", REFUSED)), console,
                       key_reader)
            return
        browse_lobbies(client, key_reader, console, room)
    except (ConnectionError, EOFError, OSError, RuntimeError) as error:
        show_error(client.error or str(error) or LOST, console, key_reader)
    finally:
        if client.protocol is not None:
            try:
                client.disconnect()
            except (EOFError, OSError, RuntimeError):
                pass
