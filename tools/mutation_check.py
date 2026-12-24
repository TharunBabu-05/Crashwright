"""Break the code on purpose and confirm the tests notice.

Each mutation edits one line of the source, runs the suite, and restores the
file. A mutation that the tests do not catch ("SURVIVED") means a missing test.

Run from the repository root:  python tools/mutation_check.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "crashwright"

MUTATIONS: list[tuple[str, str, str, str]] = [
    ("auth bypass", "httpapi.py", "if cfg.token is not None:", "if False:"),
    ("origin check off", "httpapi.py", "if origin is not None and origin not in cfg.allowed_origins:", "if False:"),
    ("header mismatch ignored", "httpapi.py", "if hdr_version != body_version:", "if False:"),
    ("Mcp-Name not checked", "httpapi.py", 'if got is None or got != name:', "if False:"),
    ("body size unchecked", "httpapi.py", "if len(body) > MAX_BODY_BYTES:", "if False:"),
    ("LMA not counted in flash", "mapfile.py", "target = s.lma if s.lma is not None else s.addr", "target = s.addr"),
    ("section end off by one", "mapfile.py", "return self.addr + self.size", "return self.addr + self.size + 1"),
    ("symbol picks lowest not nearest", "mapfile.py", "a, n = max(before, key=lambda t: t[0])", "a, n = min(before, key=lambda t: t[0])"),
    ("fill lines become sections", "mapfile.py", 'if name.startswith("*"):  # "*fill*" padding or a pattern: not a real input section', "if False:"),
    ("return address not decremented", "crash.py", "d = describe_address(m, pc, pc - 1 if i > 0 else None)", "d = describe_address(m, pc, None)"),
    ("xtensa window bits kept", "crash.py", "return (v & 0x3FFFFFFF) | 0x40000000 if v & 0x80000000 else v", "return v"),
    ("CFSR UNDEFINSTR bit moved", "crash.py", '(16, "UFSR", "UNDEFINSTR"', '(17, "UFSR", "UNDEFINSTR"'),
    ("BFARVALID ignored", "crash.py", "if bf_valid:", "if True:"),
    ("MMARVALID ignored", "crash.py", "if mm_valid:", "if True:"),
    ("Thumb bit kept in LR", "crash.py", "describe_address(m, lr & ~1, (lr & ~1) - 1 if lr >= 2 else None)", "describe_address(m, lr, lr - 1)"),
    ("artifact name check off", "store.py", 'if not _NAME.fullmatch(name) or ".." in name.split("/") or "//" in name or name.endswith("/"):', "if False:"),
    ("sandbox check off", "store.py", "if p != self.root and self.root not in p.parents:", "if False:"),
    ("symlink escape allowed in list", "store.py", "if self.root not in rp.parents:", "if False:"),
    ("control characters kept", "util.py", 's = _CONTROL.sub("?", s)', "pass"),
    ("string cut removed", "util.py", "if len(s) > limit:", "if False:"),
    ("unknown argument allowed", "tools.py", 'if schema.get("additionalProperties") is False:', "if False:"),
    ("output bound removed", "tools.py", "while len(dumps(obj)) > limit:", "while False:"),
    ("diff sign flipped", "tools.py", '"delta": after - before, **({"status"', '"delta": before - after, **({"status"'),
    ("tool errors become protocol errors", "protocol.py", "except ToolError as e:\n            ok = False", "except ZeroDivisionError as e:\n            ok = False"),
    ("unknown tool allowed through", "protocol.py", "if name not in BY_NAME:", "if False:"),
    ("stateless version accepted blindly", "protocol.py", "if version not in MODERN_VERSIONS:", "if False:"),
    ("lambda runs open without token", "lambda_handler.py", "if token is None:\n        return {\"statusCode\": 503", "if False:\n        return {\"statusCode\": 503"),
    ("short token accepted", "lambda_handler.py", "if len(value) < 16:", "if False:"),
    ("regmap field mask off by one", "regmap.py", "mask = (1 << (msb - lsb + 1)) - 1", "mask = (1 << (msb - lsb)) - 1"),
]


def run_tests() -> bool:
    r = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider"], capture_output=True, text=True)
    return r.returncode == 0


def main() -> int:
    survived = []
    for label, fname, old, new in MUTATIONS:
        path = SRC / fname
        original = path.read_text(encoding="utf-8")
        if original.count(old) != 1:
            print(f"SKIPPED  {label}: pattern found {original.count(old)} times in {fname}")
            survived.append(label + " (pattern)")
            continue
        try:
            path.write_text(original.replace(old, new), encoding="utf-8", newline="\n")
            ok = run_tests()
        finally:
            path.write_text(original, encoding="utf-8", newline="\n")
        print(("SURVIVED " if ok else "killed   ") + label)
        if ok:
            survived.append(label)
    print(f"\n{len(MUTATIONS) - len(survived)} of {len(MUTATIONS)} mutations caught")
    return 1 if survived else 0


if __name__ == "__main__":
    raise SystemExit(main())
