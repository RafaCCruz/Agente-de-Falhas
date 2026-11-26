import json

import httpx
import pytest

from agente.agente import Agente
from agente.ferramentas.sgs import ConsultarSerieEntrada, consultar_serie
from agente.llm import GroqLLM
from agente.resiliencia import FalhaAPI, requisitar_json
from tests.conftest import IPCA, resposta
from tests.test_etapa1 import ARGS, LLMFalso, chamar

ENTRADA = ConsultarSerieEntrada(serie="ipca", data_inicial="2024-02-01", data_final="2024-04-30")


def test_retry_com_backoff_exponencial(api, pausas):
    chamadas = api(resposta(503), resposta(500), resposta(json=IPCA))
    assert consultar_serie(ENTRADA).total_pontos == 3
    assert len(chamadas) == 3
    assert len(pausas) == 2 and 0.5 <= pausas[0] < 0.6 and 1.0 <= pausas[1] < 1.2  # 0,5s depois 1,0s


def test_timeout_esgota_tentativas(api, pausas):
    chamadas = api(httpx.ReadTimeout("lento"))
    with pytest.raises(FalhaAPI) as e:
        consultar_serie(ENTRADA)
    assert e.value.tipo == "timeout" and len(chamadas) == 3


def test_erro_de_conexao_e_classificado(api):
    api(httpx.ConnectError("sem rede"))
    with pytest.raises(FalhaAPI) as e:
        consultar_serie(ENTRADA)
    assert e.value.tipo == "conexao"


def test_erro_4xx_nao_repete(api, pausas):
    chamadas = api(resposta(404, texto="não existe"))
    with pytest.raises(FalhaAPI) as e:
        requisitar_json("GET", "https://x")
    assert e.value.tipo == "http_404" and not e.value.recuperavel and len(chamadas) == 1 and not pausas


def test_resposta_malformada_json_invalido(api):
    api(resposta(texto="<html>manutenção</html>"))
    with pytest.raises(FalhaAPI) as e:
        consultar_serie(ENTRADA)
    assert e.value.tipo == "malformada"


def test_resposta_malformada_estrutura_errada(api):
    api(resposta(json=[{"dia": "x"}]))
    with pytest.raises(FalhaAPI) as e:
        consultar_serie(ENTRADA)
    assert e.value.tipo == "malformada"


def test_fallback_usa_cache_quando_api_cai(api):
    api(resposta(json=IPCA))
    assert consultar_serie(ENTRADA).fonte == "api"
    api(resposta(500))
    r = consultar_serie(ENTRADA)
    assert r.fonte == "cache" and "indisponível" in r.aviso and r.total_pontos == 3


def test_sem_cache_o_erro_chega_ao_modelo_de_forma_estruturada(api):
    api(httpx.ReadTimeout("lento"))
    llm = LLMFalso([chamar("consultar_serie", ARGS), {"content": "A API está fora do ar."}])
    r = Agente(llm).perguntar("IPCA?")
    assert not r.chamadas[0].ok and r.chamadas[0].tipo_erro == "timeout" and "fora do ar" in r.resposta


def test_llm_fora_do_ar_nao_derruba_o_agente(api):
    class Caido:
        def completar(self, *a):
            raise FalhaAPI("http_503", "indisponível")
    r = Agente(Caido()).perguntar("oi")
    assert r.falha_llm == "http_503" and "indisponível" in r.resposta


def test_groq_usa_retry(api, pausas):
    chamadas = api(resposta(429), resposta(json={"choices": [{"message": {"content": "oi"}}]}))
    assert GroqLLM(chave="k").completar([], [])["content"] == "oi" and len(chamadas) == 2


def test_log_estruturado_registra_cada_chamada(api, tmp_path):
    api(resposta(500), resposta(json=IPCA))
    Agente(LLMFalso([chamar("consultar_serie", ARGS), {"content": "ok"}])).perguntar("IPCA?")
    eventos = [json.loads(l) for l in (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()]
    tipos = [e["evento"] for e in eventos]
    assert tipos == ["http", "http", "ferramenta", "pergunta"]
    assert eventos[0]["ok"] is False and eventos[1]["ok"] is True
    assert eventos[2]["ferramenta"] == "consultar_serie" and "ms" in eventos[2]


def test_validacao_rejeita_data_futura_e_antiga():
    with pytest.raises(ValueError):
        ConsultarSerieEntrada(serie="ipca", data_inicial="1980-01-01", data_final="2024-01-01")
    with pytest.raises(ValueError):
        ConsultarSerieEntrada(serie="ipca", data_inicial="2024-01-01", data_final="2999-01-01")
