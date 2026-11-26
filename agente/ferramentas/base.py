"""Contrato comum das ferramentas: entrada e saída sempre Pydantic."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Type

from pydantic import BaseModel


@dataclass(frozen=True)
class Ferramenta:
    nome: str
    descricao: str
    Entrada: Type[BaseModel]
    Saida: Type[BaseModel]
    func: Callable[[BaseModel], BaseModel]

    def schema_llm(self) -> dict:
        """Definição no formato de function calling (compatível OpenAI/Groq)."""
        params = self.Entrada.model_json_schema()
        params.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.nome,
                "description": self.descricao,
                "parameters": params,
            },
        }
