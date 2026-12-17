"""Тесты для модуля minotaur.render."""

import io
import random

import pytest
from rich.console import Console
from rich.style import Style
from rich.text import Text

from minotaur import constants
from minotaur import render as render_module
from minotaur.custom_types import Cell, Level, Player
from minotaur.game import GameState
from minotaur.render import (
    _wall_symbol, boxed, cursed_title, draw, plural, render_end,
    render_credits, render_help, render_hud, render_map, render_screen,
)

ME, ALLY_ID = "000001", "000002"
CORRIDOR = [list("##########"), list("#........#"), list("##########")]
LIT = [Cell(1, c) for c in range(1, 6)]
HUNTER = (constants.HUNTER, Cell(1, 4))


def make_game(lit=(), shadow=(), explored=(), monsters=(), key=None,
              players=None) -> GameState:
    """Собирает игру на карте-коридоре с заданной видимостью."""
    players = players or {ME: Player(pos=Cell(1, 1), nick="Аня")}
    players[ME].cells_status = {"active": list(lit),
                                "discovered": list(shadow)}
    level = Level(maze=CORRIDOR, exit=Cell(1, 8), key=key, players=players,
                  monsters=list(monsters))
    return GameState(level=level, level_num=0, rng=random.Random(0),
                     explored=set(explored))


def row(game, number=1, marks=()) -> str:
    """Возвращает одну строку карты как обычный текст."""
    return render_map(game, ME, marks).plain.split("\n")[number]


def capture(renderable, width=100) -> list[str]:
    """Печатает объект в консоль без терминала и возвращает строки."""
    console = Console(file=io.StringIO(), force_terminal=False, width=width)
    console.print(renderable)
    return console.file.getvalue().rstrip("\n").split("\n")


@pytest.mark.parametrize("kwargs,start,expected", [
    ({"lit": LIT, "monsters": [HUNTER], "key": Cell(1, 3)}, 0, "|P·KH·"),
    ({"lit": [Cell(1, 1)], "shadow": [Cell(1, 2), Cell(1, 3)],
      "monsters": [HUNTER], "key": Cell(1, 3)}, 1, "P··"),
])
def test_map_visibility(kwargs, start, expected):
    """Свет показывает всё, полутень и память только карту без монстров."""
    assert row(make_game(**kwargs))[start:start + len(expected)] == expected


def test_fog_hides_walls_and_jump_mark_shows_through():
    """Стены вдали скрыты, метка видна в тени, монстр рисуется поверх неё."""
    game = make_game(lit=[Cell(1, 1), Cell(1, 2)])
    assert render_map(make_game(), ME).plain.strip() == ""
    assert row(game, 0) == "+---" + " " * 6
    assert row(game, marks={Cell(1, 6)})[6] == constants.MINOTAUR_MARK
    game.level.monsters = [(constants.MINOTAUR, Cell(1, 2))]
    assert row(game, marks={Cell(1, 2)})[2] == constants.MINOTAUR


def test_exit_is_gray_until_key_is_taken():
    """Выход серый, пока ключ не подобран, потом цветной."""
    for key, name in ((Cell(1, 3), "exit_locked"), (None, "exit")):
        text = render_map(make_game(lit=LIT + [Cell(1, 8)], key=key), ME)
        color = text.get_style_at_offset(Console(), 19).color
        assert color == Style.parse(constants.PALETTE[name]).color


def test_players_on_exit_are_not_drawn():
    """На клетке выхода виден только выход, а не игрок или напарник."""
    exit_cell = Cell(1, 8)
    players = {ME: Player(pos=exit_cell),
               ALLY_ID: Player(pos=exit_cell)}
    game = make_game(lit=LIT + [exit_cell], players=players)
    assert row(game)[8] == constants.EXIT
    game.level.monsters = [(constants.HUNTER, exit_cell)]
    assert row(game)[8] == constants.HUNTER


def test_ally_compass_wall_symbols_and_plural():
    """Напарник, путь компаса, символы стен и склонение «ход»."""
    players = {ME: Player(pos=Cell(1, 1), compass_path=[Cell(1, 2)]),
               ALLY_ID: Player(pos=Cell(1, 3), is_alive=True)}
    players[ME].compass_active = True
    path = render_map(make_game(lit=LIT, players=players), ME)
    assert path.get_style_at_offset(Console(), 13).color == Style.parse(
        constants.PALETTE["compass"]).color
    players[ALLY_ID].is_alive = False
    assert row(make_game(lit=LIT, players=players))[3] == "·"
    assert [_wall_symbol(CORRIDOR, c) for c in
            (Cell(0, 0), Cell(0, 1), Cell(1, 0))] == ["+", "-", "|"]
    assert plural(2, ("ход", "хода", "ходов")) == "2 хода"


def test_hud_shows_state_of_player_and_team():
    """HUD показывает уровень, очки, ходы, бонусы игрока и напарника."""
    players = {ME: Player(pos=Cell(1, 1), nick="Аня", torch_active=True),
               ALLY_ID: Player(pos=Cell(1, 2), nick="Боря", is_alive=False)}
    game = make_game(key=Cell(1, 3), players=players)
    game.turn, game.score, game.message = 3, 120, "Там стена"
    hud = render_hud(game, ME).plain
    for part in ("Уровень 1 из 7", "Очки: 120", "3 хода", "Ключ: нет",
                 "Факел: да", "Боря: 0 (пойман)", "Там стена"):
        assert part in hud


def test_screen_is_a_stable_rectangular_frame():
    """Рамка ровная, размер не зависит от хода и сообщений."""
    game = make_game(lit=[Cell(1, 1)])
    lines = capture(render_screen(game, ME))
    assert len({len(line) for line in lines[:-2]}) == 1
    assert lines[0][0] in ("╭", "┌") and "MINOTAUR" in lines[0]
    game.turn, game.message = 112, "Там стена"
    assert (len(after := capture(render_screen(game, ME))),
            len(after[0])) == (len(lines), len(lines[0]))


def test_help_end_screens_and_centering():
    """Справка с легендой, экран окончания с очками, центровка кадра."""
    assert all(n in render_help().plain for _, n, _ in constants.LEGEND)
    game = make_game()
    game.score = 250
    assert "█" in render_end(game, True).plain  # большая надпись
    assert "Очки: 250" in render_end(game, False).plain
    console = Console(file=io.StringIO(), force_terminal=False, width=100)
    draw(boxed(Text("x")), console)
    assert console.file.getvalue().startswith(" " * 10)


@pytest.mark.parametrize("frame", range(render_module.BLINK_PERIOD))
def test_cursed_title_keeps_shape_and_blinks(frame):
    """Надпись не съезжает и не пропадает, на тёмных кадрах тускнеет."""
    title = cursed_title(frame)
    lines = title.plain.split("\n")
    assert len(lines) == 5 and {len(line) for line in lines} == {45}
    if frame in render_module.BLINK_FRAMES:
        assert {str(span.style) for span in title.spans} == {"bold #5a1616"}


def test_victory_and_credits_animate_without_changing_size():
    """Блик и искры меняются по кадрам, титры проявляются, размер тот же."""
    frames = [render_end(make_game(), True, n).plain for n in range(8)]
    assert len(set(frames)) > 1 and len({len(f) for f in frames}) == 1
    first, last = render_credits(0).plain, render_credits().plain
    assert len(first) == len(last)
    assert "meowloc" in last and "meowloc" not in first
    links = {sp.style.link for sp in render_credits().spans
             if not isinstance(sp.style, str)}
    assert {"https://meowloc.com", "https://infosecfamily.ru"} <= links


def test_jump_warning_texts():
    """Предупреждение о прыжке зависит от числа оставшихся ходов."""
    from minotaur.custom_types import Cell
    from minotaur.render import jump_warning
    marks = {Cell(1, 1)}
    assert jump_warning(set()) == ""
    assert "целится" in jump_warning(marks)
    assert "через 2 хода" in jump_warning(marks, 2)
    assert "следующего хода" in jump_warning(marks, 1)


def test_hud_shows_warning():
    """Предупреждение рисуется в HUD, высота кадра не меняется."""
    from minotaur.render import render_hud
    game, player_id = make_game(), ME
    plain = render_hud(game, player_id).plain
    shown = render_hud(game, player_id, "ВНИМАНИЕ").plain
    assert "ВНИМАНИЕ" in shown
    assert plain.count("\n") == shown.count("\n")


def test_spectator_watches_ally():
    """Выбывший видит карту напарника и пометку «наблюдение»."""
    from minotaur.custom_types import Cell, Player
    from minotaur.render import find_ally, render_spectator
    game, player_id = make_game(), ME
    game.level.players["aaaaaa"] = Player(pos=Cell(1, 1), nick="Боб")
    game.level.players[player_id].is_alive = False
    assert find_ally(game, player_id) == "aaaaaa"
    console = Console(file=io.StringIO(), force_terminal=False, width=100)
    console.print(render_spectator(game, player_id))
    out = console.file.getvalue()
    assert "наблюдение" in out and "Боб" in out
    assert "наблюдаете" not in game.message


def test_spectator_without_ally_falls_back():
    """Если смотреть не на кого, рисуется обычный кадр игрока."""
    from minotaur.render import find_ally, render_spectator
    game, player_id = make_game(), ME
    assert find_ally(game, player_id) is None
    assert render_spectator(game, player_id) is not None
