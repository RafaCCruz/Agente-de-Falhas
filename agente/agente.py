"""Loop do agente: o modelo decide quais ferramentas chamar; o código só executa."""
from __future__ import annotations

import json
import os
from datetime import date

from pydantic import BaseModel, Field, ValidationError

from .ferramentas import TODAS
from .ferramentas.base import Ferramenta
from .llm import ClienteLLM

MAX_PASSOS = int(os.getenv("MAX_PASSOS", "5"))

PROMPT_SISTEMA = (
    "Você é um assistente de indicadores econômicos brasileiros. Use as ferramentas para obter "
    "dados reais (nunca invente números) e responda em português, de forma curta. "
    "Se uma ferramenta devolver erro, explique o problema ao usuário em vez de inventar. "
    "Hoje é {hoje}."
)


class Chamada(BaseModel):
    ferramenta: str
    argumentos: dict
    ok: bool
    resultado: dict | None = None
    erro: str | None = None


class RespostaAgente(BaseModel):
    resposta: str
    passos: int
    chamadas: list[Chamada] = Field(default_factory=list)
    limite_atingido: bool = False


class Agente:
    def __init__(self, llm: ClienteLLM, ferramentas: list[Ferramenta] | None = None,
                 max_passos: int | None = None):
        self.llm = llm
        self.ferramentas = {f.nome: f for f in (ferramentas or TODAS)}
        self.max_passos = max_passos if max_passos is not None else MAX_PASSOS

    def executar_ferramenta(self, nome: str, argumentos_json: str) -> Chamada:
        ferr = self.ferramentas.get(nome)
        if ferr is None:
            return Chamada(ferramenta=nome, argumentos={}, ok=False, erro=f"ferramenta desconhecida: {nome}")
        try:
            args = json.loads(argumentos_json or "{}")
        except json.JSONDecodeError as exc:
            return Chamada(ferramenta=nome, argumentos={}, ok=False, erro=f"argumentos não são JSON: {exc}")
        try:
            saida = ferr.func(ferr.Entrada(**args))
            return Chamada(ferramenta=nome, argumentos=args, ok=True, resultado=saida.model_dump(mode="json"))
        except ValidationError as exc:
            return Chamada(ferramenta=nome, argumentos=args, ok=False, erro=f"argumentos inválidos: {exc.errors(include_url=False)}")
        except Exception as exc:  # falha de ferramenta vira dado, não exceção
            return Chamada(ferramenta=nome, argumentos=args, ok=False, erro=f"{type(exc).__name__}: {exc}")

    def perguntar(self, pergunta: str) -> RespostaAgente:
        mensagens = [
            {"role": "system", "content": PROMPT_SISTEMA.format(hoje=date.today().isoformat())},
            {"role": "user", "content": pergunta},
        ]
        defs = [f.schema_llm() for f in self.ferramentas.values()]
        chamadas: list[Chamada] = []
        for passo in range(1, self.max_passos + 1):
            msg = self.llm.completar(mensagens, defs)
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                return RespostaAgente(resposta=msg.get("content") or "", passos=passo, chamadas=chamadas)
            mensagens.append({"role": "assistant", "content": msg.get("content"), "tool_calls": tool_calls})
            for tc in tool_calls:
                ch = self.executar_ferramenta(tc["function"]["name"], tc["function"]["arguments"])
                chamadas.append(ch)
                conteudo = json.dumps(ch.resultado if ch.ok else {"erro": ch.erro}, ensure_ascii=False)
                mensagens.append({"role": "tool", "tool_call_id": tc["id"], "content": conteudo})
        return RespostaAgente(
            resposta="Não consegui concluir dentro do limite de passos.",
            passos=self.max_passos, chamadas=chamadas, limite_atingido=True,
        )
