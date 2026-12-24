"""Plain-text views of tool results for the command line. The MCP server returns JSON; people read this."""
from __future__ import annotations

import textwrap
from typing import Any

WIDTH = 100


def _wrap(text: str, indent: int, hang: int = 0) -> list[str]:
    pad = " " * indent
    return textwrap.wrap(text, WIDTH, initial_indent=pad, subsequent_indent=pad + " " * hang) or [pad]


def _frame_line(i: int, f: dict[str, Any]) -> str:
    where = f"{f['symbol']}{f['offset']}" if f.get("resolved") else "(no symbol)"
    tail = f"  {f['object']}" if f.get("object") else ""
    region = f"  [{f['region']}]" if f.get("region") else ""
    how = "" if f.get("how", "function-section") == "function-section" else f"  ~{f['how']}"
    return f"  #{i} {f['address']}  {where}{tail}{region}{how}"


def panic(r: dict[str, Any]) -> str:
    if not r.get("arch"):
        out = ["no ESP-IDF register dump found"]
    else:
        arch = {"xtensa": "Xtensa", "riscv": "RISC-V"}[r["arch"]]
        c = r.get("cause", {})
        out = [f"ESP32 ({arch}) core {r.get('core', '?')}: {c.get('name', r.get('reason', 'unknown'))}"]
        if c.get("meaning"):
            out += _wrap(c["meaning"], 2)
        fa = r.get("fault_address")
        if fa:
            note = f"NULL pointer + 0x{fa['value']:x}" if fa["null_like"] else (fa.get("region") or "outside the map's regions")
            out.append(f"  fault address {fa['address']}  ({note})")
        if r.get("elf_sha256_prefix"):
            out.append(f"  ELF SHA256 {r['elf_sha256_prefix']}")
    if r.get("frames"):
        out += ["", "frames"] + [_frame_line(i, f) for i, f in enumerate(r["frames"])]
    if r.get("stack_candidates"):
        out += ["", "stack words that point into code (heuristic)"] + [_frame_line(i, f) for i, f in enumerate(r["stack_candidates"])]
    for key, title in (("hints", "hints"), ("notes", "notes")):
        if r.get(key):
            out += ["", title]
            for h in r[key]:
                out += _wrap("- " + h, 2, 2)
    return "\n".join(out)


def fault(r: dict[str, Any]) -> str:
    out = [f"CFSR {r['cfsr']}   MMFSR {r['mmfsr']}  BFSR {r['bfsr']}  UFSR {r['ufsr']}"]
    for b in r["cfsr_bits"]:
        out.append(f"  {b['register']}.{b['name']}")
        out += _wrap(b["meaning"], 4)
    for b in r.get("hfsr_bits", []):
        out.append(f"  HFSR.{b['name']}")
        out += _wrap(b["meaning"], 4)
    if r.get("fault_address"):
        fa = r["fault_address"]
        out.append(f"fault address {fa['address']} from {fa['source']}")
    if r.get("exc_return"):
        out.append(f"EXC_RETURN {r['exc_return']['value']}")
        out += _wrap(r["exc_return"]["meaning"], 4)
    for key in ("pc", "lr"):
        if r.get(key):
            out.append(_frame_line(0, r[key]).replace("  #0", f"  {key.upper()}"))
    for n in r.get("notes", []):
        out += _wrap("note: " + n, 2, 6)
    return "\n".join(out)


def _delta(n: int) -> str:
    return f"{n:+d}"


def diff(r: dict[str, Any], top: int = 6) -> str:
    out = ["region        before     after     delta   used"]
    if not r["regions"]:
        out = ["(these maps have no MEMORY regions, so there is no per-region total)"]
    for g in r["regions"]:
        out.append(f"{g['region']:<12}{g['before']:>8}{g['after']:>10}{_delta(g['delta']):>10}   {g['percent_after']}%")
    out += ["", "largest changes"]
    for row in r["by_item"]["top"][:top]:
        tag = {"added": " (new)", "removed": " (gone)"}.get(row.get("status", ""), "")
        out.append(f"  {_delta(row['delta']):>7}  {row['name']}{tag}  {row['object']}")
    return "\n".join(out)


def lookup(r: dict[str, Any]) -> str:
    return "\n".join(_frame_line(i, f) for i, f in enumerate(r["results"]))
