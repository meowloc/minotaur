<div align="center">

# Minotaur

[![Tests](https://github.com/meowloc/minotaur/actions/workflows/tests.yml/badge.svg)](https://github.com/meowloc/minotaur/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white)
[![License](https://img.shields.io/badge/license-MIT-a3e635)](LICENSE)

**Консольная пошаговая ASCII-игра: найди ключ, доберись до выхода и не попадись монстрам.**

[Правила](#правила) ·
[Запуск](#запуск) ·
[Управление](#управление) ·
[Сетевая игра](minotaur/README_ONLINE.md) ·
[Архитектура](#архитектура) ·
[Разработка](#разработка) ·
[Команда](#команда) ·
[English](README.en.md)

<img src="docs/images/gameplay.gif" alt="Охотник догоняет игрока на четвёртом уровне, игрок доходит до выхода" width="760">

</div>

## Правила

- Семь уровней со случайным лабиринтом. Каждый следующий больше предыдущего.
- На уровне ключ, выход и один или несколько монстров. **Выход открывается
  только после того, как ключ подобран.** Вдвоём ключ достаточно найти одному.
- Игра пошаговая: после вашего хода ходят монстры. Шаг в стену ход не тратит.
- Видна только часть карты вокруг вас. Три режима обзора: свет (видно карту и
  монстров), полутень (только карту) и тень (почти ничего).
- Проигрыш: оказаться с монстром в одной клетке или поменяться с ним клетками
  за ход.
- Очки начисляются за ходы и собранные бонусы.
- Партию можно сохранить в меню паузы и продолжить позже («Продолжить» в
  главном меню). Сохранения работают в одиночной игре.

### Бонусы

| Символ | Бонус | Что делает |
|:------:|-------|------------|
| `*` | Заморозка | Монстры стоят на месте 3 хода |
| `^` | Факел | Увеличивает радиус обзора до конца уровня |
| `?` | Компас | Показывает 8 клеток пути к ключу или выходу |

### Монстры

| Символ | Монстр | Поведение |
|:------:|--------|-----------|
| `H` | **Охотник** | Идёт к игроку по кратчайшему пути (BFS), пока видит его |
| `W` | **Бродяга** | Бродит случайно, а заметив игрока ближе 5 шагов, преследует его |
| `M` | **Минотавр** | Финальный босс 7-го уровня: отмечает область вокруг игрока (`!`), прыгает в неё через стены и отдыхает |

Подробно: [`minotaur/README_MONSTERS.md`](minotaur/README_MONSTERS.md)
([English](minotaur/README_MONSTERS.en.md)).

### Игра по сети

Двое игроков подключаются по TCP к общему серверу. В лобби видно, кто в сети,
есть общий чат и можно начать игру с другим игроком. Ходят по очереди: сначала
первый игрок, затем второй, затем монстры. Уровень пройден, когда хотя бы один
игрок дошёл до выхода с ключом.

## Запуск

Нужны **Python 3.10 или новее** и терминал с UTF-8 и цветом (Linux, macOS,
Windows Terminal). Окно не меньше 80×32 символов: на последнем уровне карта и
строки состояния занимают около 31 строки.

```bash
git clone https://github.com/meowloc/minotaur
cd minotaur
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

В главном меню: «Новая игра», «Продолжить», «Игра по сети», «Справка»,
«Выход».

Одни и те же лабиринты каждый раз: `python main.py --seed 42`. Остальные
параметры запуска (папка сохранений, файл уровня, адрес сервера для игры по
сети) показывает `python main.py --help`.

## Управление

| Клавиша | Действие |
|---------|----------|
| `W` `A` `S` `D` или стрелки | Движение (работает и в русской раскладке) |
| `Пробел` | Пропустить ход |
| `H` | Справка |
| `P` или `Esc` | Пауза |

## Документация

- Справка внутри игры: клавиша `H`, там легенда символов и управление.
- [Техническое задание](https://meowloc.ru/projects/minotaur/spec/) (статья на сайте автора).
- [Документация по модулям](minotaur/README.md) ([по-русски](minotaur/README.ru.md)).

## Архитектура

Верхний слой пользуется нижним, а все слои опираются на общую основу. Кто
за какие модули отвечает, написано в разделе [«Команда»](#команда).

```mermaid
flowchart LR
    UI["<b>ЗАПУСК И ИНТЕРФЕЙС</b><br/>────────────────────<br/>main.py: запуск<br/>menus: меню<br/>render: отрисовка<br/>&nbsp;<br/>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"]:::layer
    LOGIC["<b>ИГРОВАЯ ЛОГИКА</b><br/>────────────────────<br/>game: ходы и очки<br/>savegame: сохранения<br/>online: сервер и чат<br/>&nbsp;<br/>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"]:::layer
    WORLD["<b>МИР И МОНСТРЫ</b><br/>────────────────────<br/>levels: уровни<br/>generator: лабиринт<br/>monsters: монстры<br/>pathfinding: BFS<br/>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"]:::layer
    BASE["<b>ОБЩАЯ ОСНОВА</b><br/>────────────────────<br/>constants<br/>custom_types<br/>exceptions<br/>&nbsp;<br/>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"]:::layer

    UI ==>|использует| LOGIC
    LOGIC ==>|использует| WORLD
    WORLD ==>|опирается на| BASE

    classDef layer fill:#8a93a81f,stroke:#8a93a8,stroke-width:2px
    linkStyle default stroke:#8a93a8,stroke-width:2.5px
```

### Структура проекта

| Путь | Что внутри |
|------|------------|
| `main.py` | Запуск игры: меню и игровой цикл |
| `minotaur/` | Код игры: генерация, уровни, монстры, поиск пути, ход игры, отрисовка, меню |
| `minotaur/README.md` | Оглавление подробной документации по модулям ([по-русски](minotaur/README.ru.md)) |
| `tests/` | Автоматические тесты |
| `docs/repository-guide.md` | Правила работы с git и pull request |

## Разработка

```bash
pip install -r requirements-dev.txt
pytest
flake8 main.py minotaur tests
```

Те же проверки запускает CI на каждом pull request.

### Участие и обратная связь

Проект учебный, поэтому развивать его дальше мы, скорее всего, не будем.
Рекомендуем клонировать репозиторий и вносить в свою копию любые изменения,
какие только захотите. [Issues](https://github.com/meowloc/minotaur/issues) мы,
вероятно, посмотрим, но нечасто.

Правила веток и pull request для команды: [`docs/repository-guide.md`](docs/repository-guide.md).

## Команда

| Участник | Отвечает за |
|----------|-------------|
| [meowloc](https://github.com/meowloc) | Монстры и поиск пути: `monsters`, `pathfinding` |
| [Kolya080808](https://github.com/Kolya080808) | Генерация, уровни, сервер и чат: `generator`, `levels`, `online` |
| [Bolshai-Shishka](https://github.com/Bolshai-Shishka) | Ход игры, бонусы, очки, сохранение: `game`, `savegame` |
| [kirills64173-ai](https://github.com/kirills64173-ai) | Интерфейс и запуск: `render`, `menus`, `main.py` |

## Благодарности

Игра построена на библиотеках [rich](https://github.com/Textualize/rich)
(отрисовка в терминале) и [readchar](https://github.com/magmax/python-readchar)
(ввод с клавиатуры).

## Лицензия

Проект распространяется под лицензией [MIT](LICENSE), © 2026 The Minotaur
Contributors. Код можно свободно использовать, изменять и распространять, в том
числе в коммерческих проектах, при одном условии: сохранить текст лицензии и
уведомление об авторских правах. Программа предоставляется «как есть», без
гарантий, авторы не отвечают за последствия её использования.

Мы придерживаемся принципов открытости и честности. Просим сохранять титры
`CREDITS` (`minotaur/render.py`) в их нынешнем виде, при желании дополняя их
своими именами. Однако мы ничего не запрещаем: вы вправе изменять титры и вносить
в код любые другие правки.

Зависимости (`rich`, `readchar` и другие) имеют собственные лицензии.
