import json

import pytest
from pydantic import ValidationError

from agente.agente import Agente
from agente.ferramentas.sgs import (
    ConsultarSerieEntrada, CorrigirValorEntrada, consultar_serie, corrigir_valor_inflacao,
)
from agente.resiliencia import FalhaAPI
from tests.conftest import IPCA, resposta


# ---- consultar_serie
def test_consultar_serie_sucesso(api):
    api(resposta(json=IPCA))
    s = consultar_serie(ConsultarSerieEntrada(serie="ipca", data_inicial="2024-02-01", data_final="2024-04-30"))
    assert s.codigo_sgs == 433 and s.total_pontos == 3 and s.pontos[0].valor == 0.83 and s.fonte == "api"


def test_consultar_serie_falha_argumento_invalido():
    with pytest.raises(ValidationError):
        ConsultarSerieEntrada(serie="dolar", data_inicial="2024-01-01", data_final="2024-02-01")
    with pytest.raises(ValidationError):
        ConsultarSerieEntrada(serie="ipca", data_inicial="2024-05-01", data_final="2024-02-01")


# ---- corrigir_valor_inflacao
def test_corrigir_valor_sucesso(api):
    api(resposta(json=IPCA))
    r = corrigir_valor_inflacao(CorrigirValorEntrada(valor=1000, data_inicial="2024-02-10", data_final="2024-04-20"))
    assert r.valor_corrigido == pytest.approx(1000 * 1.0016 * 1.0038, abs=0.01)  # meses após o inicial
    assert r.meses_considerados == 2


def test_corrigir_valor_falha_api_500(api):
    api(resposta(500))
    with pytest.raises(FalhaAPI) as e:
        corrigir_valor_inflacao(CorrigirValorEntrada(valor=1000, data_inicial="2024-02-01", data_final="2024-04-01"))
    assert e.value.tipo == "http_500"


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
        if isinstance(msg, Exception):
            raise msg
        return msg


def chamar(nome, args, id_="c1"):
    return {"content": None, "tool_calls": [{"id": id_, "type": "function",
            "function": {"name": nome, "arguments": json.dumps(args)}}]}


ARGS = {"serie": "ipca", "data_inicial": "2024-02-01", "data_final": "2024-04-30"}


def test_agente_usa_ferramenta_e_responde(api):
    api(resposta(json=IPCA))
    r = Agente(LLMFalso([chamar("consultar_serie", ARGS), {"content": "IPCA de abril: 0,38%"}])).perguntar("IPCA?")
    assert r.passos == 2 and r.chamadas[0].ok and "0,38" in r.resposta


def test_agente_respeita_max_passos(api):
    api(resposta(json=IPCA))
    r = Agente(LLMFalso([chamar("consultar_serie", ARGS)]), max_passos=3).perguntar("loop")
    assert r.limite_atingido and r.passos == 3 and len(r.chamadas) == 3


def test_agente_argumentos_invalidos_viram_erro_para_o_modelo():
    r = Agente(LLMFalso([chamar("consultar_serie", {"serie": "dolar"}), {"content": "não consegui"}])).perguntar("?")
    assert not r.chamadas[0].ok and r.chamadas[0].tipo_erro == "argumentos_invalidos"
