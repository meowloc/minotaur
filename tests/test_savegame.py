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
    assert has_save(saves)


@pytest.mark.parametrize("resume", [True, False])
def test_loss_deletes_current_save(tmp_path, monkeypatch, resume):
    """Поражение удаляет загруженную или сохранённую в паузе партию."""
    def losing_step(game, *args):
        assert has_save(tmp_path)
        main.lose(game)

    monkeypatch.setattr(main, "step", losing_step)
    if resume:
        save_game(started_game(), tmp_path)
    keys = [] if resume else ["p", "down", "enter"]
    console = make_console()
    main.play("Аня", 1, reader(keys + ["d", "x"]), console,
              saves=tmp_path, resume=resume)
    assert "Вы пойманы" in console.file.getvalue()
    assert main.SAVE_DELETED in console.file.getvalue()
    assert not (tmp_path / LEVEL_FILE).exists()
    assert not (tmp_path / GAME_FILE).exists()


def test_loss_shows_delete_error(tmp_path, monkeypatch):
    """Если удаление не удалось, игрок видит и результат, и ошибку."""
    def fail_delete(folder):
        raise LevelError("Не удалось удалить сохранение")

    save_game(started_game(), tmp_path)
    monkeypatch.setattr(main, "delete_save", fail_delete)
    monkeypatch.setattr(main, "step", lambda game, *args: main.lose(game))
    console = make_console()
    main.play("", 1, reader(["d", "x"]), console, saves=tmp_path,
              resume=True)
    out = console.file.getvalue()
    assert "Вы пойманы" in out
    assert "Не удалось удалить сохранение" in out
    assert main.SAVE_DELETED not in out


def test_new_game_deletes_previous_save_before_first_turn(tmp_path):
    """К первому ходу новой партии оба файла старой уже удалены."""
    save_game(started_game(), tmp_path)
    keys = reader(["p", "down", "down", "enter"])

    def read_key():
        assert not (tmp_path / LEVEL_FILE).exists()
        assert not (tmp_path / GAME_FILE).exists()
        return keys()

    console = make_console()
    main.play("Аня", 1, read_key, console, saves=tmp_path)
    assert "Уровень 1 из 7" in console.file.getvalue()
    assert not has_save(tmp_path)


def test_cancel_new_game_keeps_previous_save(tmp_path):
    """Отмена ввода ника оставляет прошлую партию доступной."""
    save_game(started_game(), tmp_path)
    args = main.parse_args(["--saves", str(tmp_path)])
    console = make_console()
    main.run_menu_choice(main.MainChoice.NEW, args, reader(["esc"]), console)
    assert "Ваш ник" in console.file.getvalue()
    assert "удалит" not in console.file.getvalue()
    assert load_game(tmp_path, random.Random(1)).score == 150


def test_new_game_delete_error_returns_to_menu(tmp_path, monkeypatch):
    """Если удалить сейв нельзя, видна ошибка и новая партия не начата."""
    def fail_delete(folder):
        raise LevelError("Не удалось удалить сохранение")

    save_game(started_game(), tmp_path)
    monkeypatch.setattr(main, "delete_save", fail_delete)
    console = make_console()
    keys = ["enter", *"Аня", "enter", "x", "esc"]
    assert main.main(["--saves", str(tmp_path)], reader(keys), console) == 0
    out = console.file.getvalue()
    assert "Не удалось удалить сохранение" in out
    assert "Уровень 1 из 7" not in out
    assert has_save(tmp_path)


def test_pause_save_error_is_shown(tmp_path):
    """Ошибка записи показывается сообщением, игра не падает."""
    file = tmp_path / "x"
    file.write_text("1")
    console = make_console()
    assert not main.handle_pause(reader(["down", "enter", "x"]), console,
                                 started_game(), file)
    assert "Не удалось сохранить" in console.file.getvalue()


@pytest.mark.parametrize("choice", [main.MainChoice.CONTINUE,
                                    main.MainChoice.DELETE_SAVE])
def test_missing_save_shows_message(tmp_path, choice):
    """Попытка продолжить или удалить отсутствующую партию даёт сообщение."""
    console = make_console()
    args = main.parse_args(["--saves", str(tmp_path)])
    main.run_menu_choice(choice, args, reader(["x"]), console)
    assert main.NO_SAVE_FOUND in console.file.getvalue()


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


def test_delete_missing_save(tmp_path):
    """Удаление отсутствующей партии не создаёт папку сохранений."""
    folder = tmp_path / "saves"
    delete_save(folder)
    assert not folder.exists()


@pytest.mark.parametrize("filename", [LEVEL_FILE, GAME_FILE])
def test_delete_incomplete_save(tmp_path, filename):
    """Можно удалить остаток партии и повторить удаление без ошибки."""
    path = tmp_path / filename
    path.write_text("{", encoding="utf-8")

    delete_save(tmp_path)
    delete_save(tmp_path)

    assert not path.exists()


def test_delete_save_error(tmp_path):
    """Папка вместо game.json вызывает ошибку до удаления level.json."""
    (tmp_path / LEVEL_FILE).touch()
    (tmp_path / GAME_FILE).mkdir()

    with pytest.raises(LevelError, match="Не удалось удалить сохранение"):
        delete_save(tmp_path)

    assert (tmp_path / LEVEL_FILE).is_file()
    assert (tmp_path / GAME_FILE).is_dir()


def test_delete_save_permission_error(tmp_path, monkeypatch):
    """Ошибка доступа при удалении передаётся игре как LevelError."""
    def deny_delete(self, missing_ok=False):
        raise PermissionError

    save_game(started_game(), tmp_path)
    monkeypatch.setattr(Path, "unlink", deny_delete)
    with pytest.raises(LevelError, match="Не удалось удалить сохранение"):
        delete_save(tmp_path)
    assert has_save(tmp_path)
