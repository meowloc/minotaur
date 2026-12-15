"""Сохранение, загрузка и удаление партии.

Уровень пишут и читают готовые ``levels.save_level`` и ``levels.load_level``
(файл ``level.json``). Остальное, чего в уровне нет, лежит рядом в
``game.json``. Фазы монстров (например, прицел Минотавра) не сохраняются:
после загрузки они начинают с чистого состояния.
"""

import json
import random
from pathlib import Path

from minotaur.custom_types import Cell
from minotaur.exceptions import LevelError
from minotaur.game import GameState
from minotaur.levels import load_level, save_level

LEVEL_FILE = "level.json"
GAME_FILE = "game.json"
SAVE_FIELDS = ("level_num", "score", "turn")


def has_save(folder: Path) -> bool:
    """Проверяет, есть ли в папке сохранение.

    Args:
        folder: Папка сохранений.

    Returns:
        True, если оба файла сохранения на месте.
    """
    return (folder / LEVEL_FILE).is_file() and (folder / GAME_FILE).is_file()


def save_game(game: GameState, folder: Path) -> None:
    """Записывает партию в папку, создавая её при необходимости.

    Args:
        game: Состояние игры.
        folder: Папка сохранений. Старое сохранение заменяется.

    Raises:
        LevelError: Папку или файлы не удалось записать.
    """
    try:
        folder.mkdir(parents=True, exist_ok=True)
        save_level(game.level, folder / LEVEL_FILE)
        data = {name: getattr(game, name) for name in SAVE_FIELDS}
        data["explored"] = sorted(game.explored)
        text = json.dumps(data, ensure_ascii=False, indent=2)
        (folder / GAME_FILE).write_text(text + "\n", encoding="utf-8")
    except OSError as error:
        raise LevelError(f"Не удалось сохранить партию: {error}")


def load_game(folder: Path, rng: random.Random) -> GameState:
    """Читает партию из папки сохранений.

    Args:
        folder: Папка сохранений.
        rng: Генератор случайных чисел для продолжения партии.

    Returns:
        Состояние игры, готовое к продолжению.

    Raises:
        LevelError: Сохранение не найдено или повреждено.
    """
    level = load_level(folder / LEVEL_FILE)
    try:
        data = json.loads((folder / GAME_FILE).read_text(encoding="utf-8"))
        values = {name: data[name] for name in SAVE_FIELDS}
        explored = {Cell(*cell) for cell in data["explored"]}
        if any(type(value) is not int or value < 0
               for value in values.values()):
            raise ValueError("числа не могут быть отрицательными")
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise LevelError(f"Не удалось загрузить партию: {error}")
    return GameState(level=level, rng=rng, explored=explored, **values)


def delete_save(folder: Path) -> None:
    """Удаляет только файлы партии, пропуская отсутствующие.

    Args:
        folder: Папка сохранений.

    Raises:
        LevelError: Не удалось удалить сохранение.
    """
    paths = (folder / LEVEL_FILE, folder / GAME_FILE)
    try:
        for path in paths:
            if path.is_dir():
                raise IsADirectoryError(f"{path} — папка")
        for path in paths:
            path.unlink(missing_ok=True)
    except OSError as error:
        raise LevelError(f"Не удалось удалить сохранение: {error}") from error
