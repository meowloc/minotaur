"""Обработка ходов игроков, игровых событий и переходов между уровнями."""

from dataclasses import dataclass, field
import random

from minotaur import constants
from minotaur.levels import generate_level
from minotaur.custom_types import Level, Cell
from minotaur.exceptions import MovementError, LevelError, GameStateError
from minotaur.monsters import Monster, Minotaur
from minotaur.pathfinding import get_shortest_path, get_bfs_distances


@dataclass
class GameState:
    """Хранит текущее состояние игры.

    Attributes:
        level: Текущий уровень с лабиринтом и игроками.
        level_num: Номер текущего уровня.
        rng: Генератор случайных чисел для поведения монстров.
        state: Состояние игры: Round/Win/Lose/gameCompleted.
        explored: Множество исследованных клеток лабиринта.
        players_old_pos: Исходные позиции игроков текущего раунда.
        turn: Количество выполненных игровых ходов.
        score: Количество набранных очков.
        message: Сообщение о результате последнего действия.
    """

    level: Level
    level_num: int
    rng: random.Random
    state: str = "Round"
    explored: set[Cell] = field(default_factory=set)
    players_old_pos: dict[str, Cell] = field(default_factory=dict)
    turn: int = 0
    score: int = 0
    message: str = ""


def fog(game: GameState, player_id: str) -> None:
    """Обновляет освещённые клетки и полутень.

    Вычисляет расстояния от игрока до доступных клеток.
    Факел увеличивает радиус света только для владельца.
    В освещённой области видны карта и монстры.
    В кольце полутени видна карта, но не монстры.
    Открытые клетки сохраняются в истории исследования.

    Args:
        game: Текущее состояние игры.
        player_id: ID игрока, для которого обновляется видимость.

    Raises:
        LevelError: Если радиус освещения отрицательный
            или радиус полутени меньше радиуса освещения.
    """
    player = game.level.players[player_id]
    distances = get_bfs_distances(game.level.maze, player.pos)

    light_radius = constants.VIEW_RADIUS
    if player.torch_active:
        light_radius += constants.BONUS_TORCH_RADIUS

    shadow_radius = light_radius + constants.SHADOW_RADIUS

    if light_radius < 0 or shadow_radius < light_radius:
        raise LevelError("Некорректный радиус видимости!")

    visible = {
        cell for cell, distance in distances.items()
        if distance <= light_radius
    }

    shadow = {
        cell for cell, distance in distances.items()
        if light_radius < distance <= shadow_radius
    }

    game.explored.update(visible | shadow)

    player.cells_status["active"] = list(visible)
    player.cells_status["discovered"] = list(shadow)


def move_player(direction: tuple, player_id: str, level: Level) -> None:
    """Перемещает игрока на одну клетку лабиринта.

    Проверяет стены, монстров и других живых игроков: пойманный
    напарник клетку не занимает. При успешном ходе обновляет позицию
    и число шагов.

    Args:
        direction: Смещение по строке и столбцу.
        player_id: ID игрока, который совершил передвижение.
        level: Уровень с лабиринтом и монстрами.

    Raises:
        MovementError: Если клетка занята стеной
            или другим живым игроком.
    """
    curr_player = level.players[player_id]
    new_pos = Cell(direction[0] + curr_player.pos.row,
                   direction[1] + curr_player.pos.col)
    other_players = {
        key: value
        for key, value in level.players.items()
        if key != player_id and value.is_alive
    }
    if level.maze[new_pos.row][new_pos.col] == constants.FILE_WALL:
        raise MovementError(
            "Ход невозможен: на пути стена!"
        )
    elif any(new_pos == other_player.pos
             for other_player in other_players.values()) and (
            new_pos != level.exit
    ):
        raise MovementError(
            "Ход невозможен: на пути напарник!"
        )
    elif any(monster_pos == new_pos
             for _, monster_pos in level.monsters):
        curr_player.is_alive = False
    curr_player.pos = new_pos
    curr_player.steps += 1


def apply_bonus(bonus: str, player_id: str, level: Level) -> None:
    """Применяет эффект бонуса к игроку.

    Заморозка останавливает монстров на заданное
    количество ходов. Факел активирует освещение,
    а компас включает отображение маршрута до ключа или выхода.

    Args:
        bonus: Тип бонуса, который получает игрок.
        player_id: ID игрока, к которому применяется бонус.
        level: Уровень, состояние которого изменяется.

    Raises:
        LevelError: Если передан неизвестный бонус.
    """
    curr_player = level.players[player_id]
    if bonus == constants.FREEZE:
        level.freeze_turns = constants.BONUS_FREEZE_STEPS
    elif bonus == constants.TORCH:
        curr_player.torch_active = True
    elif bonus == constants.COMPASS:
        curr_player.compass_active = True
    else:
        raise LevelError(f"Бонус {bonus} не находится в константах!")


def key_actions(key: str, level: Level, player_id: str) -> None:
    """Обрабатывает нажатие клавиши игроком.

    Выполняет перемещение, ожидание, паузу или вызов помощи.
    Во время паузы разрешает только помощь и снятие паузы.

    Args:
        key: Нажатая клавиша.
        level: Текущий уровень игры.
        player_id: ID игрока, выполняющего действие.

    Raises:
        MovementError: Если клавиша неизвестна или ход невозможен.
    """
    if key not in constants.KEY_BINDINGS:
        raise MovementError(f"Клавиша {key} не находится в константах!")
    curr_action = constants.KEY_BINDINGS[key]
    if not level.is_pause_on:
        if curr_action == "wait":
            pass
        elif curr_action in ["up", "down", "left", "right"]:
            move_player(constants.DIRECTIONS[curr_action], player_id, level)
        elif curr_action == "pause":
            level.is_pause_on = True
        elif curr_action == "help":
            level.players[player_id].help_used = True
    else:
        if curr_action == "pause":
            level.is_pause_on = False
        elif curr_action == "help":
            level.players[player_id].help_used = True


def check_collision(player_old_pos: Cell, monster_old_pos: Cell,
                    player_new_pos: Cell, monster_new_pos: Cell) -> bool:
    """Проверяет столкновение игрока с монстром.

    Учитывает совпадение конечных позиций и ситуацию,
    когда игрок и монстр поменялись местами за один ход.

    Args:
        player_old_pos: Позиция игрока до хода.
        monster_old_pos: Позиция монстра до хода.
        player_new_pos: Позиция игрока после хода.
        monster_new_pos: Позиция монстра после хода.

    Returns:
        True, если произошло столкновение, иначе False.
    """
    return ((player_new_pos == monster_new_pos) or
            ((player_new_pos == monster_old_pos) and
             (player_old_pos == monster_new_pos)))


def lose(game: GameState) -> None:
    """Обрабатывает поражение игроков.

    Устанавливает состояние Lose и подсчитывает суммарные
    очки игроков.

    Args:
        game: Текущее состояние игры.

    Raises:
        GameStateError: Если уровень или игра уже пройдены.
    """
    if game.state in ["Win", "gameCompleted"]:
        raise (GameStateError
               ("Поражение невозможно, вы уже прошли данный уровень!"))
    game.state = "Lose"
    game.score = sum(player.score for player in game.level.players.values())


def win(game: GameState) -> None:
    """Обрабатывает успешное прохождение уровня.

    Начисляет выжившим игрокам очки за уровень, скорость
    прохождения и собранные бонусы.
    Устанавливает состояние Win или gameCompleted
    в зависимости от номера уровня.

    Args:
        game: Текущее состояние игры.

    Raises:
        GameStateError: Если игроки уже проиграли.
    """
    if game.state == "Lose" and not any(
            player.is_alive for player in game.level.players.values()
    ):
        raise GameStateError("Победа невозможна, когда вы уже проиграли!")
    game.state = "Win" if game.level_num < constants.MAX_LEVEL \
        else "gameCompleted"
    for player in game.level.players.values():
        if player.is_alive:
            player.score += (
                    constants.SCORE_PER_LEVEL
                    + max(0, constants.SCORE_SPEED_BASE - game.turn)
                    + player.score_from_bonuses
            )
    game.score = sum(player.score for player in game.level.players.values())


def move_monsters(game: GameState, monsters: list[Monster]) -> None:
    """Делает ход всех монстров уровня и отмечает пойманных игроков.

    Монстры ходят по очереди. Каждый обходит клетки остальных, уже
    с учётом их новых позиций. Игрок пойман, если оказался с монстром
    в одной клетке, поменялся с ним клетками или попал в область
    прыжка Минотавра. После хода обновляет ``level.monsters`` и
    уменьшает счётчик заморозки.

    Каждый живой игрок к этому моменту должен уже походить и быть
    в ``game.players_old_pos``.

    Args:
        game: Текущее состояние игры.
        monsters: Монстры текущего уровня.

    Raises:
        GameStateError: Если хотя бы один живой игрок ещё не сделал ход.
    """
    level = game.level
    if any(player.is_alive and player_id not in game.players_old_pos
           for player_id, player in level.players.items()):
        raise GameStateError("Не все живые игроки сделали ход.")

    is_freeze_active = level.freeze_turns > 0

    for monster in monsters:
        monster_old_pos = monster.position
        occupied = frozenset(other.position for other in monsters
                             if other is not monster)
        monster.tick(level.maze, level.players, game.turn, game.rng,
                     is_freeze_active, level.key, occupied)

        for player_id, player in level.players.items():
            if not player.is_alive:
                continue
            if (check_collision(game.players_old_pos[player_id],
                                monster_old_pos, player.pos,
                                monster.position)
                    or (isinstance(monster, Minotaur)
                        and player.pos in monster.jump_area)):
                player.is_alive = False

    level.monsters = [(monster.symbol, monster.position)
                      for monster in monsters]
    if is_freeze_active:
        level.freeze_turns -= 1


def step(game: GameState, player_id: str, action: str,
         monsters_in_level: list[Monster]) -> None:
    """Выполняет действие игрока и обновляет состояние раунда.

    Обрабатывает движение, ожидание, паузу и вызов помощи.
    Сохраняет исходную позицию игрока для проверки столкновений.
    Обновляет туман войны, подбирает ключ и применяет бонусы.
    Пересчитывает маршрут компаса при его наличии.

    После действий всех живых игроков перемещает монстров.
    Проверяет столкновения, включая обмен позициями.
    Учитывает заморозку монстров и уменьшает её длительность.
    Проверяет условия победы и поражения.
    При завершении раунда увеличивает счётчик ходов.

    Args:
        game: Текущее состояние игры.
        player_id: ID игрока, выполняющего действие.
        action: Нажатая клавиша.
        monsters_in_level: Монстры текущего уровня.

    Raises:
        MovementError: Если клавиша неизвестна, ход невозможен
            или нарушена очерёдность действий.
        LevelError: Если бонус неизвестен или радиус
            видимости некорректен.
    """

    if game.turn == 0:
        fog(game, player_id)

    if game.state != "Round":
        return
    curr_level = game.level
    curr_level.monsters = [
        (monster.symbol, monster.position)
        for monster in monsters_in_level
    ]
    if not curr_level.players[player_id].is_alive:
        return
    other_players = {
        key: value
        for key, value in curr_level.players.items()
        if key != player_id
    }
    curr_level.players[player_id].help_used = False
    player_old_pos = curr_level.players[player_id].pos

    if (player_id in game.players_old_pos
            and constants.KEY_BINDINGS.get(action) not in ("pause", "help")):
        raise MovementError("Ваша очередь еще не настала")
    key_actions(action, curr_level, player_id)
    if curr_level.is_pause_on:
        return
    else:
        if curr_level.players[player_id].help_used:
            return
        elif constants.KEY_BINDINGS[action] == "pause":
            return
        else:
            game.players_old_pos[player_id] = player_old_pos
            if all(not player.is_alive
                   for player in curr_level.players.values()):
                lose(game)
                return
            if (curr_level.key == curr_level.players[player_id].pos
                    and curr_level.players[player_id].is_alive):
                curr_level.key = None
            if (curr_level.players[player_id].pos == curr_level.exit
                    and curr_level.is_key_taken
                    and curr_level.players[player_id].is_alive):
                if all(
                        player.pos == curr_level.exit
                        or not player.is_alive
                        for player in other_players.values()
                ):
                    game.turn += 1
                    win(game)
                    return
            if (curr_level.players[player_id].pos == curr_level.exit
                    and not curr_level.is_key_taken
                    and curr_level.players[player_id].is_alive):
                game.message = "Нельзя открыть дверь без ключа"
            if (curr_level.players[player_id].pos in curr_level.bonuses
                    and curr_level.players[player_id].is_alive):
                bonus = curr_level.bonuses.pop(
                    curr_level.players[player_id].pos
                )
                apply_bonus(bonus, player_id, curr_level)
                curr_level.players[player_id].score_from_bonuses \
                    += constants.SCORE_PER_BONUS
            if (game.players_old_pos[player_id]
                    != curr_level.players[player_id].pos):
                game.explored.add(game.players_old_pos[player_id])
                fog(game, player_id)
            if curr_level.players[player_id].compass_active:
                curr_level.players[player_id].compass_path = get_shortest_path(
                    curr_level.maze,
                    curr_level.players[player_id].pos,
                    curr_level.exit
                    if curr_level.key is None
                    else curr_level.key,
                    constants.BONUS_COMPASS_RANGE
                )
            alive_ids = {
                curr_id for curr_id, player in curr_level.players.items()
                if player.is_alive
            }
            if not alive_ids <= game.players_old_pos.keys():
                return
            move_monsters(game, monsters_in_level)
            if all(not player.is_alive
                   for player in curr_level.players.values()):
                lose(game)
                return
            game.players_old_pos.clear()
            game.turn += 1


def change_level(game: GameState, player_id: str) -> None:
    """Подготавливает игру к переходу на следующий уровень.

    Увеличивает номер уровня, восстанавливает игроков,
    сбрасывает временные эффекты и сохраняет набранные очки.

    Args:
        game: Текущее состояние игры.
        player_id: ID игрока, запускающего генерацию уровня.

    Raises:
        GameStateError: Если текущий уровень не пройден, проигран
            или игра уже завершена.
    """
    if game.state != "Win":
        raise GameStateError(
            "Переход на следующий уровень невозможен в данный момент!")
    game.level_num += 1
    game.state = "Round"
    game.turn = 0
    game.explored.clear()
    game.message = ""
    game.players_old_pos.clear()
    old_player_score = {}

    for player in game.level.players.values():
        player.is_alive = True
        player.torch_active = False
        player.compass_active = False
        player.score_from_bonuses = 0
        old_player_score[player.nick] = player.score

    second_nick = next(
        (player.nick for curr_id, player in game.level.players.items()
         if curr_id != player_id),
        None
    )

    game.level = generate_level(
        game.level_num,
        game.rng,
        game.level.players[player_id],
        second_nick
    )

    for player in game.level.players.values():
        player.score = old_player_score[player.nick]
