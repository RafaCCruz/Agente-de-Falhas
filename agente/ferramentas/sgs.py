"""Ferramentas baseadas no SGS do Banco Central."""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from ..resiliencia import FalhaAPI, get_json_com_fallback
from .base import Ferramenta, SaidaBase, validar_periodo

URL_SGS = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
# 433 = IPCA variação mensal (% a.m.); 432 = meta Selic (% a.a.)
SERIES = {
    "ipca": {"codigo": 433, "unidade": "% a.m."},
    "selic": {"codigo": 432, "unidade": "% a.a."},
}
MAX_PONTOS = 36  # evita estourar o contexto do modelo


class Ponto(BaseModel):
    data: date
    valor: float


def _fmt(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def buscar_sgs(codigo: int, ini: date, fim: date) -> tuple[list[Ponto], str, str | None]:
    """Consulta o SGS (com retry e fallback de cache). Devolve (pontos, fonte, aviso)."""
    params = {"formato": "json", "dataInicial": _fmt(ini), "dataFinal": _fmt(fim)}
    bruto, fonte, aviso = get_json_com_fallback(URL_SGS.format(codigo=codigo), params, rotulo=f"sgs.{codigo}")
    try:
        pontos = []
        for item in bruto:
            dia, mes, ano = item["data"].split("/")
            pontos.append(Ponto(data=date(int(ano), int(mes), int(dia)), valor=float(item["valor"])))
    except (TypeError, KeyError, ValueError, AttributeError) as exc:
        raise FalhaAPI("malformada", f"resposta do SGS fora do formato esperado: {exc}", recuperavel=False)
    return pontos, fonte, aviso


# ---------------------------------------------------------------- consultar_serie
class ConsultarSerieEntrada(BaseModel):
    serie: Literal["ipca", "selic"] = Field(description="'ipca' (variação mensal) ou 'selic' (meta anual)")
    data_inicial: date = Field(description="Data inicial no formato AAAA-MM-DD")
    data_final: date = Field(description="Data final no formato AAAA-MM-DD")

    @model_validator(mode="after")
    def _periodo(self):
        validar_periodo(self.data_inicial, self.data_final)
        return self


class ConsultarSerieSaida(SaidaBase):
    serie: str
    codigo_sgs: int
    unidade: str
    total_pontos: int
    pontos: list[Ponto] = Field(description=f"Até {MAX_PONTOS} pontos mais recentes")


def consultar_serie(e: ConsultarSerieEntrada) -> ConsultarSerieSaida:
    info = SERIES[e.serie]
    pontos, fonte, aviso = buscar_sgs(info["codigo"], e.data_inicial, e.data_final)
    return ConsultarSerieSaida(
        serie=e.serie, codigo_sgs=info["codigo"], unidade=info["unidade"],
        total_pontos=len(pontos), pontos=pontos[-MAX_PONTOS:], fonte=fonte, aviso=aviso,
    )


# ------------------------------------------------------- corrigir_valor_inflacao
class CorrigirValorEntrada(BaseModel):
    valor: float = Field(gt=0, description="Valor em reais a corrigir")
    data_inicial: date = Field(description="Data do valor original (AAAA-MM-DD)")
    data_final: date = Field(description="Data até a qual corrigir (AAAA-MM-DD)")

    @model_validator(mode="after")
    def _periodo(self):
        validar_periodo(self.data_inicial, self.data_final)
        return self


class CorrigirValorSaida(SaidaBase):
    valor_original: float
    valor_corrigido: float
    inflacao_acumulada_pct: float
    fator: float
    meses_considerados: int
    primeiro_mes: date | None
    ultimo_mes: date | None


def corrigir_valor_inflacao(e: CorrigirValorEntrada) -> CorrigirValorSaida:
    """Corrige pelo IPCA composto dos meses *posteriores* ao mês inicial, até o mês final."""
    ini = date(e.data_inicial.year, e.data_inicial.month, 1)
    fim = date(e.data_final.year, e.data_final.month, 1)
    todos, fonte, aviso = buscar_sgs(SERIES["ipca"]["codigo"], ini, fim)
    pontos = [p for p in todos if ini < p.data <= fim]
    if not pontos and ini < fim:
        raise FalhaAPI("sem_dados", "o SGS não devolveu IPCA para o período", recuperavel=False)
    fator = 1.0
    for p in pontos:
        fator *= 1 + p.valor / 100
    return CorrigirValorSaida(
        valor_original=e.valor, valor_corrigido=round(e.valor * fator, 2),
        inflacao_acumulada_pct=round((fator - 1) * 100, 4), fator=round(fator, 6),
        meses_considerados=len(pontos),
        primeiro_mes=pontos[0].data if pontos else None,
        ultimo_mes=pontos[-1].data if pontos else None,
        fonte=fonte, aviso=aviso,
    )


FERRAMENTAS = [
    Ferramenta(
        "consultar_serie",
        "Consulta séries do Banco Central (SGS): IPCA mensal ou meta Selic, num intervalo de datas.",
        ConsultarSerieEntrada, ConsultarSerieSaida, consultar_serie,
    ),
    Ferramenta(
        "corrigir_valor_inflacao",
        "Corrige um valor em reais pelo IPCA acumulado entre duas datas (meses posteriores ao inicial até o final).",
        CorrigirValorEntrada, CorrigirValorSaida, corrigir_valor_inflacao,
    ),
]
