"""Отрисовка игрового кадра: карта с туманом войны, HUD и экраны.

Все функции, кроме ``draw``, чистые: они возвращают ``rich.text.Text``
и ничего не печатают и не меняют в игре.
"""

import random
from collections.abc import Collection

from rich import box
from rich.align import Align
from rich.cells import cell_len
from rich.console import Console, Group, RenderableType
from rich.panel import Panel
from rich.style import Style
from rich.text import Text

from minotaur import constants
from minotaur.custom_types import Cell, Maze
from minotaur.game import GameState

TURN_FORMS = ("ход", "хода", "ходов")
JUMP_WARNING_PLAIN = "Минотавр целится! Уйдите из области «!»"
JUMP_WARNING_NEXT = ("Минотавр прыгнет после следующего хода! "
                     "Уйдите из области «!»")
JUMP_WARNING_LATER = "Минотавр прыгнет через {turns}. Уйдите из области «!»"
SPECTATOR_NOTE = "Вы выбыли и наблюдаете за напарником: {nick}"
MONSTER_COLORS = {
    constants.HUNTER: "hunter",
    constants.WANDERER: "wanderer",
    constants.MINOTAUR: "minotaur",
}
BONUS_COLORS = {
    constants.FREEZE: "freeze",
    constants.TORCH: "torch",
    constants.COMPASS: "compass",
}
# Пол рисуется точкой по центру строки: обычная «.» стоит на нижней линии,
# а стены и буквы по центру, и ряд выглядит неровным. Путь компаса тем же
# символом, только другого цвета, чтобы все точки лежали на одной линии.
FLOOR = "·"
ACTION_NAMES = {
    "up": "шаг вверх",
    "left": "шаг влево",
    "down": "шаг вниз",
    "right": "шаг вправо",
    "wait": "пропустить ход",
    "help": "справка",
    "pause": "пауза",
}
KEY_HINT = "w/a/s/d или стрелки — шаг, пробел — ждать, h — справка, p — пауза"
BOLD_COLORS = ("player", "ally", "key", "hunter", "wanderer", "minotaur",
               "compass",
               "jump")
FRAME_PADDING = (1, 3)
FRAME_MIN_WIDTH = 60
TITLE = "MINOTAUR"
LOGO_FONT = {
    "M": ("█   █", "██ ██", "█ █ █", "█   █", "█   █"),
    "I": ("███", " █ ", " █ ", " █ ", "███"),
    "N": ("█   █", "██  █", "█ █ █", "█  ██", "█   █"),
    "O": (" ███ ", "█   █", "█   █", "█   █", " ███ "),
    "T": ("█████", "  █  ", "  █  ", "  █  ", "  █  "),
    "A": (" ███ ", "█   █", "█████", "█   █", "█   █"),
    "U": ("█   █", "█   █", "█   █", "█   █", " ███ "),
    "R": ("████ ", "█   █", "████ ", "█  █ ", "█   █"),
}
LOGO_ROWS = 5
VICTORY_WORD = "ПОБЕДА"
VICTORY_FONT = {
    "П": ("█████", "█   █", "█   █", "█   █", "█   █"),
    "О": (" ███ ", "█   █", "█   █", "█   █", " ███ "),
    "Б": ("█████", "█    ", "████ ", "█   █", "████ "),
    "Е": ("█████", "█    ", "████ ", "█    ", "█████"),
    "Д": (" ████", " █  █", " █  █", "█████", "█   █"),
    "А": (" ███ ", "█   █", "█████", "█   █", "█   █"),
}
VICTORY_COLORS = ("torch", "key", "key", "wanderer", "wanderer")
SPARKLE_CHARS = "*+·· "
SPARKLE_WIDTH = 31
SHINE_PERIOD = 52
STATIC_FRAME = 10 ** 6
CREDITS_FRAMES_PER_LINE = 2
CREDITS = (
    ("Монстры, уровни, документация", "meowloc", "https://meowloc.com"),
    ("Сетевая игра, генерация", "Kolya080808", "https://infosecfamily.ru"),
    ("Игровая логика", "Bolshai-Shishka",
     "https://github.com/Bolshai-Shishka"),
    ("Интерфейс и графика", "kirills64173-ai",
     "https://github.com/kirills64173-ai"),
)
GLITCH_CHARS = "▓▒░"
NOISE_CHARS = "#%&@"
CURSED_COLORS = ("hunter", "hunter", "hunter", "jump", "minotaur")
LOGO_FPS = 12
BLINK_PERIOD = 36
BLINK_FRAMES = (3, 4, 9, 15, 16, 17, 23, 28, 29, 33)
GLITCH_CHANCE = 0.16
NOISE_CHANCE = 0.035
FLICKER_CHANCE = 0.32
DARK_RED = "#5a1616"


def plural(n: int, forms: tuple[str, str, str]) -> str:
    """Возвращает число с существительным в нужной форме.

    Args:
        n: Количество предметов.
        forms: Формы слова для 1, 2 и 5 предметов.

    Returns:
        Строка вида «1 ход», «3 хода» или «11 ходов».
    """
    if n % 10 == 1 and n % 100 != 11:
        form = forms[0]
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        form = forms[1]
    else:
        form = forms[2]
    return f"{n} {form}"


def _is_wall(maze: Maze, cell: Cell) -> bool:
    """Проверяет, что клетка лежит на карте и это стена.

    Args:
        maze: Карта лабиринта.
        cell: Проверяемая клетка.

    Returns:
        True, если в клетке стена.
    """
    row, col = cell
    return (0 <= row < len(maze) and 0 <= col < len(maze[row])
            and maze[row][col] == constants.FILE_WALL)


def _wall_symbol(maze: Maze, cell: Cell) -> str:
    """Подбирает символ стены по соседним стенам.

    Args:
        maze: Карта лабиринта.
        cell: Клетка со стеной.

    Returns:
        «-», если стены только слева или справа, «|», если только
        сверху или снизу, иначе «+».
    """
    row, col = cell
    horizontal = (_is_wall(maze, Cell(row, col - 1))
                  or _is_wall(maze, Cell(row, col + 1)))
    vertical = (_is_wall(maze, Cell(row - 1, col))
                or _is_wall(maze, Cell(row + 1, col)))
    if horizontal and not vertical:
        return constants.WALL_HORIZONTAL
    if vertical and not horizontal:
        return constants.WALL_VERTICAL
    return constants.WALL_CORNER


def _has_known_neighbor(known: set[Cell], cell: Cell) -> bool:
    """Проверяет, что игрок знает хотя бы одну из соседних клеток.

    Args:
        known: Клетки, которые игрок видел или видит сейчас.
        cell: Проверяемая клетка.

    Returns:
        True, если среди восьми соседей есть известная клетка.
    """
    return any(
        Cell(cell.row + d_row, cell.col + d_col) in known
        for d_row in (-1, 0, 1) for d_col in (-1, 0, 1)
        if d_row or d_col
    )


def _exit_symbol(game: GameState) -> tuple[str, str]:
    """Возвращает символ выхода: серый, пока ключ не подобран.

    Args:
        game: Состояние игры.

    Returns:
        Пара из символа выхода и ключа цвета.
    """
    color = "exit" if game.level.is_key_taken else "exit_locked"
    return constants.EXIT, color


def _lit_symbol(game: GameState, player_id: str, cell: Cell,
                marks: Collection[Cell]) -> tuple[str, str]:
    """Определяет символ и цвет освещённой клетки.

    Приоритет: свой игрок, напарник, монстр, метка прыжка, ключ,
    бонус, выход, путь компаса, проход. На клетке выхода игроки не
    рисуются: там виден только выход.

    Args:
        game: Состояние игры.
        player_id: ID игрока, для которого рисуется карта.
        cell: Освещённая клетка без стены.
        marks: Клетки метки прыжка Минотавра.

    Returns:
        Пара из символа и ключа цвета в ``PALETTE``.
    """
    level = game.level
    me = level.players[player_id]
    if cell != level.exit:
        if me.is_alive and me.pos == cell:
            return constants.PLAYER, "player"
        for other_id, other in level.players.items():
            if (other_id != player_id and other.is_alive
                    and other.pos == cell):
                return constants.ALLY, "ally"
    for symbol, position in level.monsters:
        if position == cell:
            return symbol, MONSTER_COLORS[symbol]
    if cell in marks:
        return constants.MINOTAUR_MARK, "jump"
    if level.key == cell:
        return constants.KEY, "key"
    if cell in level.bonuses:
        symbol = level.bonuses[cell]
        return symbol, BONUS_COLORS[symbol]
    if cell == level.exit:
        return _exit_symbol(game)
    if me.compass_active and cell in me.compass_path:
        return FLOOR, "compass"
    return FLOOR, "muted"


def render_map(game: GameState, player_id: str,
               marks: Collection[Cell] = ()) -> Text:
    """Рисует карту так, как её видит игрок.

    В свете видны карта, монстры и предметы. В полутени видна только
    карта и выход. Увиденное ранее остаётся приглушённым. Стены
    рисуются только рядом с известными клетками. Метка прыжка
    видна в любой клетке, даже в тени.

    Args:
        game: Состояние игры.
        player_id: ID игрока, для которого рисуется карта.
        marks: Клетки метки прыжка Минотавра.

    Returns:
        Карта в виде текста с цветами.
    """
    level = game.level
    status = level.players[player_id].cells_status
    lit = set(status["active"])
    shadow = set(status["discovered"])
    known = lit | shadow | game.explored
    maze = level.maze
    text = Text()
    for row, line in enumerate(maze):
        for col, symbol in enumerate(line):
            cell = Cell(row, col)
            char, color = " ", "text"
            if symbol == constants.FILE_WALL:
                if _has_known_neighbor(known, cell):
                    char, color = _wall_symbol(maze, cell), "wall"
            elif cell in lit:
                char, color = _lit_symbol(game, player_id, cell, marks)
            elif cell in marks:
                char, color = constants.MINOTAUR_MARK, "jump"
            elif cell in shadow:
                char, color = (_exit_symbol(game) if cell == level.exit
                               else (FLOOR, "floor"))
            elif cell in game.explored:
                char, color = (_exit_symbol(game) if cell == level.exit
                               else (FLOOR, "seen"))
            style = constants.PALETTE[color]
            if color in BOLD_COLORS:
                style = f"bold {style}"
            text.append(char, style=style)
        text.append("\n")
    return text


def jump_warning(marks: Collection[Cell],
                 turns_left: int | None = None) -> str:
    """Составляет предупреждение о прыжке Минотавра.

    Args:
        marks: Клетки метки прыжка; пусто, если Минотавр не целится.
        turns_left: Сколько ходов монстров осталось до прыжка или None,
            если число неизвестно (например, в сетевой игре).

    Returns:
        Текст предупреждения или пустая строка, если метки нет.
    """
    if not marks:
        return ""
    if turns_left is None:
        return JUMP_WARNING_PLAIN
    if turns_left <= 1:
        return JUMP_WARNING_NEXT
    return JUMP_WARNING_LATER.format(turns=plural(turns_left, TURN_FORMS))


def render_hud(game: GameState, player_id: str,
               warning: str = "") -> Text:
    """Собирает строки состояния: уровень, очки, ключ и бонусы.

    Args:
        game: Состояние игры.
        player_id: ID игрока, для которого рисуется HUD.
        warning: Предупреждение под сообщением (прыжок Минотавра).

    Returns:
        Многострочный текст HUD.
    """
    level = game.level
    me = level.players[player_id]
    freeze = (plural(level.freeze_turns, TURN_FORMS)
              if level.freeze_turns > 0 else "нет")
    lines = [
        f"Уровень {game.level_num + 1} из {constants.MAX_LEVEL} | "
        f"Очки: {game.score} | {plural(game.turn, TURN_FORMS)}",
        f"Ключ: {'есть' if level.is_key_taken else 'нет'} | "
        f"Заморозка: {freeze} | "
        f"Факел: {'да' if me.torch_active else 'нет'} | "
        f"Компас: {'да' if me.compass_active else 'нет'}",
    ]
    if len(level.players) > 1:
        lines.append(" | ".join(
            f"{player.nick}: {player.score}"
            + ("" if player.is_alive else " (пойман)")
            for player in level.players.values()))
    text = Text("\n".join(lines), style=constants.PALETTE["text"])
    # Строка сообщения есть всегда, пусть и пустая: высота кадра постоянна,
    # и карта не прыгает по вертикали, когда сообщение появляется.
    text.append(f"\n{game.message}", style=constants.PALETTE["key"])
    text.append(f"\n{warning}", style=f"bold {constants.PALETTE['jump']}")
    return text


def render_frame(game: GameState, player_id: str,
                 marks: Collection[Cell] = (), warning: str = "") -> Text:
    """Собирает кадр: карта, HUD и подсказка по клавишам.

    Args:
        game: Состояние игры.
        player_id: ID игрока, для которого рисуется кадр.
        marks: Клетки метки прыжка Минотавра.
        warning: Предупреждение о прыжке Минотавра.

    Returns:
        Готовый кадр.
    """
    frame = render_map(game, player_id, marks)
    frame.append("\n")
    frame.append_text(render_hud(game, player_id, warning))
    frame.append("\n\n")
    frame.append(KEY_HINT, style=constants.PALETTE["muted"])
    return frame


def boxed(content: RenderableType, title: str | None = None,
          subtitle: str | None = None) -> Panel:
    """Оборачивает содержимое в рамку с закруглёнными углами.

    Args:
        content: Что показать внутри рамки.
        title: Заголовок на верхней границе.
        subtitle: Подпись на нижней границе.

    Returns:
        Рамка по размеру содержимого.
    """
    return Panel.fit(
        content, box=box.ROUNDED, padding=FRAME_PADDING,
        border_style=constants.PALETTE["muted"],
        title=title and Text(title, style=constants.PALETTE["key"]),
        subtitle=subtitle and Text(subtitle,
                                   style=constants.PALETTE["muted"]),
    )


def render_screen(game: GameState, player_id: str,
                  marks: Collection[Cell] = (), warning: str = "",
                  title: str = TITLE) -> Group:
    """Собирает красивый кадр: карта и HUD в рамке, подсказка под ней.

    Args:
        game: Состояние игры.
        player_id: ID игрока, для которого рисуется кадр.
        marks: Клетки метки прыжка Минотавра.
        warning: Предупреждение о прыжке Минотавра.
        title: Заголовок на верхней границе рамки.

    Returns:
        Рамка с картой и строками состояния, под ней предупреждение о
        прыжке Минотавра (строка есть всегда) и подсказка клавиш.
    """
    map_text = render_map(game, player_id, marks)
    map_text.rstrip()
    # Предупреждение о прыжке рисуется под рамкой, а не в HUD: так длинный
    # текст не раздвигает рамку. Пустую строку предупреждения в HUD убираем.
    hud = Text("\n").join(
        render_hud(game, player_id).split("\n", allow_blank=True)[:-1])
    hud.justify = "center"
    rows = map_text.split("\n")
    width = max(FRAME_MIN_WIDTH,
                *(cell_len(line) for line in hud.plain.split("\n")),
                *(row.cell_len for row in rows))
    # Карту центрируем сами: rich обрезает пробелы в конце строк с туманом.
    pad = " " * ((width - max(row.cell_len for row in rows)) // 2)
    centered = Text("\n").join(Text(pad) + row for row in rows)
    panel = boxed(Group(centered, Text(), hud), title)
    panel.width = width + 2 * FRAME_PADDING[1] + 2
    panel.expand = True
    indent = " " * ((panel.width - cell_len(KEY_HINT)) // 2)
    hint = Text(indent + KEY_HINT, style=constants.PALETTE["muted"])
    indent = " " * max(0, (panel.width - cell_len(warning)) // 2)
    alert = Text(indent + warning, style=f"bold {constants.PALETTE['jump']}",
                 no_wrap=True, overflow="ellipsis")
    return Group(panel, alert, hint)


def find_ally(game: GameState, player_id: str) -> str | None:
    """Ищет напарника, за которым можно наблюдать.

    Args:
        game: Состояние игры.
        player_id: ID игрока, который выбыл.

    Returns:
        ID живого напарника, который ещё на карте, или None.
    """
    escaped = getattr(game, "escaped", [])
    for other_id, other in game.level.players.items():
        if other_id != player_id and other.is_alive and (
                other_id not in escaped):
            return other_id
    return None


def render_spectator(game: GameState, player_id: str,
                     marks: Collection[Cell] = (),
                     warning: str = "") -> Group:
    """Собирает экран наблюдения для выбывшего игрока.

    Игрок видит карту глазами напарника: ту же область света и тени.
    Если смотреть не на кого, рисуется обычный кадр самого игрока.

    Args:
        game: Состояние игры.
        player_id: ID выбывшего игрока.
        marks: Клетки метки прыжка Минотавра.
        warning: Предупреждение о прыжке Минотавра.

    Returns:
        Рамка с картой напарника и пометкой «наблюдение».
    """
    ally_id = find_ally(game, player_id)
    if ally_id is None:
        return render_screen(game, player_id, marks, warning)
    nick = game.level.players[ally_id].nick or "напарник"
    saved = game.message
    game.message = SPECTATOR_NOTE.format(nick=nick)
    try:
        return render_screen(game, ally_id, marks, warning,
                             title=f"{TITLE} · наблюдение")
    finally:
        game.message = saved


def cursed_title(frame: int) -> Text:
    """Рисует большую надпись MINOTAUR с эффектом «проклятия».

    Буквы мерцают красными оттенками, часть блоков заменяется на
    «битые», рядом вспыхивает шум. В цикле из ``BLINK_PERIOD`` кадров
    надпись много раз гаснет до тёмно-красного, но не пропадает.
    Символы стоят на своих местах: ширина и положение букв не
    меняются, поэтому надпись не «съезжает». Результат зависит
    только от номера кадра.

    Args:
        frame: Номер кадра анимации.

    Returns:
        Многострочный текст надписи.
    """
    rng = random.Random(frame)
    dark = frame % BLINK_PERIOD in BLINK_FRAMES
    letters = [LOGO_FONT[char] for char in TITLE]
    text = Text()
    for row in range(LOGO_ROWS):
        for index, letter in enumerate(letters):
            color = ("jump" if rng.random() < FLICKER_CHANCE
                     else rng.choice(CURSED_COLORS))
            line = "".join(
                rng.choice(GLITCH_CHARS)
                if char == "█" and rng.random() < GLITCH_CHANCE
                else (rng.choice(NOISE_CHARS)
                      if char == " " and rng.random() < NOISE_CHANCE
                      else char)
                for char in letter[row])
            style = DARK_RED if dark else constants.PALETTE[color]
            text.append(line, style=f"bold {style}")
            if index < len(letters) - 1:
                text.append(" ")
        text.append("\n" if row < LOGO_ROWS - 1 else "")
    return text


def render_help() -> Text:
    """Собирает экран справки: легенда символов и управление.

    Returns:
        Текст справки.
    """
    text = Text("Справка\n\n", style=constants.PALETTE["key"])
    for symbols, name, description in constants.LEGEND:
        symbols = symbols.replace(constants.FILE_AIR, FLOOR)
        text.append(f"{symbols:<4}", style=constants.PALETTE["key"])
        text.append(f"{name}: ", style=constants.PALETTE["text"])
        text.append(f"{description}\n", style=constants.PALETTE["muted"])
    text.append("\nУправление\n", style=constants.PALETTE["key"])
    for key, action in constants.KEY_BINDINGS.items():
        label = "пробел" if key == " " else key
        text.append(f"{label:<8}", style=constants.PALETTE["key"])
        text.append(f"{ACTION_NAMES[action]}\n",
                    style=constants.PALETTE["text"])
    return text


def sparkle_line(frame: int, seed: int) -> str:
    """Собирает строку искр: набор меняется каждые два кадра.

    Args:
        frame: Номер кадра анимации.
        seed: Различает верхнюю и нижнюю строки искр.

    Returns:
        Строка из искр постоянной ширины.
    """
    rng = random.Random(f"{seed}-{frame // 2}")
    return "".join(rng.choice(SPARKLE_CHARS) for _ in range(SPARKLE_WIDTH))


def victory_banner(frame: int = STATIC_FRAME) -> Text:
    """Рисует золотую надпись «ПОБЕДА»: по буквам бежит блик, мерцают искры.

    Args:
        frame: Номер кадра анимации.

    Returns:
        Многострочный текст: искры, буквы с золотым градиентом, искры.
    """
    text = Text(justify="center")
    shine = frame * 2 % SHINE_PERIOD - 8
    text.append(sparkle_line(frame, 0) + "\n\n",
                style=constants.PALETTE["torch"])
    for row, color in enumerate(VICTORY_COLORS):
        line = " ".join(VICTORY_FONT[char][row] for char in VICTORY_WORD)
        for column, char in enumerate(line):
            lit = char != " " and abs(column - shine - row) <= 1
            style = constants.PALETTE["torch" if lit else color]
            text.append(char, style=f"bold {style}")
        text.append("\n")
    text.append("\n" + sparkle_line(frame, 1),
                style=constants.PALETTE["torch"])
    return text


def render_end(game: GameState, won: bool,
               frame: int = STATIC_FRAME) -> Text:
    """Собирает экран победы или проигрыша с итоговыми очками.

    Args:
        game: Состояние игры на момент окончания.
        won: Выиграна ли игра.
        frame: Номер кадра анимации надписи «ПОБЕДА».

    Returns:
        Текст экрана.
    """
    text = Text(justify="center")
    if won:
        text.append_text(victory_banner(frame))
        text.append("\n\nПобеда! Все семь уровней пройдены.\n\n",
                    style=f"bold {constants.PALETTE['key']}")
    else:
        text.append("Вы пойманы.\n\n", style=constants.PALETTE["hunter"])
    text.append(f"Очки: {game.score}\n", style=constants.PALETTE["text"])
    text.append(
        f"Уровень: {game.level_num + 1} из {constants.MAX_LEVEL}\n",
        style=constants.PALETTE["text"])
    text.append(f"На уровне: {plural(game.turn, TURN_FORMS)}\n",
                style=constants.PALETTE["text"])
    return text


def render_credits(frame: int = STATIC_FRAME) -> Text:
    """Собирает экран с титрами: строки появляются одна за другой.

    Не показанные пока строки заменены пробелами, поэтому размер
    экрана не меняется.

    Args:
        frame: Номер кадра анимации.

    Returns:
        Текст экрана по центру рамки.
    """
    key, muted, bright = (constants.PALETTE[name]
                          for name in ("key", "muted", "text"))
    lines = [("C R E D I T S", Style.parse(f"bold {key}")), ("", None)]
    for role, name, url in CREDITS:
        link = Style(link=url)
        lines += [(role, Style.parse(muted)),
                  (name, Style.parse(f"bold {bright}") + link),
                  (url.split("://")[1], Style.parse(muted) + link),
                  ("", None)]
    lines += [("Спасибо, что играли!",
               Style.parse(constants.PALETTE["torch"])), ("", None)]
    shown = frame // CREDITS_FRAMES_PER_LINE + 1
    text = Text(justify="center")
    for index, (line, style) in enumerate(lines):
        if index >= shown:
            line, style = " " * len(line), None
        text.append(line + ("\n" if index < len(lines) - 1 else ""),
                    style=style)
    return text


def draw(frame: RenderableType, console: Console | None = None) -> None:
    """Очищает экран и печатает кадр по центру окна.

    Args:
        frame: Готовый кадр.
        console: Консоль rich; по умолчанию создаётся новая.
    """
    if console is None:
        console = Console()
    if console.is_terminal:
        console.clear()
        frame = Align.center(frame, vertical="middle",
                             height=max(console.height - 1, 1))
    else:
        frame = Align.center(frame)
    console.print(frame)
