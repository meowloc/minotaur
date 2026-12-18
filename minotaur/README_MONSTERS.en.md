# <img src="../docs/icons/monsters.svg" width="24" height="24" alt=""> Monsters and pathfinding

🇷🇺 [Русская версия](README_MONSTERS.md)

This section describes how enemies move through the maze and how the
shortest path between two cells is found.

| Module | Contents |
|--------|----------|
| [`monsters.py`](monsters.py) | The base class `Monster` and the monsters `Hunter`, `Wanderer`, `Minotaur` |
| [`pathfinding.py`](pathfinding.py) | Input validation, neighbour search, BFS distances and the shortest path |

Tests: [`tests/test_monsters.py`](../tests/test_monsters.py),
[`tests/test_pathfinding.py`](../tests/test_pathfinding.py).

---

## Coordinates and the maze

- `Maze` is a `list[list[str]]`, indexed as `maze[row][col]`.
- Every cell is either a passage `FILE_AIR` or a wall `FILE_WALL`.
  The maze holds no objects: players, monsters and bonuses are stored
  separately (see `Level` in [`custom_types.py`](custom_types.py)).
- `Cell(row, col)` is a `NamedTuple`: `row` counts from the top, `col` from
  the left.
- Movement is in 4 directions, in the order of `constants.DIRECTIONS`:
  `up`, `down`, `left`, `right`.
- The outer edge of the maze is a border: its cells are never valid
  positions.

---

## Pathfinding

The maze is an unweighted graph, so breadth-first search (BFS) is used
everywhere.

### `validate_input(maze, cell)`

Checks that the maze and the cell are suitable for pathfinding. Raises
`LevelError` if:

- the maze is empty or `cell` is not a `Cell`;
- the maze is smaller than 5×5;
- the rows have different lengths;
- the maze contains symbols other than `FILE_AIR` and `FILE_WALL`;
- `cell` is on the border, outside the maze, or is a wall.

### `get_neighbors(maze, cell) -> list[Cell]`

Returns the passable cells next to `cell`, in the order of `DIRECTIONS`. If
only walls are around, the list is empty.

The check here is lighter than in `validate_input` (the whole maze is not
scanned): `LevelError` is raised if the maze is empty, or `cell` is on the
border, outside the maze, or is a wall.

### `get_bfs_distances(maze, start, blocked=()) -> dict[Cell, int]`

Returns the minimum number of steps from `start` to every reachable cell.
`start` itself is in the dictionary with distance `0`; unreachable cells are
not in it.

`blocked` is a collection of cells that cannot be crossed (for example, the
cells of other monsters). They do not appear in the dictionary, and cells
behind them may become unreachable.

### `get_shortest_path(maze, start, goal, length=None, blocked=()) -> list[Cell]`

Returns the shortest path from `start` to `goal`:

- the path **does not include `start`**: `path[0]` is the first step and the
  last element is `goal`;
- if `start == goal`, the list is empty;
- `length` keeps only the first `length` steps (`length < 1` is an error);
- `blocked` is avoided as in `get_bfs_distances`; `goal` itself must not be
  in `blocked`.

The search stops as soon as `goal` is reached, so the rest of the maze is
not visited.

Raises `LevelError` if `start` or `goal` fail `validate_input`, and
`UnreachableError` (a subclass of `LevelError`) if `goal` is unreachable
from `start` around `blocked`.

---

## Monsters

All monsters are dataclasses that inherit from `Monster`.

### `Monster`

| Field | Type | Description |
|-------|------|-------------|
| `symbol` | `ClassVar[str]` | Symbol on the map, set in each subclass |
| `position` | `Cell` | The cell the monster stands on |
| `step_rate` | `ClassVar[int]` | The monster acts once every this many turns |
| `turns_until_move` | `int` | Turns left until the monster acts |

```python
def tick(self, maze, players, turn, rng,
         is_freeze_active=False, key=None, occupied=frozenset()) -> None
```

One monster turn. Changes `position` in place and returns nothing. `tick`
checks freezing and speed, and the movement itself is done by `_step`, which
subclasses override.

- `players` is the dictionary of players (`Level.players`). Monsters hunt
  only living players (`is_alive`).
- `turn` is the number of the current turn.
- `rng` is passed in from outside so that behaviour is reproducible with a
  fixed seed.
- `is_freeze_active`: while the freeze is active, the monster stands still.
- `key` is the key position (`Level.key`), or `None` if the key has already
  been picked up. The hunter uses it.
- `occupied` is the cells of other monsters. A monster does not step into
  them and plans its path around them. If there is nowhere to step, it stays
  put. The code that calls `tick` for all monsters of a level must pass this
  set, otherwise monsters can end up in the same cell.

A player loses by sharing a cell with a monster or by swapping cells with it
during a turn (checked in `game.check_collision`).

### `Hunter` - `H`

Chases a player, but only while it can see them.

| Field | Default | Description |
|-------|---------|-------------|
| `previous` | `None` | The cell the hunter came from |
| `visibility_range` | `HUNTER_SIGHT_STEPS` (5) | Path length to the player within which the hunter sees them |

On each of its turns (once every `HUNTER_STEP_RATE` turns, every turn by
default):

1. Finds the nearest living player by the shortest path around `occupied`:
   the distances to all players are computed with a single BFS. On equal
   distance, the player that comes first in `players` is chosen. If no one
   is alive or reachable, it stays put.
2. If the path is longer than the sight range, the hunter does not see the
   player and wanders: it takes a random step and does not go back unless
   it is a dead end. With two players the sight range is larger by
   `HUNTER_SIGHT_TEAM_BONUS` (7) steps.
3. If the player is visible and the key still lies on the floor, the hunter
   tries to intercept them on the way to the key. It looks for the cell of
   that path nearest to the player that the hunter reaches no later than the
   player (`_get_intercept_cell`). If there is such a cell and the hunter is
   not standing in it, it goes there.
4. Otherwise (the key is taken, interception is impossible, or the hunter
   already stands at the interception point) it goes to the player along the
   shortest path.

The sight limit exists so that the hunter does not guard the key while the
player is far away. A hunter standing at the interception point does not
wait there but goes to the player: otherwise it would block the way to the
key forever.

### `Wanderer` - `W`

Wanders the maze at random and chases a player when they are close.

| Field | Default | Description |
|-------|---------|-------------|
| `last_seen` | `None` | The cell where the wanderer last saw a player |
| `previous` | `None` | The cell the wanderer came from |
| `visibility_range` | `WANDERER_CHASE_BFS_STEPS` (5) | Path length to the player within which the chase starts |

On each of its turns the wanderer picks a mode (`Mode`):

| Mode | When | What it does |
|------|------|--------------|
| `CHASE` | The path to the player is no longer than `visibility_range` | Takes the first step of the shortest path and remembers the player's cell in `last_seen` |
| `SEARCH` | The player is out of sight, but `last_seen` is set and is not the wanderer's own cell | Goes to `last_seen`. If it cannot be reached, forgets it and wanders |
| `WANDER` | In all other cases | A random step without going back; goes back only if it is the only way |

Upon reaching `last_seen`, the wanderer forgets it. Distance is measured
along the maze corridors, not in a straight line: the wanderer does not
notice a player standing behind a wall.

### `Minotaur` - `M`

The boss of level 7. It does not walk the corridors: it marks an area near a
player and jumps into it. It acts every turn and repeats three phases:

| Phase | Duration | What happens |
|-------|----------|--------------|
| Aim (`Phase.AIM`) | `MINOTAUR_AIM_TURNS` (2) turns | The nearest living player is chosen. The Minotaur picks the passage within jump range that is nearest to the player (possibly the player's own cell) and marks a 3×3 area around it, walls excluded (`mark`, shown as `!` on the map) |
| Jump | one turn | The Minotaur flies to the chosen cell (`landing`) over the walls. Every player inside the mark is caught (`jump_area`) |
| Rest (`Phase.REST`) | `MINOTAUR_REST_TURNS` (3) turns | Stands still, then aims again |

- The jump range `MINOTAUR_JUMP_RANGE` (6) is measured in a straight line,
  ignoring walls: `|Δrow| + |Δcol|`.
- The Minotaur does not land on cells of other monsters (`occupied`).
- `jump_area` is non-empty only on the turn of the jump; for drawing, take
  the mark from `mark`.
- A freeze stops all phases, so it extends the rest.
- If no players are alive, the Minotaur has no target.

### Errors

Unreachable players are skipped when choosing a target: a wanderer with no
target wanders, a hunter stays put. If a hunter or a wanderer stands on a
wall or on the border, choosing a target raises `LevelError` from
`get_bfs_distances` (the `validate_input` check).

---

## Settings

All parameters are in [`constants.py`](constants.py):

| Constant | Value | Purpose |
|----------|-------|---------|
| `HUNTER` | `"H"` | Hunter symbol on the map |
| `WANDERER` | `"W"` | Wanderer symbol on the map |
| `MINOTAUR` | `"M"` | Minotaur symbol on the map |
| `MINOTAUR_MARK` | `"!"` | Jump mark symbol |
| `HUNTER_STEP_RATE` | `1` | The hunter moves once every N turns |
| `HUNTER_SIGHT_STEPS` | `5` | Distance in steps from which the hunter sees a player |
| `HUNTER_SIGHT_TEAM_BONUS` | `7` | How many steps farther it sees with two players |
| `WANDERER_STEP_RATE` | `1` | The wanderer moves once every N turns |
| `WANDERER_CHASE_BFS_STEPS` | `5` | The wanderer's chase range in path steps |
| `MINOTAUR_JUMP_RANGE` | `6` | The Minotaur's jump range in cells |
| `MINOTAUR_AIM_TURNS` | `2` | Turns from the mark to the jump |
| `MINOTAUR_REST_TURNS` | `3` | Turns of rest after the jump |
| `MONSTER_MIN_SPAWN_DISTANCE` | `7` | Minimum distance from the player at which monsters spawn |
| `LEVEL_CONTENTS` | - | Number of minotaurs, hunters and wanderers per level (the first three numbers of each tuple) |
| `BONUS_FREEZE_STEPS` | `3` | For how many turns the Freeze bonus stops monsters |

The in-game legend (`LEGEND`) builds the monster descriptions from these
constants, so it updates automatically when they change.