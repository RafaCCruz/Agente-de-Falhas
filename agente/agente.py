"""Loop do agente: o modelo decide quais ferramentas chamar; o código só executa."""
from __future__ import annotations

import json
import os
import time
from datetime import date

from pydantic import BaseModel, Field, ValidationError

from . import log
from .ferramentas import TODAS
from .ferramentas.base import Ferramenta
from .llm import ClienteLLM
from .resiliencia import FalhaAPI

MAX_PASSOS = int(os.getenv("MAX_PASSOS", "5"))

PROMPT_SISTEMA = (
    "Você é um assistente de indicadores econômicos brasileiros. Use as ferramentas para obter "
    "dados reais (nunca invente números) e responda em português, de forma curta. "
    "Se uma ferramenta devolver 'erro', explique o problema ao usuário e não invente valores; "
    "se o erro for recuperável você pode tentar de novo com outros argumentos. "
    "Se um resultado trouxer 'aviso' ou fonte 'cache', diga ao usuário que o dado pode estar desatualizado. "
    "Hoje é {hoje}."
)


class Chamada(BaseModel):
    ferramenta: str
    argumentos: dict
    ok: bool
    resultado: dict | None = None
    erro: str | None = None
    tipo_erro: str | None = None
    fonte: str | None = None
    aviso: str | None = None
    duracao_ms: int = 0


class RespostaAgente(BaseModel):
    resposta: str
    passos: int
    chamadas: list[Chamada] = Field(default_factory=list)
    limite_atingido: bool = False
    falha_llm: str | None = None


class Agente:
    def __init__(self, llm: ClienteLLM, ferramentas: list[Ferramenta] | None = None,
                 max_passos: int | None = None):
        self.llm = llm
        self.ferramentas = {f.nome: f for f in (ferramentas or TODAS)}
        self.max_passos = max_passos if max_passos is not None else MAX_PASSOS

    def _executar(self, nome: str, argumentos_json: str) -> Chamada:
        ferr = self.ferramentas.get(nome)
        if ferr is None:
            return Chamada(ferramenta=nome, argumentos={}, ok=False, tipo_erro="ferramenta_desconhecida",
                           erro=f"ferramenta desconhecida: {nome}")
        try:
            args = json.loads(argumentos_json or "{}")
            if not isinstance(args, dict):
                raise ValueError("argumentos devem ser um objeto JSON")
        except ValueError as exc:
            return Chamada(ferramenta=nome, argumentos={}, ok=False, tipo_erro="argumentos_invalidos",
                           erro=f"argumentos não são um JSON válido: {exc}")
        try:
            saida = ferr.func(ferr.Entrada(**args))
            return Chamada(ferramenta=nome, argumentos=args, ok=True, resultado=saida.model_dump(mode="json"),
                           fonte=getattr(saida, "fonte", None), aviso=getattr(saida, "aviso", None))
        except ValidationError as exc:
            msgs = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            return Chamada(ferramenta=nome, argumentos=args, ok=False, tipo_erro="argumentos_invalidos",
                           erro=f"argumentos inválidos ({msgs})")
        except FalhaAPI as exc:
            return Chamada(ferramenta=nome, argumentos=args, ok=False, tipo_erro=exc.tipo, erro=exc.mensagem)
        except Exception as exc:  # falha inesperada de ferramenta vira dado, não derruba o loop
            return Chamada(ferramenta=nome, argumentos=args, ok=False, tipo_erro="erro_interno",
                           erro=f"{type(exc).__name__}: {exc}")

    def executar_ferramenta(self, nome: str, argumentos_json: str) -> Chamada:
        inicio = time.perf_counter()
        ch = self._executar(nome, argumentos_json)
        ch.duracao_ms = round((time.perf_counter() - inicio) * 1000)
        log.registrar("ferramenta", ferramenta=ch.ferramenta, argumentos=ch.argumentos, ok=ch.ok,
                      tipo_erro=ch.tipo_erro, erro=ch.erro, fonte=ch.fonte, aviso=ch.aviso, ms=ch.duracao_ms)
        return ch

    def perguntar(self, pergunta: str) -> RespostaAgente:
        mensagens = [
            {"role": "system", "content": PROMPT_SISTEMA.format(hoje=date.today().isoformat())},
            {"role": "user", "content": pergunta},
        ]
        defs = [f.schema_llm() for f in self.ferramentas.values()]
        chamadas: list[Chamada] = []
        resp = self._loop(mensagens, defs, chamadas)
        log.registrar("pergunta", pergunta=pergunta, passos=resp.passos, chamadas=len(chamadas),
                      limite_atingido=resp.limite_atingido, falha_llm=resp.falha_llm)
        return resp

    def _loop(self, mensagens, defs, chamadas) -> RespostaAgente:
        for passo in range(1, self.max_passos + 1):
            try:
                msg = self.llm.completar(mensagens, defs)
            except FalhaAPI as exc:
                return RespostaAgente(
                    resposta="O serviço do modelo de linguagem está indisponível no momento. Tente novamente em instantes.",
                    passos=passo, chamadas=chamadas, falha_llm=exc.tipo)
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                return RespostaAgente(resposta=msg.get("content") or "", passos=passo, chamadas=chamadas)
            mensagens.append({"role": "assistant", "content": msg.get("content"), "tool_calls": tool_calls})
            for tc in tool_calls:
                ch = self.executar_ferramenta(tc["function"]["name"], tc["function"]["arguments"])
                chamadas.append(ch)
                if ch.ok:
                    conteudo = json.dumps(ch.resultado, ensure_ascii=False)
                else:
                    conteudo = json.dumps({"erro": ch.erro, "tipo": ch.tipo_erro}, ensure_ascii=False)
                mensagens.append({"role": "tool", "tool_call_id": tc["id"], "content": conteudo})
        return RespostaAgente(
            resposta="Não consegui concluir dentro do limite de passos.",
            passos=self.max_passos, chamadas=chamadas, limite_atingido=True,
        )
