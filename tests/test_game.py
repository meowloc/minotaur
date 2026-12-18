"""Тесты игровой логики лабиринта."""

import random

import pytest

from minotaur import constants
from minotaur.custom_types import Player, Level, Cell
from minotaur.exceptions import MovementError, LevelError, GameStateError
from minotaur.game import (
    GameState, apply_bonus, check_collision, fog, key_actions,
    lose, move_monsters, move_player, step, win, change_level
)
from minotaur.monsters import Hunter, Wanderer, Minotaur, Phase, _get_area
from minotaur.pathfinding import get_bfs_distances


@pytest.fixture
def game_state():
    """Создаёт тестовый уровень с двумя игроками и монстром."""
    player_id_1 = "000001"
    player_id_2 = "000002"
    level = Level(
        maze=[
            list("#####"),
            list("#...#"),
            list("#...#"),
            list("#...#"),
            list("#####"),
        ],
        exit=Cell(3, 3),
        key=Cell(1, 3),
        players={
            player_id_1: Player(pos=Cell(1, 1)),
            player_id_2: Player(pos=Cell(1, 2)),
        },
        monsters=[(constants.HUNTER, Cell(2, 1))],
    )
    return player_id_1, player_id_2, level


@pytest.fixture
def move_check():
    """Создаёт тестовый уровень только с одним игроком."""
    player_id_1 = "000001"
    level = Level(
        maze=[
            list("#####"),
            list("#...#"),
            list("#...#"),
            list("#...#"),
            list("#####"),
        ],
        exit=Cell(3, 3),
        key=Cell(1, 3),
        players={player_id_1: Player(pos=Cell(2, 2))},
        monsters=[],
    )
    return player_id_1, level


@pytest.fixture
def round_state():
    """Создаёт большой лабиринт с удалёнными от игрока монстрами."""
    player_id = "000001"
    player_id_2 = "000002"
    level = Level(
        maze=[
            list("#############"),
            *[list("#...........#") for _ in range(11)],
            list("#############"),
        ],
        exit=Cell(3, 3),
        key=Cell(1, 3),
        players={
            player_id: Player(pos=Cell(1, 1)),
            player_id_2: Player(pos=Cell(1, 5)),
        },
        monsters=[
            (constants.HUNTER, Cell(11, 10)),
            (constants.WANDERER, Cell(11, 11)),
        ],
    )
    game = GameState(level=level, level_num=0, rng=random.Random(0))
    hunter = Hunter(position=Cell(11, 10))
    wanderer = Wanderer(position=Cell(11, 11))
    return player_id, player_id_2, game, wanderer, hunter


def test_move_directions(move_check):
    """Движение по четырём направлениям."""
    player_id, level = move_check
    player = level.players[player_id]
    for direction, expected in (
        ((0, 1), Cell(2, 3)),
        ((0, -1), Cell(2, 1)),
        ((-1, 0), Cell(1, 2)),
        ((1, 0), Cell(3, 2)),
    ):
        player.pos = Cell(2, 2)
        player.steps = 0
        move_player(direction, player_id, level)
        assert player.pos == expected
        assert player.steps == 1


def test_invalid_movement(game_state):
    """Нельзя двигаться в стену или на клетку напарника."""
    first, _, level = game_state
    for direction in ((-1, 0), (0, 1)):
        with pytest.raises(MovementError):
            move_player(direction, first, level)
        assert level.players[first].pos == Cell(1, 1)


def test_dead_partner_does_not_block(game_state):
    """Пойманный напарник не загораживает клетку, на которой он остался."""
    first, second, level = game_state
    level.players[second].is_alive = False
    move_player((0, 1), first, level)
    assert level.players[first].pos == Cell(1, 2)
    assert level.players[first].steps == 1


def test_alive_partner_still_blocks(game_state):
    """Живой напарник по-прежнему загораживает клетку."""
    first, second, level = game_state
    with pytest.raises(MovementError):
        move_player((0, 1), first, level)
    assert level.players[first].pos == Cell(1, 1)


def test_move_into_monster(game_state):
    """Столкновение с монстром убивает игрока."""
    player_id_1, player_id_2, level = game_state
    move_player((1, 0), player_id_1, level)
    assert level.players[player_id_1].is_alive is False
    assert level.players[player_id_1].pos == Cell(2, 1)


def test_unknown_bonus(game_state):
    """Неизвестный бонус вызывает ошибку."""
    player_id_1, player_id_2, level = game_state
    with pytest.raises(LevelError):
        apply_bonus("K", player_id_1, level)


def test_freeze_bonus(game_state):
    """Заморозка устанавливает число ходов."""
    player_id_1, player_id_2, level = game_state
    apply_bonus(constants.FREEZE, player_id_1, level)
    assert level.freeze_turns == constants.BONUS_FREEZE_STEPS


def test_torch_bonus(game_state):
    """Факел активируется для конкретного игрока."""
    player_id_1, player_id_2, level = game_state
    apply_bonus(constants.TORCH, player_id_1, level)
    assert level.players[player_id_1].torch_active is True


def test_compass_bonus(game_state):
    """Компас активируется для конкретного игрока."""
    player_id_1, player_id_2, level = game_state
    apply_bonus(constants.COMPASS, player_id_1, level)
    assert level.players[player_id_1].compass_active is True


def test_fog(round_state):
    """Свет и полутень занимают разные зоны вокруг игрока."""
    player_id, _, game, _, _ = round_state
    player = game.level.players[player_id]
    distances = get_bfs_distances(game.level.maze, player.pos)
    radius = constants.VIEW_RADIUS

    fog(game, player_id)

    status = player.cells_status
    active = set(status["active"])
    shadow = set(status["discovered"])
    assert active == {
        cell for cell, distance in distances.items()
        if distance <= radius
    }
    assert shadow == {
        cell for cell, distance in distances.items()
        if radius < distance <= radius + constants.SHADOW_RADIUS
    }
    assert active | shadow <= game.explored


def test_key_actions_movement(move_check):
    """Клавиша движения перемещает игрока."""
    player_id, level = move_check
    key_actions("d", level, player_id)
    assert level.players[player_id].pos == Cell(2, 3)


def test_key_actions_pause(move_check):
    """Клавиша паузы включает и выключает паузу."""
    player_id, level = move_check
    key_actions("p", level, player_id)
    assert level.is_pause_on is True
    key_actions("p", level, player_id)
    assert level.is_pause_on is False


def test_key_actions_help(move_check):
    """Клавиша помощи активирует помощь."""
    player_id, level = move_check
    key_actions("h", level, player_id)
    assert level.players[player_id].help_used is True


def test_key_actions_unknown_key(game_state):
    """Неизвестная клавиша вызывает ошибку."""
    first, _, level = game_state
    with pytest.raises(MovementError):
        key_actions("x", level, first)


def test_check_collision():
    """Совпадение клеток, обмен клетками и отсутствие столкновения."""
    assert check_collision(
        Cell(1, 1), Cell(2, 2), Cell(2, 2), Cell(2, 2)
    ) is True
    assert check_collision(
        Cell(1, 1), Cell(1, 2), Cell(1, 2), Cell(1, 1)
    ) is True
    assert check_collision(
        Cell(1, 1), Cell(3, 3), Cell(1, 2), Cell(3, 2)
    ) is False


def test_win(move_check):
    """Победа на обычном и последнем уровнях."""
    player_id, level = move_check
    player = level.players[player_id]
    for number, state in ((1, "Win"),
                          (constants.MAX_LEVEL, "gameCompleted")):
        player.score = 0
        player.score_from_bonuses = 20
        game = GameState(level=level, level_num=number,
                         rng=random.Random(0), turn=10)
        win(game)
        expected = (20 + constants.SCORE_PER_LEVEL
                    + max(0, constants.SCORE_SPEED_BASE - game.turn))
        assert game.state == state
        assert game.score == expected
        assert player.score == expected


def test_lose(move_check):
    """Поражение меняет состояние, но не начисляет очки."""
    player_id, level = move_check
    game = GameState(level=level, level_num=0, rng=random.Random(0))
    level.players[player_id].score = 150

    lose(game)

    assert game.state == "Lose"
    assert game.score == 150
    assert level.players[player_id].score == 150


def test_move_monsters_after_players(game_state):
    """После ходов обоих игроков охотник ловит ближайшего."""
    first, second, level = game_state
    game = GameState(level, 0, random.Random(0))
    game.players_old_pos = {first: level.players[first].pos,
                            second: level.players[second].pos}
    hunter = Hunter(position=Cell(2, 1))

    move_monsters(game, [hunter])

    assert level.monsters == [(constants.HUNTER, Cell(1, 1))]
    assert not level.players[first].is_alive


def test_move_monsters_before_second_player(game_state):
    """Если второй игрок ещё не ходил, охотник остаётся на месте."""
    first, _, level = game_state
    game = GameState(level, 0, random.Random(0))
    game.players_old_pos[first] = level.players[first].pos
    hunter = Hunter(position=Cell(2, 1))

    with pytest.raises(GameStateError, match="Не все живые игроки"):
        move_monsters(game, [hunter])
    assert hunter.position == Cell(2, 1)


def test_step_wait(round_state):
    """Ожидание считается действием без перемещения."""
    first, second, game, wanderer, hunter = round_state
    step(game, first, " ", [hunter, wanderer])
    assert game.level.players[first].pos == Cell(1, 1)
    assert game.level.players[first].steps == 0
    assert game.players_old_pos[first] == Cell(1, 1)
    assert game.turn == 0
    step(game, second, " ", [hunter, wanderer])
    assert game.turn == 1
    assert game.players_old_pos == {}


def test_step_compass(round_state):
    """Компас показывает путь, после чего игрок подбирает ключ."""
    first, second, game, wanderer, hunter = round_state
    game.level.players[first].compass_active = True
    step(game, first, " ", [hunter, wanderer])
    path = game.level.players[first].compass_path
    assert path == [Cell(1, 2), Cell(1, 3)]
    step(game, second, " ", [hunter, wanderer])
    step(game, first, "d", [hunter, wanderer])
    step(game, second, " ", [hunter, wanderer])
    step(game, first, "d", [hunter, wanderer])
    assert game.level.key is None
    assert game.level.is_key_taken is True


def test_step_win(round_state):
    """Победа наступает после последовательного выхода обоих игроков."""
    first, second, game, wanderer, hunter = round_state
    game.level.key = None
    game.level.players[first].pos = Cell(3, 2)
    game.level.players[second].pos = Cell(2, 3)

    step(game, first, "d", [hunter, wanderer])
    assert game.level.players[first].pos == game.level.exit
    assert game.state == "Round"
    assert game.turn == 0
    step(game, second, "s", [hunter, wanderer])

    assert game.state == "Win"
    assert game.turn == 1
    step(game, first, "d", [hunter, wanderer])
    assert game.level.players[first].pos == game.level.exit
    assert game.turn == 1


def test_step_one_player_wins(round_state):
    """Один живой игрок может завершить уровень."""
    first, second, game, wanderer, hunter = round_state
    game.level.key = None
    game.level.players[first].pos = Cell(3, 2)
    game.level.players[second].is_alive = False

    step(game, first, "d", [hunter, wanderer])

    assert game.state == "Win"
    assert game.level.players[first].score > 0
    assert game.level.players[second].score == 0


def test_step_exit_without_key(round_state):
    """Без ключа нельзя открыть выход."""
    first, second, game, wanderer, hunter = round_state
    game.level.players[first].pos = Cell(3, 2)
    step(game, first, "d", [hunter, wanderer])
    assert game.state == "Round"
    assert game.message == "Нельзя открыть дверь без ключа"


def test_step_lose(round_state):
    """После гибели обоих игроков состояние становится Lose."""
    first, second, game, wanderer, hunter = round_state
    game.level.players[first].is_alive = False
    hunter.position = Cell(1, 6)
    game.level.players[second].pos = Cell(1, 5)
    step(game, second, "d", [hunter, wanderer])
    assert game.level.players[second].is_alive is False
    assert game.state == "Lose"


def test_step_one_player_dead(round_state):
    """После гибели первого игрока второй завершает раунд."""
    first, second, game, wanderer, hunter = round_state
    game.level.players[first].is_alive = False
    step(game, first, "d", [hunter, wanderer])
    assert game.level.players[first].pos == Cell(1, 1)
    assert game.players_old_pos == {}
    step(game, second, " ", [hunter, wanderer])
    assert game.state == "Round"
    assert game.turn == 1
    assert game.players_old_pos == {}


def test_step_repeated_action_error(round_state):
    """Подбор бонуса и запрет повторного хода за раунд."""
    first, second, game, wanderer, hunter = round_state
    game.level.bonuses[Cell(1, 2)] = constants.COMPASS
    step(game, first, "d", [hunter, wanderer])
    assert Cell(1, 2) not in game.level.bonuses
    assert game.level.players[first].compass_active is True
    assert game.level.players[first].score_from_bonuses == (
        constants.SCORE_PER_BONUS
    )

    with pytest.raises(MovementError, match="очередь"):
        step(game, first, "d", [hunter, wanderer])

    assert game.level.players[first].pos == Cell(1, 2)
    assert game.turn == 0


def test_step_dead_second_player_completes_round(round_state):
    """Гибель второго игрока после первого хода не блокирует раунд."""
    first, second, game, wanderer, hunter = round_state
    hunter.position = Cell(1, 6)
    step(game, first, " ", [hunter, wanderer])
    step(game, second, "d", [hunter, wanderer])
    assert game.level.players[second].is_alive is False
    assert game.level.players[first].is_alive is True
    assert game.turn == 1
    assert game.players_old_pos == {}


def test_step_monster_collision_same_cell(round_state):
    """Монстр убивает игрока при совпадении конечных клеток."""
    from unittest.mock import Mock

    first, second, game, wanderer, hunter = round_state
    game.level.players[second].is_alive = False
    game.level.monsters = [(constants.HUNTER, Cell(2, 1))]
    monster = Mock(position=Cell(2, 1), symbol=constants.HUNTER)

    def tick(*args):
        monster.position = Cell(1, 1)

    monster.tick.side_effect = tick
    step(game, first, " ", [monster])
    assert game.level.players[first].is_alive is False
    assert game.state == "Lose"


def test_step_minotaur_jump_kills_player(round_state):
    """Игрок погибает в зоне прыжка Минотавра."""
    first, second, game, _, _ = round_state
    player = game.level.players[first]

    minotaur = Minotaur(Cell(1, 3))
    minotaur.phase = Phase.AIM
    minotaur.turns_left = 1
    landing = Cell(1, 2)
    minotaur.landing = landing
    minotaur.mark = _get_area(game.level.maze, landing)

    step(game, first, " ", [minotaur])
    step(game, second, " ", [minotaur])

    assert player.is_alive is False


def test_step_minotaur_jump_not_on_player(round_state):
    """Игрок вне зоны прыжка Минотавра остаётся жив."""
    first, second, game, _, _ = round_state
    player = game.level.players[first]

    minotaur = Minotaur(Cell(1, 3))
    minotaur.phase = Phase.AIM
    minotaur.turns_left = 1

    landing = Cell(1, 3)
    minotaur.landing = landing
    minotaur.mark = _get_area(game.level.maze, landing)

    step(game, first, " ", [minotaur])
    step(game, second, " ", [minotaur])

    assert player.is_alive


def test_step_minotaur_mark_does_not_kill(round_state):
    """Метка прицеливания не убивает игрока до прыжка."""
    first, second, game, _, _ = round_state
    player = game.level.players[first]

    minotaur = Minotaur(Cell(1, 3))
    minotaur.phase = Phase.AIM
    minotaur.turns_left = 2

    landing = Cell(1, 2)
    minotaur.landing = landing
    minotaur.mark = _get_area(game.level.maze, landing)

    step(game, first, " ", [minotaur])
    step(game, second, " ", [minotaur])

    assert player.is_alive


def test_next_level_changing(game_state):
    """Переход на новый уровень"""
    player_id_1, player_id_2, level = game_state
    player_1 = level.players[player_id_1]
    player_2 = level.players[player_id_2]
    game = GameState(level=level, level_num=1, rng=random.Random(0), turn=10)
    level.freeze_turns = 3
    player_1.score_from_bonuses = 20
    player_2.is_alive = False
    player_1.compass_active = True
    player_1.torch_active = True
    player_1.is_connected = True
    player_2.is_connected = True
    player_2.nick = "Jessica"
    player_1.nick = "Bella"

    win(game)
    player_score_1 = player_1.score
    change_level(game, player_id_2)

    level = game.level
    player_1 = next(
        player for player in level.players.values()
        if player.nick == "Bella"
    )
    player_2 = next(
        player for player in level.players.values()
        if player.nick == "Jessica"
    )

    assert player_2.is_alive is True
    assert game.turn == 0
    assert game.state == "Round"
    assert game.level_num == 2
    assert player_1.score_from_bonuses == 0
    assert player_1.torch_active is False
    assert player_1.compass_active is False
    assert level.freeze_turns == 0
    assert player_1.score == player_score_1


def test_fog_invalid_radius(game_state, monkeypatch):
    """Некорректные радиусы видимости вызывают ошибку."""
    first, _, level = game_state
    game = GameState(level=level, level_num=0, rng=random.Random(0))

    monkeypatch.setattr(constants, "VIEW_RADIUS", -1)
    with pytest.raises(LevelError):
        fog(game, first)

    monkeypatch.setattr(constants, "VIEW_RADIUS", 3)
    monkeypatch.setattr(constants, "SHADOW_RADIUS", -1)
    with pytest.raises(LevelError):
        fog(game, first)


def test_lose_after_win(game_state):
    """Нельзя проиграть после победы."""
    _, _, level = game_state
    game = GameState(level=level, level_num=0, rng=random.Random(0))

    game.state = "Win"
    with pytest.raises(GameStateError):
        lose(game)

    game.state = "gameCompleted"
    with pytest.raises(GameStateError):
        lose(game)


def test_win_after_lose(game_state):
    """Нельзя победить после гибели всех игроков."""
    _, _, level = game_state
    game = GameState(level=level, level_num=0, rng=random.Random(0))
    game.state = "Lose"

    for player in level.players.values():
        player.is_alive = False

    with pytest.raises(GameStateError):
        win(game)


def test_change_level_invalid_state(game_state):
    """Переход разрешён только после победы на уровне."""
    first, _, level = game_state
    game = GameState(level=level, level_num=0, rng=random.Random(0))

    for state in ("Round", "Lose", "gameCompleted"):
        game.state = state
        with pytest.raises(GameStateError):
            change_level(game, first)
