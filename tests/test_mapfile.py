from __future__ import annotations

import json
import random
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from crashwright import mapfile
from crashwright.mapfile import derive_symbol


def load(fixtures: Path, name: str) -> mapfile.MapFile:
    return mapfile.parse((fixtures / name).read_text(encoding="utf-8", errors="replace"))


# ---------------------------------------------------------------- derive_symbol


@pytest.mark.parametrize(
    "section, expected",
    [
        (".text.foo", "foo"),
        (".text.unlikely.foo", "foo"),
        (".text.startup.main", "main"),
        (".iram1.5.handler", "handler"),
        (".literal.parse_packet", "parse_packet"),
        (".rodata.cmd_table", "cmd_table"),
        (".data.SystemCoreClock", "SystemCoreClock"),
        (".bss.rx_buf", "rx_buf"),
        (".text$compute", "compute"),
        (".text", None),
        (".data", None),
        (".rodata.str1.1", None),
        (".rodata.str1.4", None),
        (".rodata.cst16", None),
        (".iram1.0", None),
        ("COMMON", None),
        (".isr_vector", None),
    ],
)
def test_derive_symbol(section: str, expected: str | None) -> None:
    assert derive_symbol(section) == expected


# ---------------------------------------------------------------- handwritten STM32 map


def test_stm32_structure(fixtures: Path) -> None:
    m = load(fixtures, "stm32f407_app.map")
    assert [(r.name, r.origin, r.length) for r in m.regions if r.name != "*default*"] == [
        ("RAM", 0x20000000, 0x20000),
        ("FLASH", 0x08000000, 0x100000),
    ]
    outs = {o.name: o for o in m.out_sections}
    assert outs[".text"].addr == 0x08000198 and outs[".text"].size == 0x1188
    assert outs[".data"].lma == 0x0800151C
    assert outs["._user_heap_stack"].addr == 0x20000520  # name alone on a line, values on the next
    assert outs[".comment"].alloc is False and outs[".debug_info"].alloc is False
    assert m.assigned["_estack"] == 0x20020000
    assert m.assigned["_sdata"] == 0x20000000
    assert not m.warnings or all("no recognized shape" in w for w in m.warnings)


def test_stm32_usage_counts_flash_load_address_of_data(fixtures: Path) -> None:
    m = load(fixtures, "stm32f407_app.map")
    use = {r["region"]: r for r in m.usage()}
    # FLASH: .isr_vector 0x198 + .text 0x1188 + .rodata 0x1f4 + .ARM 8 + .data load image 0x14
    assert use["FLASH"]["used"] == 0x198 + 0x1188 + 0x1F4 + 8 + 0x14 == 5424
    # RAM: .data 0x14 + .bss 0x50c + heap/stack 0x600
    assert use["RAM"]["used"] == 0x14 + 0x50C + 0x600 == 2848
    assert use["RAM"]["free"] == 0x20000 - 2848


def test_stm32_function_sections_name_static_functions(fixtures: Path) -> None:
    m = load(fixtures, "stm32f407_app.map")
    r = m.resolve(0x08000978 + 0x10)  # sensor_filter is static: no global symbol exists for it
    assert (r.symbol, r.offset, r.how, r.section.obj) == ("sensor_filter", 0x10, "function-section", "sensor.o")
    r = m.resolve(0x080003A4)
    assert (r.symbol, r.offset) == ("uart_cmd_parse", 0)
    r = m.resolve(0x08000698 - 1)  # last byte of uart_cmd_parse
    assert r.symbol == "uart_cmd_parse"
    r = m.resolve(0x08000698)
    assert r.symbol == "uart_cmd_dispatch"


def test_stm32_archive_member_name_keeps_member_but_not_directory(fixtures: Path) -> None:
    m = load(fixtures, "stm32f407_app.map")
    r = m.resolve(0x08000A68 + 4)
    assert r.symbol == "__aeabi_uldivmod"
    assert r.section.obj == "libgcc.a(_udivmoddi4.o)"


def test_stm32_gaps_and_outside(fixtures: Path) -> None:
    m = load(fixtures, "stm32f407_app.map")
    assert m.resolve(0x080001FA) is None  # *fill* padding after Default_Handler
    assert m.resolve(0x07FFFFFF) is None
    assert m.resolve(0x20000000 + 0x100000) is None
    assert m.region_of(0x20000100).name == "RAM"
    assert m.region_of(0x40000000) is None


def test_stm32_data_symbols_resolve_in_ram(fixtures: Path) -> None:
    m = load(fixtures, "stm32f407_app.map")
    r = m.resolve(0x20000414 + 0x20)
    assert (r.symbol, r.offset) == ("sample_window", 0x20)
    r = m.resolve(0x20000518 + 4)  # COMMON, name carried by the global symbol list
    assert (r.symbol, r.how) == ("g_state", "nearest-symbol")


def test_stm32_constant_pool_has_no_invented_name(fixtures: Path) -> None:
    m = load(fixtures, "stm32f407_app.map")
    r = m.resolve(0x08001320 + 8)
    assert r.how == "section-only" and r.symbol == ".rodata.str1.4"


def test_stm32_find_symbols(fixtures: Path) -> None:
    m = load(fixtures, "stm32f407_app.map")
    names = [e["name"] for e in m.find_symbols("uart_cmd", 10)]
    assert names == ["uart_cmd_parse", "uart_cmd_dispatch"] or set(names) == {"uart_cmd_parse", "uart_cmd_dispatch"}
    e = m.find_symbols("SENSOR_FILTER", 5)[0]  # case-insensitive; static function found through its section
    assert e["kind"] == "function-section" and e["address"] == 0x08000978
    ext = m.symbol_extent(e["address"], e["section"], e["name"], e["kind"])
    assert ext == 0x90
    # Aliases at the same address are all found.
    irq = {e["name"] for e in m.find_symbols("IRQHandler", 10)}
    assert irq == {"RTC_Alarm_IRQHandler", "TIM2_IRQHandler", "USART2_IRQHandler"}


# ---------------------------------------------------------------- handwritten ESP32 map


def test_esp32_whole_object_text_uses_nearest_global_symbol(fixtures: Path) -> None:
    m = load(fixtures, "esp32_app.map")
    r = m.resolve(0x400D0240)
    assert (r.symbol, r.offset, r.how) == ("util_hex_dump", 0x10, "nearest-symbol")
    r = m.resolve(0x400D01FC + 4)
    assert (r.symbol, r.how) == ("util_crc16", "nearest-symbol")


def test_esp32_iram_sections_and_regions(fixtures: Path) -> None:
    m = load(fixtures, "esp32_app.map")
    r = m.resolve(0x40080404 + 0x30)
    assert (r.symbol, r.offset, r.how) == ("vPortExitCritical", 4, "nearest-symbol")
    r = m.resolve(0x40080460 + 8)
    assert r.symbol == "gpio_isr_handler"
    assert m.region_of(0x400D0140).name == "iram0_2_seg"
    use = {u["region"]: u for u in m.usage()}
    assert use["dram0_0_seg"]["used"] == 0x40 + 0x200  # .data VMA + .bss
    assert use["iram0_2_seg"]["used"] >= 0x2D0


# ---------------------------------------------------------------- real gcc output, checked against nm


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_real_gcc_map_matches_nm(fixtures: Path, version: str) -> None:
    m = load(fixtures, f"gcc_{version}.map")
    nm = json.loads((fixtures / f"gcc_{version}.nm.json").read_text())
    assert nm, "fixture has symbols"
    for name, info in nm.items():
        if name in ("helper", "counter"):
            continue
        r = m.resolve(info["address"])
        assert r is not None, name
        assert r.symbol == name and r.offset == 0, (name, r)
        r2 = m.resolve(info["address"] + 2)
        assert r2.symbol == name and r2.offset == 2, (name, r2)


def test_real_gcc_map_find_and_object(fixtures: Path) -> None:
    m = load(fixtures, "gcc_v2.map")
    e = m.find_symbols("checksum", 3)[0]
    assert e["section"].obj.endswith("app.o") or e["section"].obj.endswith("app.o)")
    assert not any("Users" in s.obj or "msys" in s.obj for s in m.in_sections)


def test_live_gcc_build_matches_nm(tmp_path: Path) -> None:
    """Compile a program right now, link it with -Wl,-Map, and compare against nm."""
    gcc, nm = shutil.which("gcc"), shutil.which("nm")
    if not gcc or not nm:
        pytest.skip("gcc and nm are not on PATH")
    src = tmp_path / "t.c"
    src.write_text(
        "int g_table[40] = {1};\n"
        "int alpha(int x) { return x + g_table[x & 31]; }\n"
        "int beta(int x) { return alpha(x) * 3 + alpha(x + 1); }\n"
        "int main(void) { return beta(2) & 1; }\n"
    )
    try:
        subprocess.run([gcc, "-O1", "-ffunction-sections", "-fdata-sections", "-no-pie", str(src), "-o", str(tmp_path / "t"), f"-Wl,-Map={tmp_path / 't.map'}", "-Wl,--gc-sections"], check=True, capture_output=True, cwd=tmp_path)
    except subprocess.CalledProcessError:
        pytest.skip("this gcc cannot link a test program")
    exe = tmp_path / "t.exe" if (tmp_path / "t.exe").exists() else tmp_path / "t"
    out = subprocess.run([nm, str(exe)], capture_output=True, text=True, check=True).stdout
    addrs = {p[2]: int(p[0], 16) for p in (ln.split() for ln in out.splitlines()) if len(p) == 3}
    m = mapfile.parse((tmp_path / "t.map").read_text(errors="replace"))
    for name in ("alpha", "beta", "main", "g_table"):
        r = m.resolve(addrs[name])
        assert r is not None and r.symbol == name, (name, r)


# ---------------------------------------------------------------- robustness


def test_empty_and_garbage_input_do_not_raise() -> None:
    assert mapfile.parse("").in_sections == []
    assert mapfile.parse("hello\nworld\n").warnings
    m = mapfile.parse("Linker script and memory map\n\n.text 0x0 0x10\n")
    assert m.out_sections and m.out_sections[0].size == 0x10


def test_crlf_line_endings(fixtures: Path) -> None:
    text = (fixtures / "stm32f407_app.map").read_text().replace("\n", "\r\n")
    m = mapfile.parse(text)
    assert m.resolve(0x080003A8).symbol == "uart_cmd_parse"


def test_truncated_and_mutated_maps_never_crash(fixtures: Path) -> None:
    base = (fixtures / "stm32f407_app.map").read_text().splitlines()
    rnd = random.Random(7)
    for _ in range(60):
        lines = list(base)
        for _ in range(rnd.randint(1, 12)):
            i = rnd.randrange(len(lines))
            op = rnd.choice(["cut", "drop", "dup", "junk"])
            if op == "cut":
                lines[i] = lines[i][: rnd.randrange(len(lines[i]) + 1)]
            elif op == "drop":
                del lines[i]
                if not lines:
                    break
            elif op == "dup":
                lines.insert(i, lines[i])
            else:
                lines[i] = "".join(rnd.choice("0x 1af_.$()*\t") for _ in range(rnd.randint(0, 60)))
        m = mapfile.parse("\n".join(lines[: rnd.randint(0, len(lines))]))
        m.resolve(0x08000100)
        m.usage()


def test_parse_speed_on_a_large_map() -> None:
    parts = ["Memory Configuration", "", "Name Origin Length Attributes", "FLASH 0x08000000 0x01000000 xr", "", "Linker script and memory map", "", ".text 0x08000000 0x100000"]
    addr = 0x08000000
    for i in range(120_000):
        parts.append(f" .text.fn{i}")
        parts.append(f"                0x{addr:08x}       0x10 obj/file{i % 500}.o")
        parts.append(f"                0x{addr:08x}                fn{i}")
        addr += 0x10
    text = "\n".join(parts)
    t0 = time.perf_counter()
    m = mapfile.parse(text)
    elapsed = time.perf_counter() - t0
    assert len(m.in_sections) == 120_000
    assert elapsed < 10, f"parsing took {elapsed:.1f}s"
    assert m.resolve(0x08000000 + 0x10 * 77_777 + 3).symbol == "fn77777"
