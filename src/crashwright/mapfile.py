"""Parser and queries for GNU ld linker map files (``-Wl,-Map=out.map``).

The parser is a line state machine over the ``Linker script and memory map``
part of the file. It keeps output sections, input sections (with the object
file they came from) and the symbol addresses ld prints under them.

What a map file does not contain: symbol sizes and local (static) symbols.
Lookups therefore say how the name was found. A per-function section such as
``.text.foo`` (``-ffunction-sections``) names a function exactly. Without it,
the best available answer is the nearest preceding global symbol, which can be
wrong when a static function sits in between.
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field

from .util import basename

MAX_MAP_BYTES = 48 * 1024 * 1024
MAX_SYMBOLS = 400_000

_HEX = r"0x[0-9a-fA-F]+"
_RE_REGION = re.compile(rf"^(\S+)\s+({_HEX})\s+({_HEX})(?:\s+(\S+))?\s*$")
_RE_OUT = re.compile(rf"^(\S+)\s+({_HEX})\s+({_HEX})(?:\s+load address\s+({_HEX}))?\s*$")
_RE_OUT_NAME = re.compile(r"^(/DISCARD/|\.\S*|[A-Za-z_]\S*)$")
_RE_CONT = re.compile(rf"^\s+({_HEX})\s+({_HEX})(?:\s+(.*?))?\s*$")
_RE_IN = re.compile(rf"^ (\S+)\s+({_HEX})\s+({_HEX})(?:\s+(.*?))?\s*$")
_RE_SYM = re.compile(rf"^\s{{8,}}({_HEX})\s+([A-Za-z_.$][\w.$@<>:~+\-]*)\s*$")
_RE_ASSIGN = re.compile(rf"^\s{{8,}}({_HEX})\s+(?:\[!?provide\]\s+)?(?:PROVIDE(?:_HIDDEN)?\s*\(\s*)?([A-Za-z_.$][\w.$]*)\s*=")

_NONALLOC = re.compile(
    r"^\.(debug|zdebug|comment|stab|line|ARM\.attributes|riscv\.attributes|xtensa\.info|"
    r"gnu\.build|note\.gnu|strtab|symtab|shstrtab|mdebug)"
)
_NOT_SYMBOL = re.compile(r"^(str\d+(\.\d+)?|cst\d+|\d+|literal\d*|rodata|text|data|bss|\w*\.\d+)$")
_SECTION_KIND = re.compile(
    r"^\.(?:text|literal|rodata|data|bss|sbss|sdata|noinit|iram\d*|dram\d*|"
    r"flash\.(?:text|rodata|\w+)|rtc\.\w+|ARM\.(?:extab|exidx)|init_array|fini_array|"
    r"rodata_desc|srodata|tbss|tdata|sdata2|sbss2|eh_frame|gcc_except_table|data_ram|"
    r"[A-Za-z_][\w]*)(?P<rest>[.$].*)$"
)
_QUALIFIER = re.compile(r"^(unlikely|startup|hot|cold|exit)\.")


@dataclass(slots=True)
class Region:
    name: str
    origin: int
    length: int
    attrs: str = ""

    def contains(self, addr: int) -> bool:
        return self.origin <= addr < self.origin + self.length


@dataclass(slots=True)
class OutSection:
    name: str
    addr: int
    size: int
    lma: int | None = None
    alloc: bool = True


@dataclass(slots=True)
class InSection:
    out: str
    name: str
    addr: int
    size: int
    obj: str
    symbols: list[tuple[int, str]] = field(default_factory=list)

    @property
    def end(self) -> int:
        return self.addr + self.size


@dataclass(slots=True)
class Resolved:
    symbol: str
    offset: int
    how: str  # "function-section" | "nearest-symbol" | "section-only"
    section: InSection


def derive_symbol(section_name: str) -> str | None:
    """Name of the function or object a per-symbol input section stands for.

    '.text.foo' -> 'foo', '.text.unlikely.foo' -> 'foo', '.iram1.5.foo' -> 'foo',
    '.text$foo' (PE/COFF) -> 'foo'. Returns None for plain '.text' and for
    merged-constant sections such as '.rodata.str1.1'.
    """
    m = _SECTION_KIND.match(section_name)
    if not m:
        return None
    rest = m.group("rest")[1:]
    for _ in range(3):
        q = _QUALIFIER.match(rest)
        if not q:
            break
        rest = rest[q.end():]
    n = re.match(r"^(\d+)\.(.+)$", rest)
    if n:
        rest = n.group(2)
    if not rest or _NOT_SYMBOL.match(rest):
        return None
    return rest


@dataclass(slots=True)
class MapFile:
    regions: list[Region] = field(default_factory=list)
    out_sections: list[OutSection] = field(default_factory=list)
    in_sections: list[InSection] = field(default_factory=list)
    assigned: dict[str, int] = field(default_factory=dict)  # linker-script symbols (_estack, ...)
    warnings: list[str] = field(default_factory=list)
    n_lines: int = 0
    _starts: list[int] = field(default_factory=list, repr=False)
    _sorted: list[InSection] = field(default_factory=list, repr=False)
    _symbols: dict[str, list[tuple[int, InSection]]] = field(default_factory=dict, repr=False)

    # ---- construction helpers -------------------------------------------------
    def _index(self) -> None:
        secs = [s for s in self.in_sections if s.size > 0]
        secs.sort(key=lambda s: (s.addr, s.size))
        self._sorted = secs
        self._starts = [s.addr for s in secs]
        table: dict[str, list[tuple[int, InSection]]] = {}
        count = 0
        for s in self.in_sections:
            for addr, name in s.symbols:
                table.setdefault(name, []).append((addr, s))
                count += 1
                if count >= MAX_SYMBOLS:
                    self.warnings.append(f"symbol table cut at {MAX_SYMBOLS} entries")
                    break
            if count >= MAX_SYMBOLS:
                break
        self._symbols = table

    # ---- queries --------------------------------------------------------------
    def region_of(self, addr: int) -> Region | None:
        for r in self.regions:
            if r.name != "*default*" and r.contains(addr):
                return r
        return None

    def sections_at(self, addr: int) -> list[InSection]:
        i = bisect.bisect_right(self._starts, addr)
        found = []
        for j in range(i - 1, max(i - 12, -1), -1):
            s = self._sorted[j]
            if s.addr <= addr < s.end:
                found.append(s)
        return found

    def nearest_before(self, addr: int) -> InSection | None:
        i = bisect.bisect_right(self._starts, addr)
        return self._sorted[i - 1] if i else None

    def resolve(self, addr: int) -> Resolved | None:
        found = self.sections_at(addr)
        if not found:
            return None
        sec = found[0]
        derived = derive_symbol(sec.name)
        if derived:
            return Resolved(derived, addr - sec.addr, "function-section", sec)
        before = [(a, n) for a, n in sec.symbols if a <= addr]
        if before:
            a, n = max(before, key=lambda t: t[0])
            return Resolved(n, addr - a, "nearest-symbol", sec)
        return Resolved(sec.name, addr - sec.addr, "section-only", sec)

    def find_symbols(self, query: str, limit: int) -> list[dict]:
        """Case-insensitive substring match over global symbols and per-function section names."""
        q = query.lower()
        out: list[dict] = []
        seen: set[tuple[str, int]] = set()
        for name, entries in self._symbols.items():
            if q in name.lower():
                for addr, sec in entries:
                    if (name, addr) in seen:
                        continue
                    seen.add((name, addr))
                    out.append({"name": name, "address": addr, "section": sec, "kind": "global"})
        for sec in self.in_sections:
            d = derive_symbol(sec.name)
            if d and sec.size > 0 and q in d.lower() and (d, sec.addr) not in seen:
                seen.add((d, sec.addr))
                out.append({"name": d, "address": sec.addr, "section": sec, "kind": "function-section"})
        out.sort(key=lambda e: (e["name"].lower() != q, len(e["name"]), e["address"]))
        return out[:limit]

    def symbol_extent(self, addr: int, sec: InSection, name: str, kind: str) -> int | None:
        """Estimated size of a global symbol: distance to the next symbol or the section end."""
        if kind == "function-section":
            return sec.size
        later = [a for a, _ in sec.symbols if a > addr]
        return (min(later) if later else sec.end) - addr

    def usage(self) -> list[dict]:
        """Bytes used per memory region, counting load addresses (.data) in their flash region."""
        used = {r.name: 0 for r in self.regions if r.name != "*default*"}
        for s in self.out_sections:
            if not s.alloc or s.size == 0 or s.name == "/DISCARD/":
                continue
            target = s.lma if s.lma is not None else s.addr
            r = self.region_of(target)
            if r is not None:
                used[r.name] += s.size
            if s.lma is not None:
                v = self.region_of(s.addr)
                if v is not None:
                    used[v.name] += s.size
        rows = []
        for r in self.regions:
            if r.name == "*default*":
                continue
            u = used[r.name]
            rows.append(
                {
                    "region": r.name,
                    "origin": r.origin,
                    "length": r.length,
                    "used": u,
                    "free": max(r.length - u, 0),
                    "percent": round(100.0 * u / r.length, 2) if r.length else 0.0,
                    "attrs": r.attrs,
                }
            )
        return rows


def group_key(sec: InSection, group_by: str) -> str:
    if group_by == "archive":
        head = sec.obj.split("(", 1)[0]
        return head or "<none>"
    return sec.obj or "<none>"


def parse(text: str) -> MapFile:
    """Parse the text of a GNU ld map file. Unknown lines are skipped, never fatal."""
    m = MapFile()
    state = "pre"  # pre | memcfg | map
    cur_out: OutSection | None = None
    cur_in: InSection | None = None
    pending_out: str | None = None
    pending_in: str | None = None
    skipped = 0

    for raw in text.splitlines():
        m.n_lines += 1
        line = raw.rstrip()
        if state == "pre":
            if line.startswith("Memory Configuration"):
                state = "memcfg"
            elif line.startswith("Linker script and memory map"):
                state = "map"
            continue
        if state == "memcfg":
            if line.startswith("Linker script and memory map"):
                state = "map"
                continue
            if not line or line.startswith("Name "):
                continue
            r = _RE_REGION.match(line)
            if r:
                m.regions.append(Region(r.group(1), int(r.group(2), 16), int(r.group(3), 16), r.group(4) or ""))
            continue

        # ---- state == "map" ----
        if not line:
            pending_out = pending_in = None
            continue
        c0 = line[0]
        if c0 not in " \t":
            pending_in = None
            if line.startswith(("LOAD ", "OUTPUT(", "START GROUP", "END GROUP", "Address of section")):
                cur_out = cur_in = None
                continue
            o = _RE_OUT.match(line)
            if o:
                lma = int(o.group(4), 16) if o.group(4) else None
                cur_out = OutSection(o.group(1), int(o.group(2), 16), int(o.group(3), 16), lma, not _NONALLOC.match(o.group(1)))
                m.out_sections.append(cur_out)
                cur_in = None
                pending_out = None
                continue
            if _RE_OUT_NAME.match(line):
                pending_out = line
                continue
            skipped += 1
            continue
        if pending_out is not None:
            c = _RE_CONT.match(line)
            if c:
                lma_m = re.search(rf"load address\s+({_HEX})", c.group(3) or "")
                cur_out = OutSection(
                    pending_out,
                    int(c.group(1), 16),
                    int(c.group(2), 16),
                    int(lma_m.group(1), 16) if lma_m else None,
                    not _NONALLOC.match(pending_out),
                )
                m.out_sections.append(cur_out)
                cur_in = None
                pending_out = None
                continue
            pending_out = None
        if pending_in is not None:
            c = _RE_CONT.match(line)
            if c and cur_out is not None:
                cur_in = InSection(cur_out.name, pending_in, int(c.group(1), 16), int(c.group(2), 16), basename(c.group(3) or ""))
                m.in_sections.append(cur_in)
                pending_in = None
                continue
            pending_in = None
        # Linker-script assignment such as "PROVIDE (_sbss = .)" or "_estack = ORIGIN(RAM) + LENGTH(RAM)".
        a = _RE_ASSIGN.match(line)
        if a:
            if a.group(2) != ".":
                m.assigned[a.group(2)] = int(a.group(1), 16)
            continue
        if cur_out is None:
            continue
        s = _RE_SYM.match(line)
        if s and cur_in is not None:
            cur_in.symbols.append((int(s.group(1), 16), s.group(2)))
            continue
        i = _RE_IN.match(line)
        if i:
            name = i.group(1)
            if name.startswith("*"):  # "*fill*" padding or a pattern: not a real input section
                cur_in = None
                continue
            cur_in = InSection(cur_out.name, name, int(i.group(2), 16), int(i.group(3), 16), basename(i.group(4) or ""))
            m.in_sections.append(cur_in)
            continue
        single = line.strip()
        if single.startswith(("*", "[", "(", "KEEP", "SORT", "PROVIDE", "FILL", "BYTE", "SHORT", "LONG", "QUAD", "ASSERT")):
            continue  # input-section patterns from the linker script, e.g. "*(.text*)"
        if line.startswith(" ") and not line.startswith("  ") and single and " " not in single:
            pending_in = single
            continue
        skipped += 1

    if state == "pre":
        m.warnings.append("no 'Linker script and memory map' section found; is this a GNU ld map file?")
    elif not m.in_sections:
        m.warnings.append("the map has no input sections; the link may have been empty or the format is not GNU ld")
    if skipped:
        m.warnings.append(f"{skipped} lines had no recognized shape and were skipped")
    m._index()
    return m
