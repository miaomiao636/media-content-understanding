"""Portable entrypoint preferring this Skill's installed virtual environment."""
import os
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
python = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if not python.exists():
    sys.exit("Skill 环境不存在。请先在 Skill 目录运行 uv sync --python 3.12 --extra all")
raise SystemExit(subprocess.call([str(python), str(root / "scripts/mcu.py"), *sys.argv[1:]], cwd=root))
