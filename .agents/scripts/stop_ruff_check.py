"""Stop hook: executa ruff check em src/ e tests/ antes de o agente encerrar."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path


def allow_stop() -> None:
    print(json.dumps({"decision": "allow"}))


def main() -> None:
    try:
        raw_input = sys.stdin.read().strip()
        payload = json.loads(raw_input) if raw_input else {}
    except Exception:
        allow_stop()
        return

    if payload.get("terminationReason") != "NO_TOOL_CALL":
        allow_stop()
        return

    if payload.get("continuationActive"):
        allow_stop()
        return

    project_root = Path(__file__).resolve().parents[2]
    targets = [
        str(project_root / name) for name in ("src", "tests") if (project_root / name).exists()
    ]
    if not targets:
        allow_stop()
        return

    venv_ruff = Path(sys.executable).parent / "ruff.exe"
    ruff_bin = str(venv_ruff) if venv_ruff.exists() else shutil.which("ruff")
    if not ruff_bin:
        allow_stop()
        return

    try:
        result = subprocess.run(
            [ruff_bin, "check", *targets],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        allow_stop()
        return

    if result.returncode == 0:
        allow_stop()
        return

    details = (result.stdout or result.stderr).strip()
    if len(details) > 1500:
        details = details[:1500] + "\n... (saída truncada)"

    output = {
        "decision": "continue",
        "reason": (
            "O hook ruff-quality-gate encontrou problemas de lint em src/ ou tests/. "
            f"Corrija-os antes de concluir:\n\n{details}"
        ),
    }
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
