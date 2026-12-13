"""Starts `workers` worker processes for every agent card and keeps them running.

uv run python -m app.agents.supervisor
"""

import argparse
import logging
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import FrameType

from app.agents.cards import load_registry
from app.agents.executors import EXECUTOR_FACTORIES
from app.config import get_settings

log = logging.getLogger("app.supervisor")
RESTART_DELAY_SECONDS = 2.0


@dataclass
class Child:
    card_id: str
    index: int
    process: subprocess.Popen[bytes]


def _spawn(card_id: str, index: int, cards_dir: Path) -> Child:
    cmd = [sys.executable, "-m", "app.agents.worker", "--card", card_id]
    cmd += ["--cards-dir", str(cards_dir)]
    return Child(card_id, index, subprocess.Popen(cmd))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tüm ajan kartları için worker'ları başlatır")
    parser.add_argument("--cards-dir", default=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

    cards_dir = Path(args.cards_dir) if args.cards_dir else get_settings().cards_dir
    registry = load_registry(cards_dir)  # fails fast on a broken card
    children: list[Child] = []
    for card in registry.all():
        if card.runtime not in EXECUTOR_FACTORIES:
            log.warning("%s: '%s' çalışma ortamı henüz yok, atlandı", card.id, card.runtime)
            continue
        for i in range(card.workers):
            children.append(_spawn(card.id, i, cards_dir))
    log.info("%d worker başlatıldı", len(children))

    stopping = False

    def _stop(signum: int, frame: FrameType | None) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    while not stopping:
        for n, child in enumerate(children):
            code = child.process.poll()
            if code is not None and not stopping:
                log.warning(
                    "%s#%d çıktı (kod %s), yeniden başlatılıyor", child.card_id, child.index, code
                )
                time.sleep(RESTART_DELAY_SECONDS)
                children[n] = _spawn(child.card_id, child.index, cards_dir)
        time.sleep(0.5)

    for child in children:
        child.process.terminate()
    for child in children:
        try:
            child.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.process.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
