import subprocess
import sys
from pathlib import Path


def test_dry_run_echoes_prompt_without_api_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    cli = Path(__file__).resolve().parents[1] / "cli.py"
    prompt = "Reply with exactly: Hello GraphRelay"

    result = subprocess.run(
        [sys.executable, cli, "--dry-run", prompt],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.splitlines()[-1] == prompt
    assert result.stderr == ""
