# Agente de indicadores econômicos com tratamento de falhas

Agente com function calling (Groq) que consulta séries do Banco Central (SGS) e do IBGE (SIDRA)
e faz cálculos como correção de valores pela inflação. O modelo decide quais ferramentas chamar;
o código valida, executa e trata falhas.

## Uso

```powershell
pip install -r requirements.txt
copy .env.example .env   # preencha GROQ_API_KEY (nunca commite o .env)
python -m pytest
python -m agente "Quanto R$ 1000 de jan/2022 valem hoje?"
```

## Termos de uso das APIs

(preenchido na etapa 3 após verificação)
