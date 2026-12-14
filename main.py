"""Запуск игры «Минотавр» в консоли: меню и игровой цикл."""

import argparse
import random
from collections.abc import Callable

from rich.console import Console
from rich.text import Text

from minotaur import constants
from minotaur.custom_types import Cell, Player
from minotaur.exceptions import MinotaurError, MovementError
from minotaur.game import GameState, fog, lose, step
from minotaur.levels import generate_level
from minotaur.menus import (
    MainChoice, PauseChoice, ask_text, main_menu, pause_menu, read_key,
    show_animated, show_error, show_screen, validate_nick,
)
from minotaur.monsters import Hunter, Minotaur, Monster, Wanderer
from minotaur.render import (
    draw, render_credits, render_end, render_help, render_screen,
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
NO_ONLINE = "Игра по сети в этой версии пока недоступна."
NO_SAVE = "Сохранение партии в этой версии пока недоступно."
LEVEL_DONE = "Уровень пройден! Очки: {score}.\n"
BUILD_FAILED = "Не удалось построить уровень: {error}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Разбирает аргументы командной строки.

    Args:
        argv: Аргументы без имени программы; по умолчанию из ``sys.argv``.

    Returns:
        Разобранные аргументы: ``seed`` — зерно генерации или None.
    """
    parser = argparse.ArgumentParser(description="Минотавр")
    parser.add_argument("--seed", type=int, default=None,
                        help="зерно генерации: те же лабиринты")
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
                score: int = 0) -> tuple[GameState, list[Monster], str]:
    """Генерирует уровень и готовит его к игре.

    Args:
        level_num: Индекс уровня с нуля.
        rng: Общий генератор случайных чисел.
        nick: Ник игрока.
        score: Очки, набранные на прошлых уровнях.

    Returns:
        Состояние игры, монстры и ID игрока.

    Raises:
        MinotaurError: Не удалось построить уровень.
    """
    player = Player(nick=nick, pos=Cell(0, 0), score=score)
    level = generate_level(level_num, rng, player)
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


def handle_pause(key_reader: Callable[[], str], console: Console) -> bool:
    """Показывает меню паузы и выполняет выбранное действие.

    Args:
        key_reader: Функция чтения клавиши.
        console: Консоль rich.

    Returns:
        True, если нужно выйти из партии в главное меню.
    """
    choice = pause_menu(key_reader, console)
    if choice is PauseChoice.SAVE:
        show_error(NO_SAVE, console, key_reader)
    return choice is PauseChoice.MENU


def play(nick: str, seed: int | None,
         key_reader: Callable[[], str] = read_key,
         console: Console | None = None) -> None:
    """Играет партию с первого уровня до победы, проигрыша или выхода.

    Args:
        nick: Ник игрока.
        seed: Зерно генерации или None для случайного.
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.
    """
    console = console or Console()
    rng = random.Random(seed)
    debug = {"god": False, "noclip": False}
    try:
        game, monsters, player_id = start_level(0, rng, nick)
    except MinotaurError as error:
        show_error(BUILD_FAILED.format(error=error), console, key_reader)
        return
    if nick == DEBUG_NICK:
        game.message = DEBUG_HELP
    while True:
        draw(render_screen(game, player_id, jump_marks(monsters)), console)
        pressed = key_reader().lower()
        pressed = KEY_ALIASES.get(pressed, pressed)
        if pressed in PAUSE_KEYS:
            if handle_pause(key_reader, console):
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
            show_screen(render_end(game, False), key_reader, console)
            return
        if game.state != "Win":
            continue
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


def main(argv: list[str] | None = None,
         key_reader: Callable[[], str] = read_key,
         console: Console | None = None) -> int:
    """Показывает главное меню и запускает выбранное действие.

    Args:
        argv: Аргументы командной строки.
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.

    Returns:
        Код завершения программы.
    """
    args = parse_args(argv)
    console = console or Console()
    try:
        while True:
            choice = main_menu(False, key_reader, console)
            if choice is MainChoice.EXIT:
                return 0
            if choice is MainChoice.NEW:
                nick = ask_text("Ваш ник: ", validate_nick, key_reader,
                                console)
                if nick is not None:
                    play(nick, args.seed, key_reader, console)
            elif choice is MainChoice.HELP:
                show_screen(render_help(), key_reader, console)
            elif choice is MainChoice.ONLINE:
                show_error(NO_ONLINE, console, key_reader)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
