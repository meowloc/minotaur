# 🎮 Game logic: movement, rounds, bonuses and level progression

🇷🇺 [Русская версия](https://github.com/meowloc/minotaur/blob/dev/minotaur/README_LOGIC.md)

This section describes the game logic: player actions, fog of war, interactions with monsters, scoring and level transitions.

| **Module** | **Contents** |
| --- | --- |
| [`game.py`](https://github.com/meowloc/minotaur/blob/dev/minotaur/game.py) | Game state and main game logic |
| [`constants.py`](https://github.com/meowloc/minotaur/blob/dev/minotaur/constants.py) | Controls, visibility radii, bonuses and scores |
| [`custom_types.py`](https://github.com/meowloc/minotaur/blob/dev/minotaur/custom_types.py) | Cell, Player and Level types |
| [`levels.py`](https://github.com/meowloc/minotaur/blob/dev/minotaur/levels.py) | New level generation |
| [`monsters.py`](https://github.com/meowloc/minotaur/blob/dev/minotaur/monsters.py) | Monster behavior and movement |
| [`pathfinding.py`](https://github.com/meowloc/minotaur/blob/dev/minotaur/pathfinding.py) | Maze paths and distances |
| [`exceptions.py`](https://github.com/meowloc/minotaur/blob/dev/minotaur/exceptions.py) | Project exceptions |

Tests: [`tests/test_game.py`](https://github.com/meowloc/minotaur/blob/dev/tests/test_game.py).

---

## GameState

`GameState` is a dataclass that stores the current game state.

| **Field** | **Contents** |
| --- | --- |
| `level`, `level_num` | Current level and its number |
| `rng` | Random number generator |
| `state` | `Round` — playing, `Win` — level completed, `Lose` — defeat, `gameCompleted` — game completed |
| `explored` | Set of explored cells |
| `players_old_pos` | Player positions before their actions in the current round |
| `turn` | Turn counter |
| `score` | Total player score |
| `message` | Message for the interface |

---

## game.py

- `fog(game, player_id)` — computes light and half-light cells using BFS. A torch increases the light radius. Explored cells are stored in `game.explored`.
- `move_player(direction, player_id, level)` — moves a player to a new cell and increases their step counter. Walls and the partner block movement (players can share the exit cell). Moving onto a monster's cell kills the player.
- `apply_bonus(bonus, player_id, level)` — activates freeze, torch or compass.
- `key_actions(key, level, player_id)` — handles movement, waiting, pause and help through `KEY_BINDINGS`.
- `check_collision(player_old_pos, monster_old_pos, player_new_pos, monster_new_pos)` — returns `True` if the player and monster end up in the same cell or swap positions.
- `lose(game)` — sets `Lose` and calculates the total score.
- `win(game)` — awards points to surviving players and sets `Win` or `gameCompleted`.
- `step(game, player_id, action, monsters_in_level)` — performs a player action and updates the round.
- `change_level(game, player_id)` — creates the next level after a win, revives players, resets effects and keeps their scores.

---

## Game round

1. `step` updates initial visibility and checks the game and player states.
2. Checks turn order and calls `key_actions`. Pause and help do not consume a turn.
3. Stores the player's old position in `players_old_pos`.
4. Checks defeat, key pickup and victory conditions. Without the key, a player can stand on the exit but cannot complete the level.
5. Collects a bonus, updates visibility after movement and recalculates the compass path if active.
6. Returns if not all living players have acted yet.
7. Calls `monster.tick` for each monster and checks collisions. For the Minotaur, `jump_area` is checked as well.
8. Updates monster positions in `level.monsters`, decreases the freeze timer if active and checks defeat.
9. If the round continues, clears `players_old_pos` and increases `turn`.

`occupied` contains the current positions of the other monsters. It is calculated before each monster's turn and passed to `tick`.

---

## Fog of war and bonuses

BFS (`get_bfs_distances`) calculates distances along maze corridors, not directly between coordinates. Cells within `VIEW_RADIUS` are stored in `cells_status["active"]`, and the next `SHADOW_RADIUS` steps in `cells_status["discovered"]`.

| **Bonus** | **Effect** |
| --- | --- |
| `FREEZE` | Freezes monsters for `BONUS_FREEZE_STEPS` turns |
| `TORCH` | Increases the player's light radius by `BONUS_TORCH_RADIUS` |
| `COMPASS` | Shows the shortest path to the key or, after pickup, to the exit, limited by `BONUS_COMPASS_RANGE` |

A collected bonus is removed from `level.bonuses`, and `SCORE_PER_BONUS` is added to the player's `score_from_bonuses`. Torch and compass effects are reset on the next level.

---

## Victory, defeat and scoring

- Victory occurs when the key has been collected and all living players are at the exit. A collected key is represented by `level.key = None`.
- Defeat occurs when no players are alive.
- On victory, each surviving player receives:

```python
constants.SCORE_PER_LEVEL + max(0, constants.SCORE_SPEED_BASE - game.turn) + player.score_from_bonuses
```

`game.score` is the sum of all player scores. No new points are awarded on defeat. `change_level` is allowed only in the `Win` state; the new level is created with `generate_level`, and scores are preserved by nickname.

---

## Errors and testing

- `MovementError` — unknown key, movement into a wall or a partner outside the exit, repeated action in the same round.
- `LevelError` — unknown bonus or invalid visibility radius.
- `GameStateError` — victory after defeat, when all players dead, defeat after victory or level transition without a `Win` state.

`tests/test_game.py` contains 33 tests. They cover movement, bonuses, visibility, controls, collisions, victory and defeat, rounds, the Minotaur's jump and level transitions. Functions with explicit exceptions have negative tests; `check_collision` also has a check for a `False` result.
