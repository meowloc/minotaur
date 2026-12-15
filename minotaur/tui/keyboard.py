"""Клавиатура без буфера строк: нажатия приходят сразу, без Enter.

``readchar`` включает raw-режим только на время чтения, и между чтениями
``select`` не видит клавиш до Enter. Здесь cbreak держится всю сессию.
"""

import codecs
import os
import select
import sys
import time
from collections import deque

SEQUENCES = {
    "\x1b[A": "up", "\x1b[B": "down", "\x1b[C": "right", "\x1b[D": "left",
    "\x1bOA": "up", "\x1bOB": "down", "\x1bOC": "right", "\x1bOD": "left",
}
SINGLE = {"\r": "enter", "\n": "enter", "\x7f": "backspace",
          "\x08": "backspace", "\x1b": "esc", "\t": "tab"}
WINDOWS_ARROWS = {"H": "up", "P": "down", "K": "left", "M": "right"}


def parse_keys(data: str) -> list[str]:
    """Разбирает символы на имена клавиш, как у ``menus.read_key``."""
    keys, i = [], 0
    while i < len(data):
        if data[i] != "\x1b" or i + 1 == len(data):
            keys.append(SINGLE.get(data[i], data[i]))
            i += 1
            continue
        name = next((name for seq, name in SEQUENCES.items()
                     if data.startswith(seq, i)), None)
        if name is not None:
            keys.append(name)
            i += 3
        elif data[i + 1] in "[O":
            # Незнакомая escape-последовательность: пропускаем целиком.
            i += 2
            while i < len(data) and not "@" <= data[i] <= "~":
                i += 1
            i += 1
        else:
            keys.append("esc")
            i += 1
    return keys


class Keyboard:
    """Контекстный менеджер: cbreak на входе, прежний режим на выходе."""

    def __init__(self) -> None:
        """Создаёт клавиатуру; терминал не трогается до ``__enter__``."""
        self._queue: deque[str] = deque()
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._fd: int | None = None
        self._saved = None

    def __enter__(self) -> "Keyboard":
        """Включает cbreak, если ввод идёт из терминала."""
        if os.name != "nt" and sys.stdin.isatty():
            import termios
            import tty
            self._fd = sys.stdin.fileno()
            self._saved = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)
        return self

    def __exit__(self, *exc_info) -> None:
        """Возвращает терминал в прежний режим."""
        if self._saved is not None:
            import termios
            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)
            self._saved = None

    def poll(self, timeout: float = 0.0) -> str | None:
        """Возвращает клавишу или None, ожидая не дольше ``timeout`` с."""
        if not self._queue:
            fill = self._fill_windows if os.name == "nt" else self._fill
            fill(timeout)
        return self._queue.popleft() if self._queue else None

    def read(self) -> str:
        """Ждёт клавишу: замена ``read_key`` для меню."""
        while (pressed := self.poll(1.0)) is None:
            pass
        return pressed

    def clear(self) -> None:
        """Выбрасывает клавиши, нажатые заранее."""
        while self.poll(0) is not None:
            pass

    def _fill(self, timeout: float) -> None:
        """Дочитывает в очередь всё, что уже есть во вводе."""
        fd = sys.stdin.fileno() if self._fd is None else self._fd
        try:
            if not select.select([fd], [], [], timeout)[0]:
                return
        except (OSError, ValueError):
            return
        data = self._decoder.decode(os.read(fd, 1024))
        if not data:
            # Ввод закрыт (бот без терминала): просто ждём, не крутимся.
            time.sleep(timeout)
        if "\x03" in data:
            raise KeyboardInterrupt
        self._queue.extend(parse_keys(data))

    def _fill_windows(self, timeout: float) -> None:
        """Вариант ``_fill`` для консоли Windows."""
        import msvcrt
        deadline = time.monotonic() + timeout
        while not msvcrt.kbhit():
            if time.monotonic() >= deadline:
                return
            time.sleep(0.01)
        while msvcrt.kbhit():
            char = msvcrt.getwch()
            if char == "\x03":
                raise KeyboardInterrupt
            if char in ("\x00", "\xe0"):
                self._queue.append(WINDOWS_ARROWS.get(msvcrt.getwch(), ""))
            else:
                self._queue.extend(parse_keys(char))
