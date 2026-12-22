# MusicDownloader — Regras do Projeto

## 1. Objetivo e Visão de Evolução

O **MusicDownloader** é um sistema em Python para baixar áudio de vídeos do YouTube e salvá-lo em `.mp3` usando `yt-dlp` e `ffmpeg`.

- **Fase 1 (atual):** Ferramenta de linha de comando (CLI), executada via `uv run musicdownloader <url>`.
- **Fase 2 (futura):** Servidor web local (ex.: FastAPI) rodando na máquina do usuário, reaproveitando o mesmo núcleo de download sem reescrever a lógica principal.

## 2. Modo de Trabalho (Arquitetura Juntos, Execução Autônoma)

1. **Arquitetura colaborativa:** Antes de iniciar uma nova fase ou mudança estrutural, alinhe a arquitetura, os contratos principais e o escopo com o usuário.
2. **Autonomia na implementação:** Uma vez alinhada a arquitetura da etapa, implemente a entrega completa (código, integração, testes e ajustes) de forma autônoma, sem pausar para aprovação a cada arquivo ou micro-passo.
3. **Resumo objetivo:** Ao concluir uma entrega, apresente um resumo direto do que foi construído, das decisões relevantes e de como testar/usar — aprofunde explicações técnicas quando o usuário pedir.
4. **Indique o próximo passo:** Ao finalizar cada marco, sugira a próxima evolução lógica do sistema.
5. **Idioma:** Comunique-se, documente e escreva mensagens voltadas ao usuário em **português**. Mantenha identificadores de código (módulos, classes, funções, variáveis) em **inglês** (padrão do ecossistema Python), salvo se o usuário pedir diferente.

## 3. Arquitetura Obrigatória (Desacoplamento CLI → Servidor Local)

Para que a transição futura para um servidor local seja simples, **separe estritamente o domínio da interface**:

```text
src/musicdownloader/
├── __init__.py          # Ponto de entrada mínimo do pacote
├── cli.py               # Camada fina de CLI (argumentos, exibição, exit codes)
├── core/                # Núcleo independente de interface
│   ├── models.py        # Dataclasses de entrada, progresso e resultado
│   ├── exceptions.py    # Exceções de domínio claras
│   └── downloader.py    # Integração com yt-dlp e ffmpeg
└── web/                 # (Fase 2) Servidor local consumindo core/
tests/                   # Testes unitários espelhando src/musicdownloader/
```

Regras de fronteira:
- Código dentro de `core/` **nunca** deve chamar `print()`, `input()`, `sys.exit()` ou ler `sys.argv`.
- Progresso e status devem ser comunicados via **callbacks tipados** ou objetos de retorno (`dataclass`), permitindo exibir barra/texto na CLI hoje e enviar eventos via HTTP/WebSocket no futuro.
- Toda operação de arquivo deve usar `pathlib.Path` (nunca concatenação manual de caminhos).

## 4. Stack e Comandos do Ambiente

- **Sistema Operacional:** Windows (PowerShell).
- **Python:** `>=3.14` gerenciado exclusivamente com **`uv`**.
- **Dependência de sistema:** `ffmpeg` instalado no `PATH`.

Comandos padrão (nunca use `pip` ou `python` global diretamente):

- Adicionar dependência: `uv add <pacote>` (ou `uv add --dev <pacote>`)
- Executar a CLI: `uv run musicdownloader ...`
- Lint: `uv run ruff check .`
- Formatação: `uv run ruff format .`
- Testes: `uv run pytest`

## 5. Qualidade e Segurança

- Use **type hints** explícitos em todas as funções e métodos.
- Crie exceções de domínio específicas (ex.: `FfmpegNotFoundError`, `InvalidUrlError`, `DownloadError`) em vez de capturar `Exception` genericamente sem contexto.
- Testes unitários **não devem depender de acesso real ao YouTube** — use mocks/fakes para `yt_dlp.YoutubeDL` e `tmp_path` do `pytest` para arquivos temporários.
- Nunca versione arquivos de mídia (`.mp3`, `.mp4`, etc.) nem diretórios de download no Git.
- Após qualquer alteração de código, valide com `uv run ruff check .` e `uv run pytest`.
