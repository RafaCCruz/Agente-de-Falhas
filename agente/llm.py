"""Cliente do LLM (Groq, API compatível com OpenAI)."""
from __future__ import annotations

import os
from typing import Protocol

from dotenv import load_dotenv

from .resiliencia import FalhaAPI, requisitar_json

load_dotenv()
URL_GROQ = "https://api.groq.com/openai/v1/chat/completions"


class ClienteLLM(Protocol):
    def completar(self, mensagens: list[dict], ferramentas: list[dict]) -> dict:
        """Devolve a mensagem do assistente (dict com content e/ou tool_calls). Lança FalhaAPI se cair."""


class GroqLLM:
    def __init__(self, modelo: str | None = None, chave: str | None = None):
        self.modelo = modelo or os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
        self._chave = chave or os.environ["GROQ_API_KEY"]

    def completar(self, mensagens: list[dict], ferramentas: list[dict]) -> dict:
        dados = requisitar_json(
            "POST", URL_GROQ, rotulo="groq", timeout=60.0,
            headers={"Authorization": f"Bearer {self._chave}"},
            json_corpo={"model": self.modelo, "messages": mensagens, "tools": ferramentas,
                        "tool_choice": "auto", "temperature": 0},
        )
        try:
            return dados["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise FalhaAPI("malformada", f"resposta do LLM inesperada: {exc}", recuperavel=False)
