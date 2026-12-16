"""Бот сетевой игры: выбирает ход по снимку партии ``game.update``.

Бот идёт кратчайшим путём к ключу, а с ключом к выходу. Путь он ищет в
обход монстров (сначала с запасом ``SAFE_RADIUS`` клеток, потом вплотную)
и метки прыжка Минотавра. Если безопасного шага к цели нет, бот отступает
туда, где монстр дальше всего, или ждёт на месте.
"""

from collections import deque
from collections.abc import Callable
from typing import Any

from minotaur.custom_types import Cell
from minotaur.exceptions import LevelError, MovementError
from minotaur.pathfinding import get_neighbors, get_shortest_path

STEPS = {(-1, 0): "up", (1, 0): "down", (0, -1): "left", (0, 1): "right"}
SAFE_RADIUS = 2
LOOK = 8


def monster_distance(snapshot: dict[str, Any]) -> dict[Cell, int]:
    """Расстояние по коридорам до ближайшего монстра (не дальше ``LOOK``).

    Клетки метки прыжка Минотавра получают расстояние 0, как сам монстр,
    но опасность от них не расходится: рядом с меткой стоять можно.

    Raises:
        LevelError: Если в снимке нет данных уровня или они пусты.
    """
    level = snapshot.get("level")
    if not level:
        raise LevelError("Нет данных уровня.")
    dist: dict[Cell, int] = {}
    front = monsters_at(snapshot)
    for step in range(LOOK + 1):
        dist.update(dict.fromkeys(front, step))
        front = {near for cell in front
                 for near in get_neighbors(level["maze"], cell)} - dist.keys()
    dist.update(dict.fromkeys(map(Cell._make, snapshot["minotaur_marks"]), 0))
    return dist


def choose_move(snapshot: dict[str, Any], player_id: str) -> str | None:
    """Выбирает ход бота.

    Args:
        snapshot: Последний снимок партии с сервера.
        player_id: ID бота.

    Returns:
        Направление ``up``, ``down``, ``left`` или ``right``; None, если
        лучше пропустить ход (выбыл, уже у цели или безопаснее стоять).

    Raises:
        ValueError: Если ID бота пуст.
    """
    if not player_id:
        raise ValueError("Не указан ID бота.")
    level, escaped = snapshot["level"], snapshot["escaped"]
    me = level["players"].get(player_id)
    if me is None or not me["is_alive"] or player_id in escaped:
        return None
    maze, start = level["maze"], Cell(*me["pos"])
    goal = Cell(*(level["key"] or level["exit"]))
    others = {Cell(*info["pos"]) for pid, info in level["players"].items()
              if pid != player_id and info["is_alive"] and pid not in escaped}
    dist = monster_distance(snapshot)

    def far(cell: Cell) -> int:
        return dist.get(cell, LOOK + 1)

    for radius in (SAFE_RADIUS, 1, -1):
        blocked = others | {cell for cell, d in dist.items() if d <= radius}
        try:
            path = get_shortest_path(maze, start, goal,
                                     blocked=blocked - {start, goal})
        except LevelError:
            continue
        if not path:
            return None
        # Монстр ходит после игроков: шаг безопасен, если до монстра
        # останется хотя бы две клетки.
        if far(path[0]) >= 2:
            return direction(start, path[0])
        break
    return retreat(maze, start, others | monsters_at(snapshot), far)


def monsters_at(snapshot: dict[str, Any]) -> set[Cell]:
    """Клетки, где стоят монстры.

    Raises:
        LevelError: Если поле ``monsters`` отсутствует или равно ``None``.
    """
    monsters = snapshot["level"].get("monsters")
    if monsters is None:
        raise LevelError("Нет списка монстров.")
    return {Cell(*pos) for _, pos in monsters}


def retreat(maze: list, start: Cell, blocked: set[Cell],
            far: Callable[[Cell], int]) -> str | None:
    """Первый шаг к ближайшей клетке, где до монстра хотя бы две клетки.

    Так бот выходит из метки прыжка 3 × 3 и уходит от погони. Если такой
    клетки рядом нет, он шагает туда, где монстр дальше всего, а при
    равенстве стоит на месте.

    Raises:
        LevelError: Если лабиринт пуст.
    """
    if not maze:
        raise LevelError("Лабиринт пуст.")
    if far(start) >= 2:
        return None
    first = {cell: cell for cell in get_neighbors(maze, start)
             if cell not in blocked}
    queue = deque(first)
    while queue:
        cell = queue.popleft()
        if far(cell) >= 2:
            return direction(start, first[cell])
        for near in get_neighbors(maze, cell):
            if near not in first and near not in blocked and near != start:
                first[near] = first[cell]
                queue.append(near)
    best = max([start, *(c for c in get_neighbors(maze, start)
                         if c not in blocked)], key=far)
    return None if best == start else direction(start, best)


def direction(start: Cell, step: Cell) -> str:
    """Направление шага из ``start`` в соседнюю клетку ``step``.

    Raises:
        MovementError: Если из ``start`` нельзя попасть в ``step`` за один
            шаг по горизонтали или вертикали.
    """
    delta = (step.row - start.row, step.col - start.col)
    if delta not in STEPS:
        raise MovementError(f"Недопустимый шаг из {start} в {step}.")
    return STEPS[delta]
