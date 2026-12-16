"""Тесты сохранения, загрузки и удаления партии."""

import io
import json
import random
from pathlib import Path

import pytest
from rich.console import Console

import main
from minotaur.custom_types import Cell
from minotaur.exceptions import LevelError
from minotaur.savegame import (
    GAME_FILE, LEVEL_FILE, delete_save, has_save, load_game, save_game,
)


def make_console() -> Console:
    """Создаёт консоль с буфером вместо экрана."""
    return Console(file=io.StringIO(), force_terminal=False, width=100)


def reader(keys):
    """Возвращает функцию, которая отдаёт клавиши по одной."""
    iterator = iter(keys)
    return lambda: next(iterator)


def started_game():
    """Строит игру на уровне 3 с очками, ходом и исследованными клетками."""
    game, _, _ = main.start_level(2, random.Random(5), "Аня", score=150)
    game.turn = 12
    game.explored = {Cell(1, 1), Cell(1, 2)}
    return game


def test_save_and_load_roundtrip(tmp_path):
    """Номер уровня, очки, ход, клетки и объекты уровня сохраняются."""
    game = started_game()
    assert not has_save(tmp_path / "s")
    save_game(game, tmp_path / "s")
    assert has_save(tmp_path / "s")
    loaded = load_game(tmp_path / "s", random.Random(1))
    assert (loaded.level_num, loaded.score, loaded.turn) == (2, 150, 12)
    assert loaded.explored == game.explored
    assert loaded.level.maze == game.level.maze
    assert loaded.level.monsters == game.level.monsters
    assert loaded.level.exit == game.level.exit


def test_load_missing_or_broken(tmp_path):
    """Нет файлов или сломан game.json: LevelError, а не падение."""
    with pytest.raises(LevelError):
        load_game(tmp_path, random.Random(1))
    save_game(started_game(), tmp_path)
    (tmp_path / GAME_FILE).write_text("{", encoding="utf-8")
    with pytest.raises(LevelError):
        load_game(tmp_path, random.Random(1))
    data = {"level_num": -1, "score": 0, "turn": 0, "explored": []}
    (tmp_path / GAME_FILE).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(LevelError):
        load_game(tmp_path, random.Random(1))


def test_save_to_file_path_fails_cleanly(tmp_path):
    """Если вместо папки лежит файл, сохранение даёт LevelError."""
    file = tmp_path / "x"
    file.write_text("1")
    with pytest.raises(LevelError):
        save_game(started_game(), file)


def test_pause_saves_and_play_resumes(tmp_path):
    """«Сохранить» в паузе пишет файлы, а play(resume) продолжает партию."""
    game = started_game()
    saves = tmp_path / "saves"
    assert not main.handle_pause(
        reader(["down", "enter"]), make_console(), game, saves)
    assert has_save(saves) and game.message == main.SAVED
    console = make_console()
    keys = ["p", "down", "down", "enter"]
    main.play("", None, reader(keys), console, None, saves, True)
    out = console.file.getvalue()
    assert "Уровень 3 из 7" in out and "Очки: 150" in out


def test_pause_save_error_is_shown(tmp_path):
    """Ошибка записи показывается сообщением, игра не падает."""
    file = tmp_path / "x"
    file.write_text("1")
    console = make_console()
    assert not main.handle_pause(reader(["down", "enter", "x"]), console,
                                 started_game(), file)
    assert "Не удалось сохранить" in console.file.getvalue()


def test_delete_save(tmp_path):
    """Удаляются оба файла партии, а соседние файлы остаются на месте."""
    other = tmp_path / "settings.json"
    other.write_text("{}", encoding="utf-8")
    save_game(started_game(), tmp_path)
    assert has_save(tmp_path)

    delete_save(tmp_path)

    assert not has_save(tmp_path)
    assert not (tmp_path / LEVEL_FILE).exists()
    assert not (tmp_path / GAME_FILE).exists()
    assert other.read_text(encoding="utf-8") == "{}"


def test_delete_save_error(tmp_path):
    """Папка вместо game.json вызывает ошибку до удаления level.json."""
    (tmp_path / LEVEL_FILE).touch()
    (tmp_path / GAME_FILE).mkdir()

    with pytest.raises(LevelError, match="Не удалось удалить сохранение"):
        delete_save(tmp_path)

    assert (tmp_path / LEVEL_FILE).is_file()
    assert (tmp_path / GAME_FILE).is_dir()