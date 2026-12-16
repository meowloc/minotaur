"""Запуск игры «Минотавр» в консоли: меню и игровой цикл."""

import argparse
import random
from collections.abc import Callable
from pathlib import Path

from rich.console import Console
from rich.text import Text

from minotaur import constants
from minotaur.custom_types import Cell, Level, Player
from minotaur.exceptions import MinotaurError, MovementError
from minotaur.game import GameState, fog, lose, step
from minotaur.levels import generate_level, load_level
from minotaur.menus import (
    MainChoice, PauseChoice, ask_text, main_menu, pause_menu, read_key,
    show_animated, show_error, show_screen, validate_address, validate_nick,
)
from minotaur.monsters import Hunter, Minotaur, Monster, Phase, Wanderer
from minotaur.netplay import DEFAULT_ADDRESS, LOST
from minotaur.tui.online import bot_session, online_session
from minotaur.savegame import has_save, load_game, save_game, delete_save
from minotaur.render import (
    draw, jump_warning, render_credits, render_end, render_help,
    render_screen,
)

MONSTER_TYPES = {
    constants.HUNTER: Hunter,
    constants.WANDERER: Wanderer,
    constants.MINOTAUR: Minotaur,
}
KEY_ALIASES = {
    "ц": "w", "ф": "a", "ы": "s", "в": "d", "р": "h", "з": "p",
    "up": "w", "left": "a", "down": "s", "right": "d",
}
PAUSE_KEYS = ("p", "esc")
HELP_KEY = "h"
DEBUG_NICK = "op"
DEBUG_KEY = ":"
DEBUG_HELP = "Отладка (:): level N, key, tp, next, win, lose, god, nc"
SAVED = "Партия сохранена."
SAVE_DELETED = "Сохранение удалено."
NO_SAVE_FOUND = "Сохранение не найдено."
LEVEL_DONE = "Уровень пройден! Очки: {score}.\n"
BUILD_FAILED = "Не удалось построить уровень: {error}"
UNEXPECTED = "Непредвиденная ошибка: {error}. Игра продолжается."
BAD_SERVER = "Неверный адрес сервера: {error}"
BAD_SAVES = "Папка сохранений недоступна: {error}"
BAD_BOT = "Неверный ник бота: {error}"
DEFAULT_SAVES = "saves"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Разбирает аргументы командной строки.

    Args:
        argv: Аргументы без имени программы; по умолчанию из ``sys.argv``.

    Returns:
        Разобранные аргументы: ``seed`` (зерно генерации или None),
        ``saves`` (папка сохранений), ``level`` (файл уровня или None),
        ``server`` (адрес сервера ``host[:port]``), ``bot`` (ник бота или
        None), ``headless`` (бот без экрана) и ``join`` (номер лобби для
        бота или None).
    """
    parser = argparse.ArgumentParser(
        prog="main.py", description="Минотавр: консольная игра-лабиринт.")
    parser.add_argument("--seed", type=int, default=None,
                        help="зерно генерации: те же лабиринты")
    parser.add_argument("--saves", type=Path, default=Path(DEFAULT_SAVES),
                        metavar="ПАПКА",
                        help="папка сохранений (по умолчанию: %(default)s)")
    parser.add_argument("--level", type=Path, default=None, metavar="ФАЙЛ",
                        help="сыграть уровень из JSON-файла "
                             "вместо случайного")
    parser.add_argument("--server", default=DEFAULT_ADDRESS,
                        metavar="АДРЕС",
                        help="сервер сетевой игры host[:port] "
                             "(по умолчанию: %(default)s)")
    parser.add_argument("--bot", metavar="НИК",
                        help="играть по сети ботом с этим ником: он сам "
                             "входит в лобби и ходит")
    parser.add_argument("--headless", action="store_true",
                        help="с --bot: не рисовать экран")
    parser.add_argument("--join", type=int, default=None, metavar="НОМЕР",
                        help="с --bot: войти только в лобби с этим номером")
    return parser.parse_args(argv)


def make_monsters(game: GameState) -> list[Monster]:
    """Создаёт объекты монстров по списку на уровне.

    Args:
        game: Состояние игры с готовым уровнем.

    Returns:
        Монстры в том же порядке, что и ``level.monsters``.
    """
    return [MONSTER_TYPES[symbol](position)
            for symbol, position in game.level.monsters]


def start_level(level_num: int, rng: random.Random, nick: str,
                score: int = 0, level: Level | None = None
                ) -> tuple[GameState, list[Monster], str]:
    """Генерирует уровень и готовит его к игре.

    Args:
        level_num: Индекс уровня с нуля.
        rng: Общий генератор случайных чисел.
        nick: Ник игрока.
        score: Очки, набранные на прошлых уровнях.
        level: Готовый уровень из файла; тогда он не генерируется, и
            за него играет первый игрок файла.

    Returns:
        Состояние игры, монстры и ID игрока.

    Raises:
        MinotaurError: Не удалось построить уровень.
    """
    if level is None:
        player = Player(nick=nick, pos=Cell(0, 0), score=score)
        level = generate_level(level_num, rng, player)
    else:
        first_id = next(iter(level.players))
        level.players = {first_id: level.players[first_id]}
        level.players[first_id].nick = nick
    game = GameState(level=level, level_num=level_num, rng=rng, score=score)
    player_id = next(iter(level.players))
    fog(game, player_id)
    return game, make_monsters(game), player_id


def jump_marks(monsters: list[Monster]) -> set[Cell]:
    """Собирает клетки метки прыжка всех Минотавров.

    Args:
        monsters: Монстры уровня.

    Returns:
        Клетки, где нужно рисовать «!».
    """
    marks: set[Cell] = set()
    for monster in monsters:
        if isinstance(monster, Minotaur):
            marks |= monster.mark
    return marks


def minotaur_warning(monsters: list[Monster]) -> str:
    """Составляет предупреждение, если Минотавр целится.

    Args:
        monsters: Монстры уровня.

    Returns:
        Текст для строки состояния или пустая строка.
    """
    aiming = [monster for monster in monsters
              if isinstance(monster, Minotaur) and monster.phase is Phase.AIM]
    if not aiming:
        return ""
    return jump_warning(jump_marks(monsters),
                        min(monster.turns_left for monster in aiming))


def debug_command(text: str, game: GameState, monsters: list[Monster],
                  player_id: str, rng: random.Random, nick: str,
                  debug: dict[str, bool]
                  ) -> tuple[GameState, list[Monster], str]:
    """Выполняет команду отладки, доступную нику ``op``.

    Команды: ``level N`` (перейти на уровень), ``key`` (взять ключ),
    ``tp`` (к ключу, а если он взят, к выходу), ``next`` (пройти
    уровень), ``win`` (пройти всю игру), ``lose`` (проиграть), ``god``
    (неуязвимость, вкл/выкл), ``noclip`` или ``nc`` (ходить сквозь
    стены, вкл/выкл). Результат команды попадает в ``game.message``.

    Args:
        text: Введённая команда.
        game: Состояние игры.
        monsters: Монстры уровня.
        player_id: ID игрока.
        rng: Общий генератор случайных чисел.
        nick: Ник игрока.
        debug: Режимы отладки: ключи ``god`` и ``noclip``.

    Returns:
        Состояние игры, монстры и ID игрока (они меняются при ``level``).
    """
    name, _, arg = text.strip().lower().partition(" ")
    name = "noclip" if name == "nc" else name
    level, player = game.level, game.level.players[player_id]
    game.message = DEBUG_HELP
    if name == "level" and arg.isdecimal() and (
            1 <= int(arg) <= constants.MAX_LEVEL):
        game, monsters, player_id = start_level(
            int(arg) - 1, rng, nick, game.score)
        game.message = f"Отладка: уровень {arg}"
    elif name == "key":
        level.key, game.message = None, "Отладка: ключ взят"
    elif name == "tp":
        player.pos = level.key or level.exit
        fog(game, player_id)
        game.message = "Отладка: телепорт"
    elif name in ("god", "noclip"):
        debug[name] = not debug.get(name, False)
        state = "вкл" if debug[name] else "выкл"
        game.message = f"Отладка: {name} {state}"
    elif name in ("next", "win"):
        if name == "win":
            game, monsters, player_id = start_level(
                constants.MAX_LEVEL - 1, rng, nick, game.score)
            level, player = game.level, game.level.players[player_id]
        level.key, player.pos = None, level.exit
        step(game, player_id, " ", monsters)
    elif name == "lose":
        debug["god"] = False
        for gamer in level.players.values():
            gamer.is_alive = False
        game.state = "Round"
        lose(game)
    return game, monsters, player_id


def revive(game: GameState) -> None:
    """Возвращает пойманных игроков в строй (режим ``god``).

    После проигрыша раунд остаётся «незаконченным»: ``players_old_pos``
    нужно очистить, иначе следующий шаг отклоняется как «очередь ещё
    не настала».

    Args:
        game: Состояние игры.
    """
    game.state = "Round"
    game.players_old_pos.clear()
    for player in game.level.players.values():
        player.is_alive = True


def carve_wall(game: GameState, player_id: str, pressed: str) -> None:
    """Пробивает стену на пути игрока (режим ``noclip``).

    Внешняя граница карты остаётся целой.

    Args:
        game: Состояние игры.
        player_id: ID игрока.
        pressed: Нажатая клавиша.
    """
    action = constants.KEY_BINDINGS[pressed]
    if action not in constants.DIRECTIONS:
        return
    d_row, d_col = constants.DIRECTIONS[action]
    row, col = game.level.players[player_id].pos
    row, col = row + d_row, col + d_col
    maze = game.level.maze
    if 0 < row < len(maze) - 1 and 0 < col < len(maze[0]) - 1:
        maze[row][col] = constants.FILE_AIR


def handle_pause(key_reader: Callable[[], str], console: Console,
                 game: GameState, saves: Path) -> bool:
    """Показывает меню паузы и выполняет выбранное действие.

    Args:
        key_reader: Функция чтения клавиши.
        console: Консоль rich.
        game: Состояние игры, которое сохраняется по пункту «Сохранить».
        saves: Папка сохранений.

    Returns:
        True, если нужно выйти из партии в главное меню.
    """
    choice = pause_menu(key_reader, console)
    if choice is PauseChoice.SAVE:
        try:
            save_game(game, saves)
            game.message = SAVED
        except MinotaurError as error:
            show_error(str(error), console, key_reader)
    return choice is PauseChoice.MENU


def play(nick: str, seed: int | None,
         key_reader: Callable[[], str] = read_key,
         console: Console | None = None,
         level_path: Path | None = None,
         saves: Path = Path(DEFAULT_SAVES),
         resume: bool = False) -> None:
    """Играет партию с первого уровня до победы, проигрыша или выхода.

    Args:
        nick: Ник игрока.
        seed: Зерно генерации или None для случайного.
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.
        level_path: JSON-файл уровня: сыграть только его.
        saves: Папка сохранений.
        resume: Продолжить сохранённую партию вместо новой.
    """
    console = console or Console()
    rng = random.Random(seed)
    debug = {"god": False, "noclip": False}
    try:
        if resume:
            game = load_game(saves, rng)
            monsters = make_monsters(game)
            player_id = next(iter(game.level.players))
            nick = game.level.players[player_id].nick or nick
            fog(game, player_id)
        else:
            loaded = load_level(level_path) if level_path else None
            game, monsters, player_id = start_level(
                0, rng, nick, level=loaded)
    except MinotaurError as error:
        show_error(BUILD_FAILED.format(error=error), console, key_reader)
        return
    if not resume and has_save(saves):
        try:
            delete_save(saves)
        except MinotaurError as error:
            show_error(str(error), console, key_reader)
            return
    if nick == DEBUG_NICK:
        game.message = DEBUG_HELP
    while True:
        draw(render_screen(game, player_id, jump_marks(monsters),
                           minotaur_warning(monsters)), console)
        pressed = key_reader().lower()
        pressed = KEY_ALIASES.get(pressed, pressed)
        if pressed in PAUSE_KEYS:
            if handle_pause(key_reader, console, game, saves):
                return
            continue
        if pressed == HELP_KEY:
            show_screen(render_help(), key_reader, console)
            continue
        if nick == DEBUG_NICK and pressed == DEBUG_KEY:
            command = ask_text(":", lambda text: None, key_reader, console)
            if command is None:
                continue
            game, monsters, player_id = debug_command(
                command, game, monsters, player_id, rng, nick, debug)
        elif pressed in constants.KEY_BINDINGS:
            game.message = ""
            if debug["noclip"]:
                carve_wall(game, player_id, pressed)
            try:
                step(game, player_id, pressed, monsters)
            except MovementError as error:
                game.message = str(error)
        else:
            continue
        if debug["god"] and game.state == "Lose":
            revive(game)
        if game.state == "Lose":
            result = render_end(game, False)
            if has_save(saves):
                try:
                    delete_save(saves)
                except MinotaurError as error:
                    result.append(f"\n{error}\n",
                                  style=constants.PALETTE["hunter"])
                else:
                    result.append(f"\n{SAVE_DELETED}\n")
            show_screen(result, key_reader, console)
            return
        if game.state != "Win":
            continue
        if level_path is not None:
            show_screen(Text(LEVEL_DONE.format(score=game.score)),
                        key_reader, console)
            return
        if game.level_num == constants.MAX_LEVEL - 1:
            show_animated(lambda n: render_end(game, True, n), key_reader,
                          console)
            show_animated(render_credits, key_reader, console)
            return
        show_screen(Text(LEVEL_DONE.format(score=game.score)),
                    key_reader, console)
        try:
            game, monsters, player_id = start_level(
                game.level_num + 1, rng, nick, game.score)
        except MinotaurError as error:
            show_error(BUILD_FAILED.format(error=error), console,
                       key_reader)
            return


def check_address(text: str) -> str | None:
    """Проверяет адрес сервера; пустая строка значит «по умолчанию».

    Args:
        text: Введённый адрес.

    Returns:
        Текст ошибки или None, если адрес годится.
    """
    return validate_address(text) if text else None


def run_menu_choice(choice: MainChoice, args: argparse.Namespace,
                    key_reader: Callable[[], str], console: Console) -> None:
    """Выполняет выбранный пункт главного меню.

    Args:
        choice: Выбранный пункт (кроме выхода).
        args: Аргументы командной строки.
        key_reader: Функция чтения клавиши.
        console: Консоль rich.
    """
    if choice is MainChoice.HELP:
        show_screen(render_help(), key_reader, console)
        return
    if choice is MainChoice.ONLINE:
        nick = ask_text("Ваш ник: ", validate_nick, key_reader, console)
        if nick is None:
            return
        address = ask_text(f"Сервер ({args.server}): ", check_address,
                           key_reader, console)
        if address is not None:
            online_session(nick, address or args.server, key_reader, console)
        return
    if choice is MainChoice.CONTINUE:
        if has_save(args.saves):
            play("", args.seed, key_reader, console, None, args.saves, True)
        else:
            show_error(NO_SAVE_FOUND, console, key_reader)
        return
    if choice is MainChoice.NEW:
        nick = ask_text("Ваш ник: ", validate_nick, key_reader, console)
        if nick is not None:
            play(nick, args.seed, key_reader, console, args.level,
                 args.saves)


def check_args(args: argparse.Namespace) -> str | None:
    """Проверяет параметры запуска, не требующие сети.

    Args:
        args: Аргументы командной строки.

    Returns:
        Сообщение об ошибке или None, если всё в порядке.
    """
    error = validate_address(args.server)
    if error:
        return BAD_SERVER.format(error=error)
    if args.bot is not None:
        error = validate_nick(args.bot)
        if error:
            return BAD_BOT.format(error=error)
    elif args.headless:
        return "Для --headless укажите --bot НИК."
    elif args.join is not None:
        return "Для --join укажите --bot НИК."
    if args.saves.exists() and not args.saves.is_dir():
        return BAD_SAVES.format(error=f"{args.saves} не папка")
    return None


def main(argv: list[str] | None = None,
         key_reader: Callable[[], str] = read_key,
         console: Console | None = None) -> int:
    """Показывает главное меню и запускает выбранное действие.

    Ошибки не роняют игру: каждая показывается понятным сообщением, и
    игрок возвращается в главное меню.

    Args:
        argv: Аргументы командной строки.
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.

    Returns:
        Код завершения: 0, 1 при ошибке сети у бота, 2 при ошибке параметров.
    """
    args = parse_args(argv)
    console = console or Console()
    problem = check_args(args)
    if problem:
        console.print(problem, markup=False, soft_wrap=True)
        return 2
    if args.bot is not None:
        try:
            bot_session(args.bot, args.server, args.seed, args.headless,
                        args.join)
        except (EOFError, OSError, RuntimeError) as error:
            console.print(str(error) or LOST)
            return 1
        except KeyboardInterrupt:
            pass
        return 0
    try:
        while True:
            choice = main_menu(has_save(args.saves), key_reader, console)
            if choice is MainChoice.EXIT:
                return 0
            try:
                run_menu_choice(choice, args, key_reader, console)
            except (MinotaurError, OSError, ValueError, EOFError) as error:
                show_error(str(error), console, key_reader)
            except Exception as error:  # noqa: BLE001 - последний рубеж
                show_error(UNEXPECTED.format(error=error), console,
                           key_reader)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
