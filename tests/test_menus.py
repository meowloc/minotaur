"""Тесты для модуля minotaur.menus."""

import io

import pytest
from rich.console import Console
from rich.text import Text

from minotaur.menus import (
    MainChoice, ask_text, choose, main_menu, show_error, show_screen,
    validate_address, validate_nick,
)


def make_console() -> Console:
    """Создаёт консоль с буфером вместо экрана."""
    return Console(file=io.StringIO(), force_terminal=False, width=80)


def reader(keys):
    """Возвращает функцию, которая отдаёт клавиши по одной."""
    iterator = iter(keys)
    return lambda: next(iterator)


@pytest.mark.parametrize("keys,disabled,expected", [
    (["enter"], (0,), 1),
    (["down", "enter"], (1,), 2),
    (["up", "enter"], (), 2),
    (["s", "ы", "w", "ц", "ц", "enter"], (), 2),
    (["esc"], (), None),
])
def test_choose_navigation(keys, disabled, expected):
    """Выбор идёт по кругу, пропускает недоступное, понимает ru и Esc."""
    assert choose("T", ["A", "B", "C"], disabled, reader(keys),
                  make_console()) == expected


@pytest.mark.parametrize("error", [KeyboardInterrupt, EOFError])
def test_prompts_survive_interrupts(error):
    """Ctrl+C и конец ввода не роняют меню, ввод и экраны."""
    def read():
        raise error

    console = make_console()
    assert choose("T", ["A"], key_reader=read, console=console) is None
    assert ask_text("X", lambda text: None, read, console) is None
    show_screen(Text("x"), read, console)


def test_main_and_pause_menus():
    """«Продолжить» доступно только с сохранением; пауза; Esc."""
    down = ["down", "enter"]
    assert main_menu(False, reader(down), make_console()) is (
        MainChoice.ONLINE)
    assert main_menu(True, reader(down), make_console()) is (
        MainChoice.CONTINUE)
    assert main_menu(True, reader(["esc"]), make_console()) is (
        MainChoice.EXIT)


@pytest.mark.parametrize("has_save", [False, True])
def test_main_menu_has_no_delete_option(has_save):
    """В главном меню нет пункта ручного удаления партии."""
    console = make_console()
    main_menu(has_save, reader(["esc"]), console)
    assert "Удалить сохранение" not in console.file.getvalue()


@pytest.mark.parametrize("keys,expected", [
    (["А", "н", "я", "enter"], "Аня"),
    (["a", "b", "backspace", "up", "enter"], "a"),
    (["enter", "b", "enter"], "b"),
    (["a", "esc"], None),
])
def test_ask_text(keys, expected):
    """Регистр сохраняется, Backspace стирает, ошибка валидации не выходит."""
    result = ask_text("X: ", lambda t: None if t else "Пусто", reader(keys),
                      make_console())
    assert result == expected


@pytest.mark.parametrize("check,text,ok", [
    (validate_nick, "Аня", True), (validate_nick, "a" * 21, False),
    (validate_nick, " a", False), (validate_address, "host:5000", True),
    (validate_address, "host:65536", False), (validate_address, ":80", False),
])
def test_validators(check, text, ok):
    """Ник и адрес сервера проверяются на длину, пробелы и порт."""
    assert (check(text) is None) is ok


def test_show_screen_and_error_print_and_wait_for_key():
    """Экраны печатают текст и забирают ровно одну клавишу."""
    console, keys = make_console(), reader(["x", "y"])
    show_screen(Text("привет"), keys, console)
    assert keys() == "y"
    show_error("Нет связи", console, reader(["x"]))
    assert "Нет связи" in console.file.getvalue()
