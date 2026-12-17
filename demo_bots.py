"""Показ одной командой: сервер и два бота, игру видно глазами первого.

Запуск: ``python demo_bots.py [--seed 7] [--port 1234]``. Выход — Ctrl+C.
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

from pwnlib.tubes.server import server

from minotaur.online.server import GameServer

FIRST, SECOND = "Сергей Юрьевич", "Аркадий Аркадьевич"
HOST = "127.0.0.1"


def main() -> int:
    """Запускает сервер и второго бота в фоне, первого бота на экране."""
    parser = argparse.ArgumentParser(description="Два бота играют сами")
    parser.add_argument("--port", type=int, default=1234)
    parser.add_argument("--seed", type=int, default=None,
                        help="зерно карты: каждый показ одинаковый")
    args = parser.parse_args()
    game = GameServer()
    try:
        listener = server(args.port, bindaddr=HOST, fam="ipv4",
                          callback=game.serve_client, level="error")
    except (OSError, OverflowError) as error:
        print(f"Не удалось открыть порт {args.port}: {error}")
        return 1
    command = [sys.executable, str(Path(__file__).with_name("main.py")),
               "--server", f"{HOST}:{listener.lport}", "--bot"]
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
             "stderr": subprocess.DEVNULL}
    bots = []
    try:
        first = command + [FIRST]
        if args.seed is not None:
            first += ["--seed", str(args.seed)]
        bots.append(subprocess.Popen(first))
        deadline = time.monotonic() + 15
        while bots[0].poll() is None:
            if len(bots) == 1:
                # Второй бот должен войти в лобби хозяина с заданным зерном.
                with game.lock:
                    created = bool(game.lobbies)
                if created:
                    bots.append(subprocess.Popen(
                        command + [SECOND, "--headless"], **quiet))
                elif time.monotonic() >= deadline:
                    print("Первый бот не создал лобби.")
                    return 1
            elif bots[1].poll() is not None:
                print("Второй бот отключился.")
                return 1
            time.sleep(0.1)
        return bots[0].returncode
    except KeyboardInterrupt:
        return 0
    finally:
        for bot in bots:
            if bot.poll() is None:
                bot.terminate()
        for bot in bots:
            try:
                bot.wait(timeout=5)
            except subprocess.TimeoutExpired:
                bot.kill()
                bot.wait()
        listener.close()


if __name__ == "__main__":
    raise SystemExit(main())
