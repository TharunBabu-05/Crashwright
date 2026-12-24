"""Decode a raw register value against a regmap.json (the format Sheet2Silicon writes)."""
from __future__ import annotations

import json
from typing import Any

from .util import ToolError, clean, hx, parse_addr


def load_regmap(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ToolError(f"the regmap is not valid JSON: {e.msg} at line {e.lineno}") from None
    if not isinstance(data, dict) or not isinstance(data.get("registers"), list):
        raise ToolError("the regmap has no 'registers' list. Command-style devices (such as the SSD1306) have no register map to decode.")
    return data


def _num(v: Any) -> int | None:
    try:
        return parse_addr(v, "value")
    except ToolError:
        return None


def list_registers(data: dict[str, Any], limit: int) -> dict[str, Any]:
    rows = []
    for r in data["registers"][:limit]:
        if not isinstance(r, dict):
            continue
        a = _num(r.get("address"))
        rows.append(
            {
                "name": clean(r.get("name", "?"), 60),
                "address": hx(a, 2) if a is not None else None,
                "width_bits": r.get("width_bits"),
                "access": clean(r.get("access", ""), 10),
                "fields": len(r.get("fields") or []),
            }
        )
    dev = data.get("device") if isinstance(data.get("device"), dict) else {}
    return {"device": clean(dev.get("name", "unknown"), 60), "register_count": len(data["registers"]), "registers": rows}


def decode_register(data: dict[str, Any], register: str, value: int) -> dict[str, Any]:
    reg = None
    want = register.strip()
    want_addr = _num(want) if want[:1].isdigit() else None
    for r in data["registers"]:
        if not isinstance(r, dict):
            continue
        if str(r.get("name", "")).lower() == want.lower() or (want_addr is not None and _num(r.get("address")) == want_addr):
            reg = r
            break
    if reg is None:
        names = [clean(r.get("name", "?"), 40) for r in data["registers"][:30] if isinstance(r, dict)]
        raise ToolError(f"no register named or addressed {clean(register, 40)!r}. Known registers: {', '.join(names)}")
    width = reg.get("width_bits")
    if not isinstance(width, int) or not 1 <= width <= 64:
        raise ToolError("the register has no valid width_bits")
    if value >> width:
        raise ToolError(f"value 0x{value:x} does not fit in {width} bits")
    fields_out = []
    covered = 0
    for f in reg.get("fields") or []:
        if not isinstance(f, dict):
            continue
        msb, lsb = f.get("msb"), f.get("lsb")
        if not (isinstance(msb, int) and isinstance(lsb, int) and 0 <= lsb <= msb < width):
            continue
        mask = (1 << (msb - lsb + 1)) - 1
        fv = value >> lsb & mask
        covered |= mask << lsb
        entry: dict[str, Any] = {
            "name": clean(f.get("name", "?"), 60),
            "bits": f"[{msb}:{lsb}]" if msb != lsb else f"[{lsb}]",
            "value": hx(fv, max(1, (msb - lsb + 4) // 4)),
            "decimal": fv,
            "access": clean(f.get("access", ""), 10),
        }
        for v in f.get("values") or []:
            if isinstance(v, dict) and _num(v.get("value")) == fv:
                entry["meaning"] = clean(v.get("name", ""), 60)
                if v.get("description"):
                    entry["description"] = clean(v["description"], 200)
                break
        else:
            if f.get("values"):
                entry["meaning"] = "no listed value matches (reserved or undocumented)"
        fields_out.append(entry)
    return {
        "register": clean(reg.get("name", "?"), 60),
        "address": hx(_num(reg.get("address")), 2),
        "value": hx(value, max(2, width // 4)),
        "width_bits": width,
        "fields": fields_out,
        "undescribed_bits": hx(value & ~covered, max(2, width // 4)),
    }
