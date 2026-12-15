"""Экраны и меню для консольной игры «Минотавр»."""

import os
import select
import sys
import time
from collections.abc import Callable, Collection
from contextlib import nullcontext
from enum import Enum, auto

from readchar import key, readkey
from rich.align import Align
from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.text import Text

from minotaur.constants import PALETTE
from minotaur.render import (
    LOGO_FPS, STATIC_FRAME, boxed, cursed_title, draw,
)

HINT = "↑/↓ или w/s, Enter, Esc"
ASK_HINT = "Enter — подтвердить, Esc — отмена"
WAIT = "Нажмите любую клавишу..."
UP_KEYS = ("up", "w", "W", "ц", "Ц")
DOWN_KEYS = ("down", "s", "S", "ы", "Ы")
MAX_NICK_LENGTH = 20
MAX_PORT = 65535


class MainChoice(Enum):
    """Пункты главного меню."""

    NEW = auto()
    CONTINUE = auto()
    ONLINE = auto()
    HELP = auto()
    DELETE_SAVE = auto()
    EXIT = auto()


class PauseChoice(Enum):
    """Пункты меню паузы."""

    RESUME = auto()
    SAVE = auto()
    MENU = auto()


def read_key() -> str:
    """Читает одну клавишу и возвращает её нормализованное имя.

    Одиночные символы возвращаются как есть, с исходным регистром:
    так в поле ввода не теряются заглавные буквы ника.

    Returns:
        «up», «down», «left», «right», «enter», «esc», «backspace»
        или одиночный символ.

    Raises:
        KeyboardInterrupt: При нажатии Ctrl+C.
    """
    pressed = readkey()
    names = {
        key.UP: "up",
        key.DOWN: "down",
        key.LEFT: "left",
        key.RIGHT: "right",
        key.ENTER: "enter",
        "\r": "enter",
        "\n": "enter",
        key.ESC: "esc",
        key.BACKSPACE: "backspace",
        "\x08": "backspace",
    }
    if pressed == key.CTRL_C:
        raise KeyboardInterrupt
    return names.get(pressed, pressed)


def key_ready(timeout: float) -> bool:
    """Ждёт нажатия клавиши не дольше ``timeout`` секунд.

    Args:
        timeout: Сколько секунд ждать.

    Returns:
        True, если клавиша уже нажата и ``readkey`` не заблокируется.
    """
    if os.name == "nt":
        import msvcrt
        deadline = time.monotonic() + timeout
        while not msvcrt.kbhit():
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.02)
        return True
    try:
        return bool(select.select([sys.stdin], [], [], timeout)[0])
    except (OSError, ValueError):
        return True


def poll_key(key_reader: Callable[[], str] = read_key,
             timeout: float = 0.2) -> str | None:
    """Читает клавишу, но не ждёт её дольше ``timeout`` секунд.

    Нужна экранам, которые обновляются сами (лобби, чужой ход): пока игрок
    молчит, они перерисовываются по данным сервера. Подменённый в тестах
    ``key_reader`` вызывается сразу; пустая строка означает «ничего не
    нажато».

    Args:
        key_reader: Функция чтения клавиши.
        timeout: Сколько секунд ждать нажатия.

    Returns:
        Имя клавиши или None, если за это время ничего не нажали.
    """
    if key_reader is read_key and not key_ready(timeout):
        return None
    return key_reader() or None


def render_menu(title: str, items: list[str], selected: int,
                disabled: Collection[int] = ()) -> Text:
    """Формирует текст меню для отрисовки.

    Args:
        title: Заголовок меню.
        items: Пункты меню.
        selected: Индекс выбранного пункта.
        disabled: Индексы недоступных пунктов.

    Returns:
        Готовый к печати текст меню.
    """
    disabled_set = set(disabled)
    text = Text()
    if title:
        text.append(title + "\n\n", style=PALETTE["hunter"])
    for index, item in enumerate(items):
        if index in disabled_set:
            style, marker = PALETTE["muted"], "  "
        elif index == selected:
            style, marker = PALETTE["key"], "> "
        else:
            style, marker = PALETTE["text"], "  "
        text.append(f"{marker}{item}\n", style=style)
    text.append("\n" + HINT, style=PALETTE["muted"])
    return text


def _draw(text: Text, console: Console) -> None:
    """Очищает экран и печатает текст.

    Args:
        text: Что напечатать.
        console: Консоль rich.
    """
    draw(boxed(text), console)


def _step(selected: int, delta: int, count: int,
          disabled: Collection[int]) -> int:
    """Сдвигает выбор по кругу с пропуском недоступных пунктов.

    Args:
        selected: Текущий индекс.
        delta: Направление: -1 или 1.
        count: Количество пунктов.
        disabled: Недоступные индексы.

    Returns:
        Новый выбранный индекс.
    """
    candidate = selected
    for _ in range(count):
        candidate = (candidate + delta) % count
        if candidate not in disabled:
            return candidate
    return selected


def _compose(menu: Text, header: Callable[[], Text] | None) -> RenderableType:
    """Собирает экран меню: необязательная надпись над рамкой меню.

    Args:
        menu: Текст меню.
        header: Функция, возвращающая надпись над меню, или None.

    Returns:
        Объект для печати.
    """
    if header is None:
        return boxed(menu)
    return Group(Align.center(header()), Text(), Align.center(boxed(menu)))


def animated_title() -> Text:
    """Возвращает надпись MINOTAUR для текущего момента времени.

    Returns:
        Кадр анимации по часам.
    """
    return cursed_title(int(time.monotonic() * LOGO_FPS))


def choose(title: str, items: list[str],
           disabled: Collection[int] = (),
           key_reader: Callable[[], str] = read_key,
           console: Console | None = None,
           header: Callable[[], Text] | None = None) -> int | None:
    """Показывает меню и возвращает выбранный индекс.

    В терминале с ``header`` надпись над меню анимируется: экран
    обновляется сам, пока игрок не нажмёт клавишу. Без терминала
    (тесты, вывод в файл) рисуется один неподвижный кадр на нажатие.

    Args:
        title: Заголовок меню.
        items: Пункты меню.
        disabled: Индексы недоступных пунктов.
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.
        header: Функция, возвращающая надпись над рамкой меню.

    Returns:
        Индекс выбранного пункта или None при Esc, Ctrl+C, конце ввода
        и когда выбрать нечего.
    """
    if console is None:
        console = Console()
    disabled_set = set(disabled)
    available = [i for i in range(len(items)) if i not in disabled_set]
    if not available:
        return None
    state = {"selected": available[0]}
    animated = header is not None and console.is_terminal

    def screen() -> RenderableType:
        """Собирает текущий кадр меню по центру окна."""
        menu = render_menu(title, items, state["selected"], disabled_set)
        frame = _compose(menu, header)
        return Align.center(frame, vertical="middle",
                            height=max(console.height - 1, 1))

    live = (Live(get_renderable=screen, console=console, screen=True,
                 refresh_per_second=LOGO_FPS)
            if animated else nullcontext())
    try:
        with live:
            while True:
                if not animated:
                    menu = render_menu(title, items, state["selected"],
                                       disabled_set)
                    draw(_compose(menu, header), console)
                pressed = key_reader()
                if pressed in UP_KEYS:
                    state["selected"] = _step(
                        state["selected"], -1, len(items), disabled_set)
                elif pressed in DOWN_KEYS:
                    state["selected"] = _step(
                        state["selected"], 1, len(items), disabled_set)
                elif pressed == "enter":
                    return state["selected"]
                elif pressed == "esc":
                    return None
    except (KeyboardInterrupt, EOFError):
        return None


def main_menu(has_save: bool,
              key_reader: Callable[[], str] = read_key,
              console: Console | None = None) -> MainChoice:
    """Показывает главное меню.

    Args:
        has_save: Можно ли продолжить или удалить сохранённую партию.
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.

    Returns:
        Выбранный пункт. Esc и Ctrl+C означают выход.
    """
    items = ["Новая игра", "Продолжить", "Игра по сети",
             "Справка", "Удалить сохранение", "Выход"]
    choices = [MainChoice.NEW, MainChoice.CONTINUE, MainChoice.ONLINE,
               MainChoice.HELP, MainChoice.DELETE_SAVE, MainChoice.EXIT]
    disabled = () if has_save else (1, 4)
    index = choose("", items, disabled, key_reader, console,
                   header=animated_title)
    return MainChoice.EXIT if index is None else choices[index]


def confirm_delete_save(key_reader: Callable[[], str] = read_key,
                        console: Console | None = None) -> bool:
    """Запрашивает подтверждение удаления. По умолчанию выбрана отмена."""
    return choose("Удалить сохранение без возможности восстановления?",
                  ["Отмена", "Удалить"], key_reader=key_reader,
                  console=console) == 1


def pause_menu(key_reader: Callable[[], str] = read_key,
               console: Console | None = None) -> PauseChoice:
    """Показывает меню паузы.

    Args:
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.

    Returns:
        Выбранный пункт. Esc и Ctrl+C означают «Продолжить».
    """
    items = ["Продолжить", "Сохранить", "Выйти в меню"]
    choices = [PauseChoice.RESUME, PauseChoice.SAVE, PauseChoice.MENU]
    index = choose("Пауза", items, (), key_reader, console)
    return PauseChoice.RESUME if index is None else choices[index]


def _draw_ask(prompt: str, buffer: str, error: str | None,
              console: Console) -> None:
    """Рисует поле ввода, подсказку и сообщение об ошибке.

    Args:
        prompt: Подпись поля.
        buffer: Уже введённый текст.
        error: Сообщение об ошибке или None.
        console: Консоль rich.
    """
    text = Text()
    text.append(prompt, style=PALETTE["text"])
    text.append(buffer, style=PALETTE["key"])
    text.append("_\n", style=PALETTE["muted"])
    if error:
        text.append(error + "\n", style=PALETTE["hunter"])
    text.append(ASK_HINT, style=PALETTE["muted"])
    _draw(text, console)


def ask_text(prompt: str,
             validator: Callable[[str], str | None],
             key_reader: Callable[[], str] = read_key,
             console: Console | None = None) -> str | None:
    """Вводит строку по символам и проверяет её на Enter.

    Args:
        prompt: Подпись поля.
        validator: Возвращает текст ошибки или None, если строка годится.
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.

    Returns:
        Введённая строка или None при Esc, Ctrl+C и конце ввода.
    """
    if console is None:
        console = Console()
    buffer = ""
    error: str | None = None
    try:
        while True:
            _draw_ask(prompt, buffer, error, console)
            pressed = key_reader()
            if pressed == "enter":
                error = validator(buffer)
                if error is None:
                    return buffer
            elif pressed == "esc":
                return None
            elif pressed == "backspace":
                buffer, error = buffer[:-1], None
            elif len(pressed) == 1 and pressed.isprintable():
                buffer, error = buffer + pressed, None
    except (KeyboardInterrupt, EOFError):
        return None


def validate_nick(text: str) -> str | None:
    """Проверяет ник игрока.

    Args:
        text: Ник.

    Returns:
        Текст ошибки или None, если ник корректен.
    """
    if not text.strip():
        return "Ник не может быть пустым"
    if len(text) > MAX_NICK_LENGTH:
        return f"Ник длиннее {MAX_NICK_LENGTH} символов"
    if text != text.strip():
        return "Ник не должен начинаться или кончаться пробелом"
    if not text.isprintable():
        return "Ник содержит недопустимые символы"
    return None


def validate_address(text: str) -> str | None:
    """Проверяет адрес сервера вида host:port или host.

    Args:
        text: Адрес.

    Returns:
        Текст ошибки или None, если адрес корректен.
    """
    if not text:
        return "Адрес не может быть пустым"
    host, port = text, None
    if ":" in text:
        host, _, port = text.rpartition(":")
    if not host.strip():
        return "Не указан хост"
    if any(char.isspace() for char in host) or not host.isprintable():
        return "В адресе недопустимые символы"
    if port is None:
        return None
    if not port:
        return "Не указан порт"
    if not port.isdecimal():
        return "Порт должен быть числом"
    if not 1 <= int(port) <= MAX_PORT:
        return f"Порт должен быть от 1 до {MAX_PORT}"
    return None


def show_screen(text: Text,
                key_reader: Callable[[], str] = read_key,
                console: Console | None = None) -> None:
    """Показывает экран и ждёт нажатия клавиши.

    Args:
        text: Текст экрана (справка, победа, проигрыш).
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.
    """
    if console is None:
        console = Console()
    screen = text.copy()
    screen.append("\n" + WAIT, style=PALETTE["muted"])
    _draw(screen, console)
    try:
        key_reader()
    except (KeyboardInterrupt, EOFError):
        pass


def show_animated(make_frame: Callable[[int], Text],
                  key_reader: Callable[[], str] = read_key,
                  console: Console | None = None) -> None:
    """Показывает анимированный экран, пока игрок не нажмёт клавишу.

    В терминале кадры сменяются сами ``LOGO_FPS`` раз в секунду. Без
    терминала (тесты, вывод в файл) показывается один готовый кадр.

    Args:
        make_frame: По номеру кадра возвращает текст экрана.
        key_reader: Функция чтения клавиши.
        console: Консоль rich; по умолчанию создаётся новая.
    """
    if console is None:
        console = Console()
    if not console.is_terminal:
        return show_screen(make_frame(STATIC_FRAME), key_reader, console)
    started = time.monotonic()

    def screen() -> RenderableType:
        """Собирает текущий кадр по центру окна."""
        frame = make_frame(int((time.monotonic() - started) * LOGO_FPS))
        frame.append("\n" + WAIT, style=PALETTE["muted"])
        return Align.center(boxed(frame), vertical="middle",
                            height=max(console.height - 1, 1))

    try:
        with Live(get_renderable=screen, console=console, screen=True,
                  refresh_per_second=LOGO_FPS):
            key_reader()
    except (KeyboardInterrupt, EOFError):
        pass


def show_error(message: str,
               console: Console | None = None,
               key_reader: Callable[[], str] = read_key) -> None:
    """Показывает сообщение об ошибке и ждёт нажатия клавиши.

    Args:
        message: Понятный игроку текст ошибки.
        console: Консоль rich; по умолчанию создаётся новая.
        key_reader: Функция чтения клавиши.
    """
    show_screen(Text(message + "\n", style=PALETTE["hunter"]),
                key_reader, console)
