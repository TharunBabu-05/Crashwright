"""Rebuild the gcc linker-map fixtures.

Compiles tests/fixtures/src/app_v1.c and app_v2.c with the host gcc, writes the
real GNU ld map files and the symbol addresses reported by ``nm`` (the independent
answer the parser is tested against). Machine-specific paths are replaced so the
committed files do not contain a username or install path.

Run from the repository root:  python tools/make_fixtures.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"


def tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        mingw = Path("C:/msys64/mingw64/bin") / (name + ".exe")
        if mingw.exists():
            return str(mingw)
        sys.exit(f"{name} not found on PATH")
    return found


def build(version: str) -> None:
    gcc, nm = tool("gcc"), tool("nm")
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        shutil.copy(FIX / "src" / f"app_{version}.c", td_path / "app.c")
        env = dict(os.environ)
        env["PATH"] = str(Path(gcc).parent) + os.pathsep + env.get("PATH", "")
        flags = ["-Os", "-ffunction-sections", "-fdata-sections"]
        subprocess.run([gcc, *flags, "-c", "app.c", "-o", "app.o"], cwd=td, check=True, env=env)
        subprocess.run([gcc, "-no-pie", "app.o", "-o", "app.elf", "-Wl,-Map=app.map", "-Wl,--gc-sections"], cwd=td, check=True, env=env)
        text = (td_path / "app.map").read_text(encoding="utf-8", errors="replace")
        syms = subprocess.run([nm, "app.elf"], cwd=td, check=True, env=env, capture_output=True, text=True).stdout
    text = sanitize(text)
    (FIX / f"gcc_{version}.map").write_text(text, encoding="utf-8", newline="\n")
    funcs = {}
    for line in syms.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] in ("T", "t", "D", "d", "B", "b", "R", "r"):
            funcs[parts[2]] = {"address": int(parts[0], 16), "type": parts[1]}
    keep = {k: v for k, v in funcs.items() if k in {"main", "compute", "checksum", "table", "bufbss", "crc_lut", "helper", "counter"}}
    (FIX / f"gcc_{version}.nm.json").write_text(json.dumps(keep, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(version, len(text.splitlines()), "lines", sorted(keep))


def sanitize(text: str) -> str:
    # Library paths like C:/msys64/mingw64/bin/../lib/gcc/x86_64-w64-mingw32/16.2.0/../../../../lib/libmingw32.a
    text = re.sub(r"[A-Za-z]:[/\\][^\s()]*?[/\\](lib[\w.+-]*\.a|crt[\w.]*\.o|crtbegin\.o|crtend\.o|default-manifest\.o)", r"<toolchain>/\1", text)
    text = re.sub(r"/usr/lib/[^\s()]*?/([\w.+-]+\.(?:a|o|so[\w.]*))", r"<toolchain>/\1", text)
    text = re.sub(r"[A-Za-z]:[/\\]Users[/\\][^\s]*", "<tmp>/app.o", text)
    text = re.sub(r"/tmp/[^\s()]*?/([\w.-]+\.o)", r"<tmp>/\1", text)
    return text


if __name__ == "__main__":
    for v in ("v1", "v2"):
        build(v)
