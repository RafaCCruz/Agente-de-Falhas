"""Contrato comum das ferramentas: entrada e saída sempre Pydantic."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable, Literal, Type

from pydantic import BaseModel

DATA_MINIMA = date(1994, 7, 1)  # início do Plano Real: séries anteriores não fazem sentido aqui


class SaidaBase(BaseModel):
    """Toda saída informa de onde veio o dado e, se houve degradação, o motivo."""
    fonte: Literal["api", "cache"] = "api"
    aviso: str | None = None


def validar_periodo(ini: date, fim: date) -> None:
    if ini > fim:
        raise ValueError("data_inicial deve ser anterior ou igual a data_final")
    if ini < DATA_MINIMA:
        raise ValueError(f"data_inicial não pode ser anterior a {DATA_MINIMA.isoformat()}")
    if fim > date.today():
        raise ValueError("data_final não pode estar no futuro")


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
            "function": {"name": self.nome, "description": self.descricao, "parameters": params},
        }
