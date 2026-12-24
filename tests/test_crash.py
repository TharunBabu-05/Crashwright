from __future__ import annotations

from pathlib import Path

import pytest

from crashwright import crash, mapfile, regmap
from crashwright.util import ToolError


@pytest.fixture(scope="module")
def esp_map(fixtures: Path) -> mapfile.MapFile:
    return mapfile.parse((fixtures / "esp32_app.map").read_text())


@pytest.fixture(scope="module")
def stm_map(fixtures: Path) -> mapfile.MapFile:
    return mapfile.parse((fixtures / "stm32f407_app.map").read_text())


# ---------------------------------------------------------------- ESP32 (Xtensa)


def test_xtensa_panic_with_map(fixtures: Path, esp_map: mapfile.MapFile) -> None:
    out = crash.decode_esp_panic((fixtures / "esp32_panic.txt").read_text(), esp_map)
    assert out["arch"] == "xtensa"
    assert out["core"] == 1 and out["reason"] == "LoadProhibited" and out["unhandled"] is True
    assert out["cause"]["name"] == "LoadProhibited" and out["cause"]["exccause"] == "0x0000001c"
    assert out["fault_address"]["address"] == "0x00000010" and out["fault_address"]["null_like"] is True
    assert out["elf_sha256_prefix"] == "5a1f0c9e2b7d4a31"
    f = out["frames"]
    assert [x["symbol"] for x in f] == ["parse_packet", "sensor_read", "app_main"]
    assert f[0]["offset"] == "+0x38" and f[0]["how"] == "function-section"
    # Return addresses: 0x800d008e is a windowed address; the real PC is 0x400d008e.
    assert f[1]["address"] == "0x400d008e" and f[1]["lookup_address"] == "0x400d008d"
    assert f[1]["offset"] == "+0x16"
    assert f[2]["address"] == "0x400d0030" and f[2]["offset"] == "+0x10"
    assert any("NULL pointer" in h and "0x10" in h for h in out["hints"])
    assert out["registers"]["EXCCAUSE"] == "0x0000001c" and out["registers"]["A0"] == "0x800d008e"


def test_xtensa_panic_without_map_still_decodes(fixtures: Path) -> None:
    out = crash.decode_esp_panic((fixtures / "esp32_panic.txt").read_text(), None)
    assert out["cause"]["name"] == "LoadProhibited"
    assert [fr["address"] for fr in out["frames"]] == ["0x400d0140", "0x400d008e", "0x400d0030"]
    assert all("symbol" not in fr for fr in out["frames"])


def test_xtensa_window_bits() -> None:
    assert crash._xtensa_pc(0x800D008E) == 0x400D008E
    assert crash._xtensa_pc(0x400D008E) == 0x400D008E
    assert crash._xtensa_pc(0xC00D008E) == 0x400D008E


def test_corrupted_backtrace_is_flagged() -> None:
    text = (
        "Guru Meditation Error: Core  0 panic'ed (InstrFetchProhibited). Exception was unhandled.\n"
        "Core  0 register dump:\nPC      : 0x00000000  PS      : 0x00060030  A0      : 0x00000000  A1      : 0x3ffb4f40\n"
        "EXCCAUSE: 0x00000014  EXCVADDR: 0x00000000\n\n"
        "Backtrace: 0x00000000:0x3ffb4f40 |<-CORRUPTED\n"
    )
    out = crash.decode_esp_panic(text, None)
    assert out["backtrace_corrupted"] is True
    assert out["cause"]["name"] == "InstrFetchProhibited"
    assert any("CORRUPTED" in n for n in out["notes"])


def test_text_hints() -> None:
    wdt = "Task watchdog got triggered. The following tasks/users did not reset the watchdog in time:\n - IDLE0 (CPU 0)\n"
    out = crash.decode_esp_panic(wdt, None)
    assert out["arch"] is None and any("watchdog" in h.lower() for h in out["hints"])
    assert any("No ESP-IDF register dump" in n for n in out["notes"])
    out = crash.decode_esp_panic("Stack canary watchpoint triggered (uart_task)\nBrownout detector was triggered\n", None)
    assert len(out["hints"]) == 2


def test_not_a_panic_and_size_limit() -> None:
    out = crash.decode_esp_panic("hello world", None)
    assert out["arch"] is None and out["frames"] == []
    with pytest.raises(ToolError):
        crash.decode_esp_panic("x" * (crash.MAX_TEXT + 1), None)


def test_unknown_exccause_does_not_invent_a_meaning() -> None:
    text = "Core  0 register dump:\nPC      : 0x400d0140  EXCCAUSE: 0x000000aa\n"
    out = crash.decode_esp_panic(text, None)
    assert "Not in the table" in out["cause"]["meaning"]


def test_abort_pc_is_resolved(esp_map: mapfile.MapFile) -> None:
    out = crash.decode_esp_panic("abort() was called at PC 0x400d0080 on core 0\n", esp_map)
    assert out["abort_pc"]["symbol"] == "sensor_read"
    assert any("abort()" in h for h in out["hints"])


# ---------------------------------------------------------------- ESP32-C3 (RISC-V)


def test_riscv_panic(fixtures: Path, esp_map: mapfile.MapFile) -> None:
    out = crash.decode_esp_panic((fixtures / "esp32c3_panic.txt").read_text(), esp_map)
    assert out["arch"] == "riscv"
    assert out["cause"]["name"] == "Store/AMO access fault" and out["cause"]["mcause"] == "0x00000007"
    assert out["fault_address"]["address"] == "0x00000004" and out["fault_address"]["null_like"]
    mepc, ra = out["frames"]
    assert (mepc["symbol"], mepc["offset"]) == ("parse_packet", "+0x50")
    assert ra["symbol"] == "sensor_read" and ra["lookup_address"] == "0x400d00a1"
    names = [c["symbol"] for c in out["stack_candidates"]]
    assert "sensor_read" in names and "app_main" in names and "uart_task" in names
    assert any("heuristic" in n for n in out["notes"])


def test_riscv_interrupt_bit_in_mcause() -> None:
    text = "Core  0 register dump:\nMEPC    : 0x42000000  RA      : 0x42000010  MCAUSE  : 0x80000007  MTVAL   : 0x00000000\n"
    out = crash.decode_esp_panic(text, None)
    assert out["cause"]["name"].startswith("Interrupt: ")


# ---------------------------------------------------------------- Cortex-M


def bits(out: dict) -> set[str]:
    return {b["name"] for b in out["cfsr_bits"]}


@pytest.mark.parametrize(
    "cfsr, name",
    [
        (1 << 0, "IACCVIOL"), (1 << 1, "DACCVIOL"), (1 << 3, "MUNSTKERR"), (1 << 4, "MSTKERR"), (1 << 5, "MLSPERR"), (1 << 7, "MMARVALID"),
        (1 << 8, "IBUSERR"), (1 << 9, "PRECISERR"), (1 << 10, "IMPRECISERR"), (1 << 11, "UNSTKERR"), (1 << 12, "STKERR"), (1 << 13, "LSPERR"), (1 << 15, "BFARVALID"),
        (1 << 16, "UNDEFINSTR"), (1 << 17, "INVSTATE"), (1 << 18, "INVPC"), (1 << 19, "NOCP"), (1 << 20, "STKOF"), (1 << 24, "UNALIGNED"), (1 << 25, "DIVBYZERO"),
    ],
)
def test_cfsr_bit_positions(cfsr: int, name: str) -> None:
    """Bit positions from the Armv7-M ARM, section B3.2.15."""
    assert bits(crash.decode_cortexm_fault(cfsr)) == {name}


def test_cfsr_multiple_bits_and_split_fields() -> None:
    out = crash.decode_cortexm_fault(0x00020082)
    assert bits(out) == {"DACCVIOL", "MMARVALID", "INVSTATE"}
    assert out["mmfsr"] == "0x82" and out["bfsr"] == "0x00" and out["ufsr"] == "0x0002"


def test_precise_bus_fault_with_null_bfar(stm_map: mapfile.MapFile) -> None:
    out = crash.decode_cortexm_fault(0x8200, hfsr=0x40000000, bfar=0x4, exc_return=0xFFFFFFFD, pc=0x080003A4 + 0x10, lr=0x08000859, m=stm_map)
    assert bits(out) == {"PRECISERR", "BFARVALID"}
    assert out["hfsr_bits"][0]["name"] == "FORCED"
    assert out["fault_address"]["source"] == "BFAR" and out["fault_address"]["address"] == "0x00000004"
    assert any("NULL pointer" in n for n in out["notes"])
    assert "task" in out["exc_return"]["meaning"].lower() and "PSP" in out["exc_return"]["meaning"]
    assert out["pc"]["symbol"] == "uart_cmd_parse" and out["pc"]["offset"] == "+0x10"
    # LR has the Thumb bit set; it is cleared and looked up one byte earlier.
    assert out["lr"]["address"] == "0x08000858" and out["lr"]["lookup_address"] == "0x08000857"
    assert out["lr"]["symbol"] == "uart_cmd_dispatch"


def test_invalid_address_registers_are_not_trusted() -> None:
    out = crash.decode_cortexm_fault(0x0400, bfar=0x20001000, mmfar=0x1000)
    assert "fault_address" not in out
    assert sum("is clear" in n for n in out["notes"]) == 2
    assert any("IMPRECISERR" in n for n in out["notes"])


def test_no_bits_set_says_so() -> None:
    out = crash.decode_cortexm_fault(0)
    assert out["cfsr_bits"] == [] and any("No fault bits" in n for n in out["notes"])


def test_unknown_cfsr_bits_are_reported() -> None:
    out = crash.decode_cortexm_fault(1 << 30)
    assert out["cfsr_unknown_bits"] == "0x40000000"


def test_exc_return_table() -> None:
    assert "Handler" in crash.decode_cortexm_fault(0, exc_return=0xFFFFFFF1)["exc_return"]["meaning"]
    assert "MSP" in crash.decode_cortexm_fault(0, exc_return=0xFFFFFFF9)["exc_return"]["meaning"]
    assert "FPU" in crash.decode_cortexm_fault(0, exc_return=0xFFFFFFED)["exc_return"]["meaning"]
    assert "Not a standard" in crash.decode_cortexm_fault(0, exc_return=0x12345678)["exc_return"]["meaning"]


def test_cortexm_rejects_values_over_32_bits() -> None:
    with pytest.raises(ToolError):
        crash.decode_cortexm_fault(1 << 32)


# ---------------------------------------------------------------- regmap


def test_register_decode_against_ads1115_reset_value(fixtures: Path) -> None:
    data = regmap.load_regmap((fixtures / "ads1115_regmap.json").read_text())
    out = regmap.decode_register(data, "config", 0x8583)  # the documented reset value
    f = {x["name"]: x for x in out["fields"]}
    assert f["OS"]["decimal"] == 1 and f["MUX"]["meaning"] == "AIN0_AIN1" and f["PGA"]["meaning"] == "FSR_2_048V"
    assert f["MODE"]["meaning"] == "SINGLE_SHOT" and f["DR"]["meaning"] == "SPS_128" and f["COMP_QUE"]["meaning"] == "DISABLE"
    assert f["COMP_QUE"]["bits"] == "[1:0]" and f["OS"]["bits"] == "[15]"
    assert out["undescribed_bits"] == "0x0000" and out["address"] == "0x01"
    assert regmap.decode_register(data, "0x01", 0x8583)["register"] == "CONFIG"  # by address


def test_register_decode_errors(fixtures: Path) -> None:
    data = regmap.load_regmap((fixtures / "ads1115_regmap.json").read_text())
    with pytest.raises(ToolError, match="no register"):
        regmap.decode_register(data, "NOPE", 1)
    with pytest.raises(ToolError, match="does not fit"):
        regmap.decode_register(data, "CONFIG", 0x10000)
    with pytest.raises(ToolError):
        regmap.load_regmap("not json")
    with pytest.raises(ToolError, match="registers"):
        regmap.load_regmap('{"commands": []}')


def test_list_registers(fixtures: Path) -> None:
    data = regmap.load_regmap((fixtures / "ads1115_regmap.json").read_text())
    out = regmap.list_registers(data, 10)
    assert out["device"] == "ADS1115" and [r["name"] for r in out["registers"]] == ["CONVERSION", "CONFIG", "LO_THRESH", "HI_THRESH"]
