"""Размещение объектов, сохранение и загрузка уровня."""

import copy
import hashlib
import json
import random

from minotaur import constants
from minotaur.custom_types import Cell, Level, Player
from minotaur.exceptions import LevelError, MovementError, PlaceError
from minotaur.generator import add_loops, init_map_gen, making_labyrinth
from minotaur.online.bot import choose_move
from minotaur.pathfinding import get_bfs_distances, get_neighbors
from minotaur.pathfinding import get_shortest_path


def is_player_id(value):
    """Проверить, что идентификатор игрока — короткая шестнадцатеричная строка.

    Args:
        value: Ключ словаря игроков.

    Returns:
        ``True``, если строка содержит ``PLAYER_ID_LENGTH`` символов
        из 0–9 и a–f, например ``"e482ab"``, иначе ``False``.
    """
    return (type(value) is str
            and len(value) == constants.PLAYER_ID_LENGTH
            and all(char in "0123456789abcdef" for char in value))


def place_exit_and_player(map_matrix, rng=None):
    """Разместить выход и наиболее удалённого игрока вдоль внешних стен.

    Args:
        map_matrix: Карта из стен после init_map_gen. Не изменяется.
        rng: Генератор random.Random для воспроизводимости.

    Returns:
        Пара Cell (игрок, выход). До прокладки коридоров используется
        манхэттенское расстояние между потенциальными клетками прохода.
        Оба объекта стоят на нечётных координатах в клетке от внешней стены.
        При одинаковом расстоянии клетка выбирается случайно.

    Raises:
        PlaceError: Карта недопустима или содержит что-либо кроме стен.
    """
    if rng is None:
        rng = random.Random()

    height = len(map_matrix)
    if height < 5:
        raise PlaceError("Высота карты должна быть не меньше 5.")
    width = len(map_matrix[0])
    if width < 5:
        raise PlaceError("Ширина карты должна быть не меньше 5.")

    for row in map_matrix:
        if len(row) != width:
            raise PlaceError("Строки карты должны быть одной длины.")
        for cell in row:
            if cell != constants.FILE_WALL:
                raise PlaceError(
                    "Для расстановки нужна карта только из стен."
                )

    cells = []
    for row in range(1, height - 1, 2):
        for col in range(1, width - 1, 2):
            if (row == 1 or row == height - 2
                    or col == 1 or col == width - 2):
                cells.append(Cell(row, col))

    exit_pos = rng.choice(cells)
    exit_row, exit_col = exit_pos

    max_distance = -1
    farthest_cells = []
    for cell in cells:
        distance = abs(cell.row - exit_row) + abs(cell.col - exit_col)
        if distance > max_distance:
            max_distance = distance
            farthest_cells = [cell]
        elif distance == max_distance:
            farthest_cells.append(cell)

    player = rng.choice(farthest_cells)
    return player, exit_pos


def place_objects(level: Level, level_num, rng=None):
    """Расставить монстров, ключ и бонусы на готовой карте.

    Args:
        level: Уровень с готовой картой, игроком и выходом, без ключа,
            монстров и бонусов. Объекты добавляются в него на месте;
            карта и позиции игрока и выхода не меняются.
        level_num: Индекс уровня с нуля для выбора LEVEL_CONTENTS.
        rng: Генератор random.Random для воспроизводимости.

    Returns:
        Тот же Level с расставленными объектами после проверки.
        Монстры стоят не ближе MONSTER_MIN_SPAWN_DISTANCE шагов от
        каждого игрока и вне кратчайших путей игроков к выходу.
        Минимальные расстояния по проходам до ключа и выхода заданы
        в MONSTER_KEY_DISTANCE и MONSTER_EXIT_DISTANCE.
        Ключ и бонусы доступны по проходам. Выход и монстры
        при поиске пути не считаются препятствиями.
        Все объекты занимают разные клетки.

    Raises:
        PlaceError: Неверный индекс уровня,
            уровень уже содержит объекты или не хватает клеток.
        LevelError: Передан не Level, карта или координаты неверны.
    """
    if (type(level_num) is not int
            or not 0 <= level_num < constants.MAX_LEVEL):
        raise PlaceError("Недопустимый номер уровня.")
    if type(level) is not Level:
        raise LevelError("Для расстановки нужен объект Level.")
    validate_level(level)
    if level.key is not None or level.monsters or level.bonuses:
        raise PlaceError("Уровень уже содержит ключ, монстров или бонусы.")
    if rng is None:
        rng = random.Random()

    (minotaur, hunters, wanderers,
     bonus_count, _) = constants.LEVEL_CONTENTS[level_num]
    if not level.players:
        raise PlaceError("На уровне нет игроков.")
    player_positions = [player.pos for player in level.players.values()]
    # Расстояния и пути к выходу считаем от каждого игрока, чтобы монстр
    # не появился рядом со вторым игроком или на его пути к выходу.
    player_distances = [get_bfs_distances(level.maze, position)
                        for position in player_positions]
    distances = player_distances[0]
    exit_paths = set()
    for position in player_positions:
        exit_paths.update(get_shortest_path(level.maze, position, level.exit))

    exit_distances = get_bfs_distances(level.maze, level.exit)
    monster_cells = []
    free_cells = []
    for cell in distances:
        if cell in player_positions or cell == level.exit:
            continue
        free_cells.append(cell)
        nearest_player = min(player_distance[cell]
                             for player_distance in player_distances)
        if (nearest_player >= constants.MONSTER_MIN_SPAWN_DISTANCE
                and exit_distances[cell] >= constants.MONSTER_EXIT_DISTANCE
                and cell not in exit_paths):
            monster_cells.append(cell)

    monster_count = hunters + wanderers + minotaur
    if len(monster_cells) < monster_count:
        raise PlaceError("Недостаточно клеток для монстров.")
    if len(free_cells) < monster_count + bonus_count + 1:
        raise PlaceError("Недостаточно клеток для всех объектов.")

    # Если ключ слишком близко к монстрам, пробуем другую клетку.
    key_cells = free_cells.copy()
    rng.shuffle(key_cells)
    for key in key_cells:
        distances = get_bfs_distances(level.maze, key)
        suitable = [cell for cell in monster_cells
                    if distances[cell] >= constants.MONSTER_KEY_DISTANCE]
        if len(suitable) >= monster_count:
            level.key = key
            free_cells.remove(key)
            monster_cells = suitable
            break
    else:
        raise PlaceError("Нет доступной клетки для ключа.")

    symbols = [constants.HUNTER] * hunters + [constants.WANDERER] * wanderers
    symbols += [constants.MINOTAUR] * minotaur
    for symbol in symbols:
        cell = rng.choice(monster_cells)
        level.monsters.append((symbol, cell))
        monster_cells.remove(cell)
        free_cells.remove(cell)

    bonus_symbols = [constants.FREEZE, constants.TORCH, constants.COMPASS]
    for _ in range(bonus_count):
        cell = rng.choice(free_cells)
        level.bonuses[cell] = rng.choice(bonus_symbols)
        free_cells.remove(cell)

    validate_level(level)
    return level


def bots_can_finish(level, seed):
    """Проверить карту за одну пробную партию без изменения уровня.

    Args:
        level: Готовый уровень на одного или двух игроков.
        seed: Начальное значение для выбора первого игрока и ходов монстров.

    Returns:
        True, если хотя бы один бот вышел с общим ключом за отведённые
        раунды. False при поражении, невозможном ходе или зацикливании.
    """
    # game.py сам импортирует generate_level из этого модуля.
    from minotaur.online.game import choose_first_player, create_game
    from minotaur.online.game import game_snapshot, play_turn

    names = {pid: player.nick for pid, player in level.players.items()}
    game, monsters = create_game(validate_level(level), names, seed)
    order = list(names)
    if choose_first_player(game) != order[0]:
        order.reverse()
    keys = {"up": "w", "down": "s", "left": "a", "right": "d", None: " "}

    # Боты могут бесконечно ждать друг друга в узком проходе.
    for _ in range(len(level.maze) * len(level.maze[0])):
        for pid in order:
            if not game.level.players[pid].is_alive:
                continue
            snapshot = game_snapshot(game, monsters, pid)
            direction = choose_move(snapshot, pid)
            try:
                play_turn(game, monsters, pid, keys[direction])
            except MovementError:
                return False
            if game.escaped:
                return True
            if game.state == "Lose":
                return False
    return False


def generate_level(level_num, rng=None, player=None, second_nick=None):
    """Создать карту и расставить все объекты уровня.

    Args:
        level_num: Индекс уровня, начиная с нуля.
        rng: Общий генератор random.Random для всех этапов.
        player: Игрок на компьютере хоста. На уровень ставится его копия.
            Без этого аргумента создаётся одиночный игрок с ником «Игрок».
        second_nick: Ник второго игрока из лобби. Нужен, когда хост
            подключён к серверу. В одиночной игре игнорируется.

    Returns:
        Первая пройденная ботами карта. Если боты не справились,
        возвращается последняя карта с корректной расстановкой.

    Raises:
        GenerationError: Неверный номер уровня или размер карты.
        PlaceError: Не хватает мест, у игрока пустой ник или ID совпадают.
        LevelError: Невозможно добавить проходы или уровень некорректен.
    """
    if rng is None:
        rng = random.Random()
    if player is None:
        player = Player(nick="Игрок", pos=Cell(0, 0))
    participants = [player]
    if player.is_connected:
        participants.append(Player(nick=second_nick, pos=Cell(0, 0),
                                   is_connected=True, is_ready=True))

    players = {}
    for participant in participants:
        if type(participant.nick) is not str or not participant.nick:
            raise PlaceError("Для генерации нужен ник игрока.")
        digest = hashlib.md5(participant.nick.encode("utf-8")).hexdigest()
        player_id = digest[:constants.PLAYER_ID_LENGTH]
        if player_id in players:
            raise PlaceError("Идентификаторы игроков совпадают.")
        players[player_id] = participant

    # На маленькой карте рядом с двумя игроками может не остаться
    # подходящей клетки для монстра. Тогда строим новый лабиринт.
    last_level = None
    for _ in range(constants.GENERATION_ATTEMPTS):
        maze = init_map_gen(level_num)
        start, exit_pos = place_exit_and_player(maze, rng)
        making_labyrinth(maze, start, exit_pos, rng)
        add_loops(maze, constants.LEVEL_CONTENTS[level_num][4], rng)
        positions = [start]
        if len(players) == 2:
            positions.append(rng.choice(get_neighbors(maze, start)))
        level_players = {pid: copy.copy(p) for pid, p in players.items()}
        for participant, position in zip(level_players.values(), positions):
            participant.pos = position
        level = Level(maze=maze, exit=exit_pos, key=None,
                      players=level_players)
        try:
            place_objects(level, level_num, rng)
        except PlaceError:
            continue
        last_level = level
        if bots_can_finish(level, rng.getrandbits(32)):
            return level
    if last_level is None:
        raise PlaceError("Не удалось расставить объекты уровня.")
    return last_level


def validate_level(source):
    """Проверить Level после генерации или JSON-файл перед загрузкой.

    Args:
        source: Объект Level или путь к JSON-файлу UTF-8.

    Returns:
        Проверенный словарь данных, чтобы не читать файл повторно.
        Исходный Level не изменяется.

    Raises:
        LevelError: Файл недоступен, содержит неверный JSON или не UTF-8;
            отсутствуют обязательные поля или неверна структура данных;
            карта меньше 5x5, строки разной длины, есть посторонние символы
            или проходы на внешней границе; координаты не являются парой
            целых чисел, лежат в стене или вне внутренней части карты;
            идентификатор игрока не короткая шестнадцатеричная строка;
            неизвестен тип монстра или бонуса; любые два объекта
            занимают одну клетку; объект недостижим для игрока;
            остаток заморозки не является целым неотрицательным числом
            или состояние факела или компаса не является булевым значением.
    """
    try:
        # ДАННЫЕ: получаем поля уровня из объекта Level или JSON-файла.
        if type(source) is Level:
            data = {
                'maze': source.maze,
                'players': {player_id: {
                    'nick': player.nick,
                    'pos': player.pos, 'is_connected': player.is_connected,
                    'is_alive': player.is_alive, 'is_ready': player.is_ready,
                    'last_played_round': player.last_played_round,
                    'torch_active': player.torch_active,
                    'compass_active': player.compass_active,
                    'steps': player.steps, 'score': player.score,
                } for player_id, player in source.players.items()},
                'exit': source.exit,
                'key': source.key,
                'monsters': source.monsters,
                'bonuses': list(source.bonuses.items()),
                'freeze_turns': source.freeze_turns,
            }
        else:
            with open(source, encoding='utf-8') as file:
                data = json.load(file)

        # КАРТА: проверяем размеры, символы.
        maze = data['maze']
        if type(maze) is not list or len(maze) < 5:
            raise LevelError('Карта должна содержать не меньше пяти строк.')
        for row in maze:
            if type(row) is not list or len(row) < 5:
                raise LevelError('В строке карты нужен список из 5+ клеток.')
            if len(row) != len(maze[0]):
                raise LevelError('Строки карты должны быть одной длины.')
            for symbol in row:
                if symbol not in (constants.FILE_WALL, constants.FILE_AIR):
                    raise LevelError('На карте допустимы только # и .')
        # ГРАНИЦЫ: вся внешняя рамка карты должна состоять из стен.
        for row in range(len(maze)):
            for col in range(len(maze[0])):
                if row in (0, len(maze) - 1) or col in (0, len(maze[0]) - 1):
                    if maze[row][col] != constants.FILE_WALL:
                        raise LevelError('Граница карты должна быть стеной.')

        # ОБЪЕКТЫ: собираем названия и позиции в общий список.
        # Проверяем списки монстров и бонусов и допустимость их символов.
        if type(data['players']) is not dict:
            raise LevelError('Игроки должны быть словарём.')
        player_positions = []
        for player_id, player in data['players'].items():
            if type(player) is not dict:
                raise LevelError('Некорректные данные игрока.')
            if not is_player_id(player_id):
                raise LevelError('Некорректный идентификатор игрока.')
            if player.get('nick') is not None\
                    and type(player['nick']) is not str:
                raise LevelError('Некорректный никнейм игрока.')
            for field in ('is_connected', 'is_alive', 'is_ready',
                          'torch_active', 'compass_active'):
                if type(player.get(field, False)) is not bool:
                    raise LevelError('Некорректное состояние игрока.')
            if (player.get('last_played_round') is not None
                    and type(player['last_played_round']) is not int):
                raise LevelError('Некорректные данные игрока.')
            for field in ('steps', 'score'):
                if type(player.get(field, 0)) is not int:
                    raise LevelError('Некорректные данные игрока.')
            player_positions.append(player['pos'])
        objects = [('игрока', position) for position in player_positions]
        objects.append(('выхода', data['exit']))
        if data['key'] is not None:
            objects.append(('ключа', data['key']))
        if (type(data['monsters']) is not list
                or type(data['bonuses']) is not list):
            raise LevelError('Монстры и бонусы должны быть списками.')
        for symbol, position in data['monsters']:
            if symbol not in (constants.HUNTER, constants.WANDERER,
                              constants.MINOTAUR):
                raise LevelError('Неизвестный тип монстра.')
            objects.append(('монстра', position))
        for position, symbol in data['bonuses']:
            if symbol not in (constants.FREEZE, constants.TORCH,
                              constants.COMPASS):
                raise LevelError('Неизвестный тип бонуса.')
            objects.append(('бонуса', position))
        # КООРДИНАТЫ: два целых числа, клетка внутри карты и не в стене.
        # Занятые клетки храним вместе с названиями объектов для ошибок.
        occupied_cells = {}
        for name, position in objects:
            if type(position) not in (list, tuple, Cell) or len(position) != 2:
                raise LevelError('Нужна пара координат.')
            row, col = position
            if type(row) is not int or type(col) is not int:
                raise LevelError('Координаты должны быть целыми числами.')
            if not (0 < row < len(maze) - 1 and 0 < col < len(maze[0]) - 1):
                raise LevelError('Объект за пределами внутренней части карты.')
            if maze[row][col] != constants.FILE_AIR:
                raise LevelError('Объект находится в стене.')
            # СОВПАДЕНИЯ: никакие два объекта не могут занимать одну клетку.
            cell = Cell(*position)
            if cell in occupied_cells:
                raise LevelError(
                    f'Координаты {name} и {occupied_cells[cell]} совпадают.'
                )
            occupied_cells[cell] = name
        # ДОСТИЖИМОСТЬ: до каждого объекта должен быть путь от игрока.
        if player_positions:
            distances = get_bfs_distances(maze, Cell(*player_positions[0]))
            for cell in occupied_cells:
                if cell not in distances:
                    raise LevelError('Объект недостижим для игрока.')
        # ЭФФЕКТЫ: заморозка — целое число >= 0, факел — True или False.
        freeze_turns = data.get('freeze_turns', 0)
        if type(freeze_turns) is not int or freeze_turns < 0:
            raise LevelError('Остаток заморозки должен быть целым и >= 0.')
        return data
    except LevelError:
        raise
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
        raise LevelError(f'Не удалось проверить уровень: {error}')


def save_level(level, path):
    """Записать готовый уровень в JSON-файл UTF-8.

    Args:
        level: Корректный объект Level.
        path: Путь к файлу в существующей папке. Старый файл заменяется.

    Raises:
        LevelError: Ошибка преобразования или записи.
    """
    try:
        data = {
            'maze': level.maze,
            'players': {player_id: {
                'nick': player.nick,
                'pos': player.pos, 'is_connected': player.is_connected,
                'is_alive': player.is_alive, 'is_ready': player.is_ready,
                'last_played_round': player.last_played_round,
                'torch_active': player.torch_active,
                'compass_active': player.compass_active,
                'steps': player.steps, 'score': player.score,
            } for player_id, player in level.players.items()},
            'exit': level.exit,
            'key': level.key,
            'monsters': level.monsters,
            'bonuses': list(level.bonuses.items()),
            'freeze_turns': level.freeze_turns,
        }
        text = json.dumps(data, ensure_ascii=False, indent=2)
        with open(path, 'w', encoding='utf-8') as file:
            file.write(text + '\n')
    except (OSError, TypeError, ValueError, AttributeError) as error:
        raise LevelError(f'Не удалось сохранить уровень: {error}')


def load_level(path):
    """Проверить JSON-файл UTF-8 и создать Level.

    Args:
        path: Путь к файлу. Карта — список списков символов # и .,
            координаты — [row, col].
            Монстры — пары [символ, координата], бонусы — наоборот.
            key равен null после подбора. Без полей эффектов они выключены.

    Returns:
        Уровень с координатами Cell и сохранёнными эффектами.

    Raises:
        LevelError: Некорректный уровень, ошибка чтения или преобразования.
    """
    try:
        data = validate_level(path)
        maze = data['maze']
        players = {}
        for player_id, player in data['players'].items():
            players[player_id] = Player(
                nick=player.get('nick'),
                pos=Cell(*player['pos']),
                is_connected=player.get('is_connected', False),
                is_alive=player.get('is_alive', True),
                is_ready=player.get('is_ready', False),
                last_played_round=player.get('last_played_round'),
                torch_active=player.get('torch_active', False),
                compass_active=player.get('compass_active', False),
                steps=player.get('steps', 0), score=player.get('score', 0),
            )
        exit_pos = Cell(*data['exit'])
        key = None
        if data['key'] is not None:
            key = Cell(*data['key'])
        monsters = []
        for symbol, position in data['monsters']:
            monsters.append((symbol, Cell(*position)))
        bonuses = {}
        for position, symbol in data['bonuses']:
            bonuses[Cell(*position)] = symbol
        freeze_turns = data.get('freeze_turns', 0)
        return Level(maze=maze, exit=exit_pos, key=key, players=players,
                     monsters=monsters, bonuses=bonuses,
                     freeze_turns=freeze_turns)
    except LevelError:
        raise
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise LevelError(f'Не удалось загрузить уровень: {error}')
