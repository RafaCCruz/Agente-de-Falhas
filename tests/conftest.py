import httpx
import pytest

from agente import resiliencia

IPCA = [{"data": "01/02/2024", "valor": "0.83"}, {"data": "01/03/2024", "valor": "0.16"},
        {"data": "01/04/2024", "valor": "0.38"}]


@pytest.fixture(autouse=True)
def isolar(monkeypatch, tmp_path):
    """Nenhum teste toca a rede, o cache ou o log reais, nem dorme de verdade."""
    monkeypatch.setenv("LOG_PATH", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    pausas: list[float] = []
    monkeypatch.setattr(resiliencia.time, "sleep", pausas.append)

    def sem_rede(*a, **k):
        raise AssertionError("teste tentou usar a rede real")
    monkeypatch.setattr(resiliencia.httpx, "request", sem_rede)
    return pausas


@pytest.fixture
def pausas(isolar):
    return isolar


def resposta(status=200, json=None, texto=None, url="https://x"):
    req = httpx.Request("GET", url)
    if texto is not None:
        return httpx.Response(status, text=texto, request=req)
    return httpx.Response(status, json=json, request=req)


@pytest.fixture
def api(monkeypatch):
    """Instala um roteiro de respostas/exceções para httpx.request; devolve a lista de chamadas."""
    def instalar(*roteiro):
        chamadas = []

        def fake(metodo, url, **kw):
            chamadas.append((metodo, url, kw))
            item = roteiro[min(len(chamadas) - 1, len(roteiro) - 1)]
            if isinstance(item, Exception):
                raise item
            return item
        monkeypatch.setattr(resiliencia.httpx, "request", fake)
        return chamadas
    return instalar
