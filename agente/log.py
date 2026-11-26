"""Log estruturado (JSON Lines): um evento por linha."""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

_lock = threading.Lock()


def caminho_log() -> Path:
    return Path(os.getenv("LOG_PATH", "logs/execucoes.jsonl"))


def registrar(evento: str, **campos) -> None:
    linha = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "evento": evento, **campos}
    destino = caminho_log()
    destino.parent.mkdir(parents=True, exist_ok=True)
    with _lock, destino.open("a", encoding="utf-8") as f:
        f.write(json.dumps(linha, ensure_ascii=False, default=str) + "\n")
