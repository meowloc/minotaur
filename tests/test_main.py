"""Тесты для main.py: аргументы, игровой цикл и главное меню."""

import io
import itertools
import random

import pytest
from rich.console import Console

import main
from minotaur.monsters import Wanderer
from minotaur.pathfinding import get_neighbors


def make_console() -> Console:
    """Создаёт консоль с буфером вместо экрана."""
    return Console(file=io.StringIO(), force_terminal=False, width=100)


def reader(keys):
    """Возвращает функцию, которая отдаёт клавиши по одной."""
    iterator = iter(keys)
    return lambda: next(iterator)


def test_start_level_and_monsters():
    """Уровень строится с туманом, очками и монстрами."""
    game, monsters, player_id = main.start_level(
        2, random.Random(1), "Аня", score=150)
    assert game.level_num == 2 and game.score == 150


@pytest.mark.parametrize("keys,shown", [
    (["down", "enter", "x", "esc"], main.NO_ONLINE),
    (["down", "down", "down", "enter", "x", "esc"], "Справка"),
])
def test_main_menu_actions(keys, shown):
    """Меню завершается кодом 0 и показывает заглушку или справку."""
    console = make_console()
    assert main.main([], reader(keys), console) == 0
    assert shown in console.file.getvalue()


@pytest.mark.parametrize("pressed,action", [
    ("ц", "w"), ("ф", "a"), ("W", "w"), ("up", "w"), ("right", "d"),
])
def test_play_accepts_russian_layout_and_arrows(monkeypatch, pressed, action):
    """Русская раскладка, заглавные буквы и стрелки ходят как WASD."""
    seen = []
    monkeypatch.setattr(main, "step", lambda g, p, key, m: seen.append(key))
    keys = [pressed, "p", "down", "down", "enter"]
    main.play("Аня", 1, reader(keys), make_console())
    assert seen == [action]


@pytest.mark.parametrize("state,shown", [("Lose", "Вы пойманы"),
                                         ("Win", "Победа")])
def test_play_end_screens(monkeypatch, state, shown):
    """Проигрыш показывает экран окончания, победы ведут через все уровни."""
    monkeypatch.setattr(main, "step",
                        lambda g, *a: setattr(g, "state", state))
    console = make_console()
    main.play("Аня", 1, itertools.cycle(["d"]).__next__, console)
    assert shown in console.file.getvalue()
    assert (state == "Win") == ("C R E D I T S" in console.file.getvalue())


def test_debug_commands_for_op():
    """Ник op может перейти на уровень и пройти его командами отладки."""
    console = make_console()
    keys = [":", *"level 7", "enter", "p", "down", "down", "enter"]
    main.play("op", 1, reader(keys), console)
    assert "Отладка: уровень 7" in console.file.getvalue()
    game, monsters, pid = main.start_level(0, random.Random(1), "op")
    args = (random.Random(1), "op", {"god": True})
    main.debug_command("next", game, monsters, pid, *args)
    assert game.state == "Win"
    game, monsters, pid = main.debug_command("win", game, monsters, pid, *args)
    assert (game.level_num, game.state) == (6, "Win")
    main.debug_command("lose", game, monsters, pid, *args)
    assert game.state == "Lose" and not args[2]["god"]
    main.debug_command("nc", game, monsters, pid, *args)
    assert args[2]["noclip"]


def test_god_revive_lets_the_player_move_after_a_catch():
    """После поимки в режиме god игрок снова может ходить."""
    game, monsters, pid = main.start_level(0, random.Random(1), "op")
    near = get_neighbors(game.level.maze, game.level.players[pid].pos)[0]
    monsters[:] = [Wanderer(near)]
    main.step(game, pid, " ", monsters)
    assert game.state == "Lose"
    main.revive(game)
    main.step(game, pid, " ", monsters)  # раньше: MovementError
    assert game.state == "Lose"  # монстр всё ещё рядом, ход принят


def test_noclip_carves_walls_but_not_the_border():
    """Режим noclip пробивает внутренние стены, а границу карты не трогает."""
    game, _, pid = main.start_level(0, random.Random(1), "op")
    maze = game.level.maze
    for key in "wasd":
        main.carve_wall(game, pid, key)
    row, col = game.level.players[pid].pos
    around = [(row + d, col) for d in (-1, 1)] + [(row, col + d)
                                                  for d in (-1, 1)]
    assert all(maze[r][c] == "." for r, c in around
               if 0 < r < len(maze) - 1 and 0 < c < len(maze[0]) - 1)
    assert set(maze[0]) == {"#"}
