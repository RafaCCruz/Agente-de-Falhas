import sys

from .agente import Agente
from .llm import GroqLLM

if __name__ == "__main__":
    r = Agente(GroqLLM()).perguntar(" ".join(sys.argv[1:]) or "Qual foi o IPCA do último mês?")
    print(r.resposta)
    print(f"\n[{r.passos} passo(s), {len(r.chamadas)} chamada(s) de ferramenta]")
