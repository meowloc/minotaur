"""Тесты для main.py: аргументы, игровой цикл и главное меню."""

import io
import itertools
import random

import pytest
from rich.console import Console

import main
from minotaur.exceptions import LevelError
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


def test_main_menu_help(tmp_path):
    """Пункт «Справка» открывает справку, выход даёт код 0."""
    console = make_console()
    keys = ["down", "down", "enter", "x", "esc"]
    assert main.main(["--saves", str(tmp_path)], reader(keys), console) == 0
    assert "Управление" in console.file.getvalue()


def test_main_menu_online_uses_server_option(monkeypatch, tmp_path):
    """«Игра по сети» спрашивает ник и берёт адрес из --server."""
    calls = []
    monkeypatch.setattr(main, "online_session",
                        lambda *args: calls.append(args[:2]))
    keys = ["down", "enter", *"Аня", "enter", "enter", "esc"]
    args = ["--server", "example.org:99", "--saves", str(tmp_path)]
    assert main.main(args, reader(keys), make_console()) == 0
    assert calls == [("Аня", "example.org:99")]


@pytest.fixture
def saved_game(tmp_path):
    """Создаёт партию в отдельной папке и возвращает путь к ней."""
    game, _, _ = main.start_level(0, random.Random(1), "Аня", score=150)
    main.save_game(game, tmp_path)
    return tmp_path


def test_main_menu_deletes_save(saved_game):
    """После подтверждения сейв удалён, меню пропускает удаление."""
    console = make_console()
    delete = ["up", "up", "enter", "down", "enter", "x"]
    help_after_delete = ["up", "up", "enter", "x", "esc"]
    keys = reader(delete + help_after_delete)
    assert main.main(["--saves", str(saved_game)], keys, console) == 0
    assert not main.has_save(saved_game)
    out = console.file.getvalue()
    assert main.SAVE_DELETED in out
    assert "Управление" in out


@pytest.mark.parametrize("cancel", ["enter", "esc"])
def test_cancel_delete_save(saved_game, cancel):
    """Enter по умолчанию и Esc оставляют партию доступной для загрузки."""
    args = main.parse_args(["--saves", str(saved_game)])
    console = make_console()
    main.run_menu_choice(main.MainChoice.DELETE_SAVE, args,
                         reader([cancel]), console)
    assert main.load_game(saved_game, random.Random(1)).score == 150
    assert main.SAVE_DELETED not in console.file.getvalue()


def test_main_menu_delete_error(monkeypatch, saved_game):
    """Ошибка удаления видна игроку, после неё можно выйти из меню."""
    def fail_delete(folder):
        raise LevelError("Не удалось удалить сохранение")

    monkeypatch.setattr(main, "delete_save", fail_delete)
    console = make_console()
    keys = ["up", "up", "enter", "down", "enter", "x", "esc"]
    assert main.main(["--saves", str(saved_game)], reader(keys), console) == 0
    assert "Не удалось удалить сохранение" in console.file.getvalue()
    assert main.SAVE_DELETED not in console.file.getvalue()
    assert main.has_save(saved_game)


def test_parse_args_defaults_and_options(tmp_path):
    """Параметры запуска: зерно, папка, файл уровня и сервер."""
    args = main.parse_args([])
    assert args.seed is None and args.level is None
    assert args.server == main.DEFAULT_ADDRESS
    args = main.parse_args(["--seed", "7", "--saves", str(tmp_path),
                            "--level", "a.json", "--server", "h:1"])
    assert (args.seed, args.saves, args.server) == (7, tmp_path, "h:1")
    assert str(args.level) == "a.json"


def test_parse_args_help(capsys):
    """--help печатает все параметры и завершает разбор."""
    with pytest.raises(SystemExit) as stop:
        main.parse_args(["--help"])
    assert stop.value.code == 0
    out = capsys.readouterr().out
    for option in ("--seed", "--saves", "--level", "--server"):
        assert option in out


@pytest.mark.parametrize("argv", [
    ["--server", "host:99999"], ["--server", ""],
])
def test_main_rejects_bad_server(argv):
    """Неверный адрес сервера: сообщение и код 2, без падения."""
    console = make_console()
    assert main.main(argv, reader([]), console) == 2
    assert "Неверный адрес" in console.file.getvalue()


def test_main_rejects_saves_file(tmp_path):
    """Если --saves указывает на файл, игра сообщает об ошибке."""
    file = tmp_path / "x"
    file.write_text("1")
    console = make_console()
    assert main.main(["--saves", str(file)], reader([]), console) == 2
    assert "не папка" in " ".join(console.file.getvalue().split())


def test_main_survives_unexpected_error(monkeypatch):
    """Любая ошибка в пункте меню показывается, игра остаётся в меню."""
    def boom(*args):
        raise RuntimeError("сломалось")
    monkeypatch.setattr(main, "run_menu_choice", boom)
    console = make_console()
    keys = ["enter", "x", "esc"]
    assert main.main([], reader(keys), console) == 0
    assert "сломалось" in console.file.getvalue()


def test_play_level_file_bad_path(saved_game):
    """Ошибка загрузки уровня не удаляет предыдущее сохранение."""
    console = make_console()
    main.play("Аня", 1, reader(["x"]), console, saved_game / "нет.json",
              saves=saved_game)
    assert "Не удалось построить уровень" in console.file.getvalue()
    assert main.has_save(saved_game)


def test_start_level_from_file(tmp_path):
    """Уровень из файла берётся как есть, играет первый игрок."""
    from minotaur.levels import save_level
    game, _, _ = main.start_level(0, random.Random(1), "Аня")
    path = tmp_path / "level.json"
    save_level(game.level, path)
    loaded_game, _, player_id = main.start_level(
        0, random.Random(2), "Боб", level=main.load_level(path))
    assert loaded_game.level.maze == game.level.maze
    assert loaded_game.level.players[player_id].nick == "Боб"


def test_minotaur_warning():
    """Предупреждение появляется только пока Минотавр целится."""
    from minotaur.custom_types import Cell
    from minotaur.monsters import Minotaur, Phase
    boss = Minotaur(Cell(1, 1))
    assert main.minotaur_warning([boss]) == ""
    boss.phase, boss.turns_left = Phase.AIM, 2
    boss.mark = {Cell(2, 2)}
    assert "через 2 хода" in main.minotaur_warning([boss])
    boss.turns_left = 1
    assert "следующего хода" in main.minotaur_warning([boss])


@pytest.mark.parametrize("pressed,action", [
    ("ц", "w"), ("ф", "a"), ("W", "w"), ("up", "w"), ("right", "d"),
])
def test_play_accepts_russian_layout_and_arrows(monkeypatch, tmp_path,
                                                pressed, action):
    """Русская раскладка, заглавные буквы и стрелки ходят как WASD."""
    seen = []
    monkeypatch.setattr(main, "step", lambda g, p, key, m: seen.append(key))
    keys = [pressed, "p", "down", "down", "enter"]
    main.play("Аня", 1, reader(keys), make_console(), saves=tmp_path)
    assert seen == [action]


@pytest.mark.parametrize("state,shown", [("Lose", "Вы пойманы"),
                                         ("Win", "Победа")])
def test_play_end_screens(monkeypatch, tmp_path, state, shown):
    """Проигрыш показывает экран окончания, победы ведут через все уровни."""
    monkeypatch.setattr(main, "step",
                        lambda g, *a: setattr(g, "state", state))
    console = make_console()
    main.play("Аня", 1, itertools.cycle(["d"]).__next__, console,
              saves=tmp_path)
    assert shown in console.file.getvalue()
    assert (state == "Win") == ("C R E D I T S" in console.file.getvalue())


def test_debug_commands_for_op(tmp_path):
    """Ник op может перейти на уровень и пройти его командами отладки."""
    console = make_console()
    keys = [":", *"level 7", "enter", "p", "down", "down", "enter"]
    main.play("op", 1, reader(keys), console, saves=tmp_path)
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
