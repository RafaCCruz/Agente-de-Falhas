import json
from datetime import date

import httpx
import pytest
from pydantic import ValidationError

from agente.agente import Agente
from agente.ferramentas import sgs
from agente.ferramentas.sgs import (
    ConsultarSerieEntrada, CorrigirValorEntrada, consultar_serie, corrigir_valor_inflacao,
)

IPCA = [{"data": "01/02/2024", "valor": "0.83"}, {"data": "01/03/2024", "valor": "0.16"},
        {"data": "01/04/2024", "valor": "0.38"}]


@pytest.fixture
def api_ok(monkeypatch):
    def fake_get(url, params=None, timeout=None):
        return httpx.Response(200, json=IPCA, request=httpx.Request("GET", url))
    monkeypatch.setattr(sgs.httpx, "get", fake_get)


@pytest.fixture
def api_500(monkeypatch):
    def fake_get(url, params=None, timeout=None):
        return httpx.Response(500, request=httpx.Request("GET", url))
    monkeypatch.setattr(sgs.httpx, "get", fake_get)


# ---- consultar_serie
def test_consultar_serie_sucesso(api_ok):
    s = consultar_serie(ConsultarSerieEntrada(serie="ipca", data_inicial="2024-02-01", data_final="2024-04-30"))
    assert s.codigo_sgs == 433 and s.total_pontos == 3 and s.pontos[0].valor == 0.83


def test_consultar_serie_falha_argumento_invalido():
    with pytest.raises(ValidationError):
        ConsultarSerieEntrada(serie="dolar", data_inicial="2024-01-01", data_final="2024-02-01")
    with pytest.raises(ValidationError):
        ConsultarSerieEntrada(serie="ipca", data_inicial="2024-05-01", data_final="2024-02-01")


# ---- corrigir_valor_inflacao
def test_corrigir_valor_sucesso(api_ok):
    r = corrigir_valor_inflacao(CorrigirValorEntrada(valor=1000, data_inicial="2024-02-10", data_final="2024-04-20"))
    esperado = 1000 * 1.0016 * 1.0038  # meses após o inicial (mar e abr)
    assert r.valor_corrigido == pytest.approx(esperado, abs=0.01)
    assert r.meses_considerados == 2


def test_corrigir_valor_falha_api_500(api_500):
    with pytest.raises(httpx.HTTPStatusError):
        corrigir_valor_inflacao(CorrigirValorEntrada(valor=1000, data_inicial="2024-02-01", data_final="2024-04-01"))


def test_corrigir_valor_falha_valor_negativo():
    with pytest.raises(ValidationError):
        CorrigirValorEntrada(valor=-5, data_inicial="2024-02-01", data_final="2024-04-01")


# ---- loop do agente (LLM simulado só nos testes; em produção o modelo decide)
class LLMFalso:
    def __init__(self, roteiro):
        self.roteiro, self.i = roteiro, 0

    def completar(self, mensagens, ferramentas):
        msg = self.roteiro[min(self.i, len(self.roteiro) - 1)]
        self.i += 1
        return msg


def chamar(nome, args, id_="c1"):
    return {"content": None, "tool_calls": [{"id": id_, "type": "function",
            "function": {"name": nome, "arguments": json.dumps(args)}}]}


def test_agente_usa_ferramenta_e_responde(api_ok):
    llm = LLMFalso([chamar("consultar_serie", {"serie": "ipca", "data_inicial": "2024-02-01", "data_final": "2024-04-30"}),
                    {"content": "IPCA de abril: 0,38%"}])
    r = Agente(llm).perguntar("IPCA recente?")
    assert r.passos == 2 and r.chamadas[0].ok and "0,38" in r.resposta


def test_agente_respeita_max_passos(api_ok):
    llm = LLMFalso([chamar("consultar_serie", {"serie": "ipca", "data_inicial": "2024-02-01", "data_final": "2024-04-30"})])
    r = Agente(llm, max_passos=3).perguntar("loop infinito")
    assert r.limite_atingido and r.passos == 3 and len(r.chamadas) == 3


def test_agente_argumentos_invalidos_viram_erro_para_o_modelo(api_ok):
    llm = LLMFalso([chamar("consultar_serie", {"serie": "dolar"}), {"content": "não consegui"}])
    r = Agente(llm).perguntar("dólar?")
    assert not r.chamadas[0].ok and "inválidos" in r.chamadas[0].erro
