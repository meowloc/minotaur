<div align="center">

# Minotaur

[![Tests](https://github.com/meowloc/minotaur/actions/workflows/tests.yml/badge.svg)](https://github.com/meowloc/minotaur/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white)
[![License](https://img.shields.io/badge/license-MIT-a3e635)](LICENSE)

**A turn-based ASCII console game: find the key, reach the exit and do not get caught by the monsters.**

[Rules](#rules) ·
[Run](#run) ·
[Controls](#controls) ·
[Architecture](#architecture) ·
[Development](#development) ·
[Team](#team) ·
[Русский](README.md)

<img src="docs/images/gameplay.gif" alt="The hunter chases the player on level four, the player reaches the exit" width="760">

</div>

## Rules

- Seven levels with a random maze. Each level is bigger than the previous one.
- Every level has a key, an exit and one or more monsters. **The exit opens
  only after the key has been picked up.** With two players, one of them
  finding the key is enough.
- The game is turn-based: the monsters move after your move. Walking into a wall
  does not cost a turn.
- Only part of the map around you is visible. There are three visibility modes:
  light (map and monsters), half-light (map only) and shadow (almost nothing).
- You lose by ending up in the same cell as a monster or by swapping cells with
  one during a turn.
- Points are awarded for moves and collected bonuses.
- You can save the game from the pause menu and continue later ("Continue" in
  the main menu). Saving works in single-player mode.

### Bonuses

| Symbol | Bonus | Effect |
|:------:|-------|--------|
| `*` | Freeze | Monsters stand still for 3 turns |
| `^` | Torch | Increases the view radius until the end of the level |
| `?` | Compass | Shows 8 cells of the path to the key or the exit |

### Monsters

| Symbol | Monster | Behavior |
|:------:|---------|----------|
| `H` | **Hunter** | Goes to the player along the shortest path (BFS) while it can see them |
| `W` | **Wanderer** | Walks randomly, and chases the player once they are closer than 5 steps |
| `M` | **Minotaur** | The boss of level 7: marks an area around the player (`!`), jumps into it over the walls and rests |

Details: [`minotaur/README_MONSTERS.en.md`](minotaur/README_MONSTERS.en.md)
([Русский](minotaur/README_MONSTERS.md)).

### Network game

Two players connect over TCP to a shared server. The lobby shows who is online,
has a common chat and lets you start a game with another player. Turns go in
order: the first player, then the second, then the monsters. A level is
completed when at least one player has reached the exit with the key.

## Run

You need **Python 3.10 or newer** and a terminal with UTF-8 and color support
(Linux, macOS, Windows Terminal). The window should be at least 80×32
characters: on the last level the map and the status lines take about 31 lines.

```bash
git clone https://github.com/meowloc/minotaur
cd minotaur
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

The main menu has: "New game", "Continue", "Network game", "Help", "Exit".

For the same mazes every time use `python main.py --seed 42`. The other launch
options (save folder, level file, server address for the network game) are
listed by `python main.py --help`.

## Controls

| Key | Action |
|-----|--------|
| `W` `A` `S` `D` or arrows | Move (also works in the Russian keyboard layout) |
| `Space` | Skip a turn |
| `H` | Help |
| `P` or `Esc` | Pause |

## Documentation

- In-game help: the `H` key, with the legend of symbols and the controls.
- [Technical specification](https://meowloc.ru/projects/minotaur/spec/) (an article on the author's site, in Russian).
- [Module documentation](minotaur/README.md) ([in Russian](minotaur/README.ru.md)).

## Architecture

The upper layer uses the layer below it, and all layers rely on the common
base. Who is responsible for which modules is described in the
[Team](#team) section.

```mermaid
flowchart LR
    UI["<b>LAUNCH AND INTERFACE</b><br/>────────────────────<br/>main.py: launch<br/>menus: menus<br/>render: drawing<br/>&nbsp;<br/>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"]:::layer
    LOGIC["<b>GAME LOGIC</b><br/>────────────────────<br/>game: moves and score<br/>savegame: saving<br/>online: server and chat<br/>&nbsp;<br/>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"]:::layer
    WORLD["<b>WORLD AND MONSTERS</b><br/>────────────────────<br/>levels: levels<br/>generator: maze<br/>monsters: monsters<br/>pathfinding: BFS<br/>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"]:::layer
    BASE["<b>COMMON BASE</b><br/>────────────────────<br/>constants<br/>custom_types<br/>exceptions<br/>&nbsp;<br/>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"]:::layer

    UI ==>|uses| LOGIC
    LOGIC ==>|uses| WORLD
    WORLD ==>|relies on| BASE

    classDef layer fill:#8a93a81f,stroke:#8a93a8,stroke-width:2px
    linkStyle default stroke:#8a93a8,stroke-width:2.5px
```

### Project structure

| Path | Contents |
|------|----------|
| `main.py` | Game launcher: menus and the game loop |
| `minotaur/` | Game code: generation, levels, monsters, pathfinding, game turns, drawing, menus |
| `minotaur/README.md` | Index of the detailed module documentation ([in Russian](minotaur/README.ru.md)) |
| `tests/` | Automated tests |
| `docs/repository-guide.md` | Git and pull request rules (in Russian) |

## Development

```bash
pip install -r requirements-dev.txt
pytest
flake8 main.py minotaur tests
```

CI runs the same checks on every pull request.

### Contributing and feedback

This is a student project, so we will most likely not develop it further. We
recommend cloning the repository and making any changes you like in your copy.
We will probably look at [issues](https://github.com/meowloc/minotaur/issues),
but not often.

The team's branch and pull request rules: [`docs/repository-guide.md`](docs/repository-guide.md)
(in Russian).

## Team

| Member | Responsible for |
|--------|-----------------|
| [meowloc](https://github.com/meowloc) | Monsters and pathfinding: `monsters`, `pathfinding` |
| [Kolya080808](https://github.com/Kolya080808) | Generation, levels, server and chat: `generator`, `levels`, `online` |
| [Bolshai-Shishka](https://github.com/Bolshai-Shishka) | Game turns, bonuses, score, saving: `game`, `savegame` |
| [kirills64173-ai](https://github.com/kirills64173-ai) | Interface and launch: `render`, `menus`, `main.py` |

## Acknowledgments

The game is built on [rich](https://github.com/Textualize/rich) (terminal
rendering) and [readchar](https://github.com/magmax/python-readchar) (keyboard
input).

## License

The project is released under the [MIT](LICENSE) license, © 2026 The Minotaur
Contributors. You are free to use, modify and distribute the code, including in
commercial projects, on one condition: keep the license text and the copyright
notice. The software is provided "as is", without warranty, and the authors are
not liable for the consequences of using it.

We stand for openness and honesty. We ask you to keep the `CREDITS`
(`minotaur/render.py`) as they are, adding your own names if you wish. That said,
nothing is forbidden: you are free to change the credits and to make any other
changes to the code.

The dependencies (`rich`, `readchar` and others) have their own licenses.
