---
name: python-uv-workflow
description: >-
  Use when adding dependencies, running tests, linting, formatting, or
  verifying code changes in this uv-managed Python 3.14 project.
---

# Fluxo de Trabalho Python + `uv`

Este projeto usa **Python 3.14**, **`uv`**, **`ruff`** e **`pytest`** em Windows (PowerShell).

## Comandos do dia a dia

| Ação | Comando |
| :--- | :--- |
| Instalar dependência de produção | `uv add <pacote>` |
| Instalar dependência de dev | `uv add --dev <pacote>` |
| Sincronizar ambiente | `uv sync` |
| Rodar a CLI do projeto | `uv run musicdownloader` |
| Rodar testes | `uv run pytest` |
| Rodar testes com saída detalhada | `uv run pytest -v` |
| Verificar lint | `uv run ruff check .` |
| Corrigir lint automaticamente | `uv run ruff check --fix .` |
| Formatar código | `uv run ruff format .` |

## Rotina de verificação após editar código

Sempre execute esta sequência antes de concluir uma tarefa de código:

1. Formatar e checar lint:
   `uv run ruff format . ; uv run ruff check .`
2. Executar a suíte de testes:
   `uv run pytest`
3. Se alterou a CLI, testar o ponto de entrada:
   `uv run musicdownloader --help`

## Padrão para novos testes

- Espelhe a estrutura de `src/musicdownloader/` dentro de `tests/` (ex.: `src/musicdownloader/core/downloader.py` → `tests/core/test_downloader.py`).
- Use as fixtures nativas `tmp_path` (arquivos temporários) e `monkeypatch` (mocks simples) do `pytest`.
- Mantenha cada teste focado em um comportamento e com nome descritivo (`test_<o_que>_<condicao>_<resultado>`).
