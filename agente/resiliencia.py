"""HTTP resiliente: timeout, retry com backoff exponencial, classificação de falhas e cache de fallback."""
from __future__ import annotations

import hashlib
import json
import os
import random
import time
from pathlib import Path
from typing import Any

import httpx

from . import log

TIMEOUT_S = 10.0
TENTATIVAS = 3
BACKOFF_BASE_S = 0.5


class FalhaAPI(Exception):
    """Falha ao obter dados externos. `tipo` classifica a causa; `recuperavel` indica se vale tentar de novo."""

    def __init__(self, tipo: str, mensagem: str, recuperavel: bool = True):
        super().__init__(f"{tipo}: {mensagem}")
        self.tipo, self.mensagem, self.recuperavel = tipo, mensagem, recuperavel


def _atraso(tentativa: int, base: float) -> float:
    """Backoff exponencial com jitter pequeno: base * 2^(tentativa-1)."""
    return base * (2 ** (tentativa - 1)) * (1 + random.uniform(0, 0.1))


def requisitar_json(metodo: str, url: str, *, params: dict | None = None, json_corpo: Any = None,
                    headers: dict | None = None, timeout: float = TIMEOUT_S, tentativas: int = TENTATIVAS,
                    backoff_base: float = BACKOFF_BASE_S, rotulo: str = "") -> Any:
    """Faz a requisição e devolve o JSON. Repete em timeout, erro de conexão, 429 e 5xx."""
    ultima: FalhaAPI | None = None
    for n in range(1, tentativas + 1):
        inicio = time.perf_counter()
        try:
            resp = httpx.request(metodo, url, params=params, json=json_corpo, headers=headers, timeout=timeout)
            if resp.status_code == 429 or resp.status_code >= 500:
                raise FalhaAPI(f"http_{resp.status_code}", f"status {resp.status_code}")
            if resp.status_code >= 400:
                raise FalhaAPI(f"http_{resp.status_code}", f"status {resp.status_code}: {resp.text[:200]}", recuperavel=False)
            try:
                dados = resp.json()
            except ValueError as exc:
                raise FalhaAPI("malformada", f"corpo não é JSON válido: {exc}", recuperavel=False)
            log.registrar("http", rotulo=rotulo, url=url, tentativa=n, ok=True, status=resp.status_code,
                          ms=round((time.perf_counter() - inicio) * 1000))
            return dados
        except httpx.TimeoutException:
            ultima = FalhaAPI("timeout", f"sem resposta em {timeout}s")
        except httpx.TransportError as exc:
            ultima = FalhaAPI("conexao", str(exc) or type(exc).__name__)
        except FalhaAPI as exc:
            ultima = exc
        log.registrar("http", rotulo=rotulo, url=url, tentativa=n, ok=False, erro=ultima.tipo,
                      recuperavel=ultima.recuperavel, ms=round((time.perf_counter() - inicio) * 1000))
        if not ultima.recuperavel or n == tentativas:
            break
        time.sleep(_atraso(n, backoff_base))
    raise ultima  # type: ignore[misc]


# ------------------------------------------------------------------ cache de fallback
def _dir_cache() -> Path:
    return Path(os.getenv("CACHE_DIR", "cache"))


def _chave(url: str, params: dict | None) -> Path:
    h = hashlib.sha256(json.dumps([url, params], sort_keys=True, default=str).encode()).hexdigest()[:24]
    return _dir_cache() / f"{h}.json"


def cache_salvar(url: str, params: dict | None, dados: Any) -> None:
    arq = _chave(url, params)
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps({"salvo_em": time.time(), "dados": dados}, ensure_ascii=False), encoding="utf-8")


def cache_ler(url: str, params: dict | None) -> tuple[Any, float] | None:
    arq = _chave(url, params)
    if not arq.exists():
        return None
    try:
        c = json.loads(arq.read_text(encoding="utf-8"))
        return c["dados"], c["salvo_em"]
    except (ValueError, KeyError):
        return None


def get_json_com_fallback(url: str, params: dict | None, rotulo: str, **kw) -> tuple[Any, str, str | None]:
    """Tenta a API; se cair, usa o último resultado em cache. Devolve (dados, fonte, aviso)."""
    try:
        dados = requisitar_json("GET", url, params=params, rotulo=rotulo, **kw)
        cache_salvar(url, params, dados)
        return dados, "api", None
    except FalhaAPI as exc:
        hit = cache_ler(url, params)
        if hit is None:
            raise
        dados, quando = hit
        idade_h = round((time.time() - quando) / 3600, 1)
        aviso = f"API indisponível ({exc.tipo}); usando cache de {idade_h}h atrás"
        log.registrar("fallback_cache", rotulo=rotulo, url=url, causa=exc.tipo, idade_h=idade_h)
        return dados, "cache", aviso
