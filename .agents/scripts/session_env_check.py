"""SessionStart hook: verifica se ffmpeg e uv estão disponíveis no ambiente."""

from __future__ import annotations

import json
import shutil
import sys


def main() -> None:
    try:
        # Consome stdin conforme contrato de hooks (pode ser vazio em testes locais)
        _ = sys.stdin.read()
    except Exception:
        pass

    missing: list[str] = []
    if shutil.which("ffmpeg") is None:
        missing.append("ffmpeg (necessário para converter áudio para .mp3)")
    if shutil.which("uv") is None:
        missing.append("uv (gerenciador de ambiente e dependências do projeto)")

    if not missing:
        print(json.dumps({}))
        return

    warning = (
        "AVISO DE AMBIENTE (MusicDownloader): ferramentas ausentes no PATH: "
        + "; ".join(missing)
        + ". Avise o usuário antes de tentar executar downloads ou comandos dependentes."
    )
    output = {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": warning,
                }
            }
        ]
    }
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
