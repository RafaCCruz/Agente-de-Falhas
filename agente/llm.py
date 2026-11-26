"""Cliente do LLM (Groq, API compatível com OpenAI)."""
from __future__ import annotations

import os
from typing import Protocol

import httpx
from dotenv import load_dotenv

load_dotenv()
URL_GROQ = "https://api.groq.com/openai/v1/chat/completions"


class ClienteLLM(Protocol):
    def completar(self, mensagens: list[dict], ferramentas: list[dict]) -> dict:
        """Devolve a mensagem do assistente (dict com content e/ou tool_calls)."""


class GroqLLM:
    def __init__(self, modelo: str | None = None, chave: str | None = None):
        self.modelo = modelo or os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
        self._chave = chave or os.environ["GROQ_API_KEY"]

    def completar(self, mensagens: list[dict], ferramentas: list[dict]) -> dict:
        resp = httpx.post(
            URL_GROQ,
            headers={"Authorization": f"Bearer {self._chave}"},
            json={
                "model": self.modelo,
                "messages": mensagens,
                "tools": ferramentas,
                "tool_choice": "auto",
                "temperature": 0,
            },
            timeout=60.0,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]
