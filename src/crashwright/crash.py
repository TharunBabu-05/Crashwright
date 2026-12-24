"""Decoders for crash output: ESP-IDF panic dumps and Cortex-M fault registers.

Everything here is table driven and pure. Address-to-symbol resolution uses a
parsed map file when the caller supplies one.
"""
from __future__ import annotations

import re
from typing import Any

from .mapfile import MapFile
from .util import ToolError, clean, hx

# --------------------------------------------------------------------------- shared


def describe_address(m: MapFile | None, addr: int, lookup: int | None = None, width: int = 8) -> dict[str, Any]:
    """Resolve one address. ``lookup`` is used for return addresses (address - 1)."""
    out: dict[str, Any] = {"address": hx(addr, width)}
    if lookup is not None and lookup != addr:
        out["lookup_address"] = hx(lookup, width)
    if m is None:
        return out
    r = m.resolve(lookup if lookup is not None else addr)
    if r is None:
        out["resolved"] = False
        region = m.region_of(addr)
        if region is not None:
            out["region"] = clean(region.name, 40)
        return out
    out["resolved"] = True
    out["symbol"] = clean(r.symbol)
    # For a return address the lookup used address - 1; report the offset of the address itself.
    out["offset"] = f"+0x{r.offset + (addr - lookup if lookup is not None else 0):x}"
    out["how"] = r.how
    out["object"] = clean(r.section.obj)
    out["section"] = clean(r.section.name)
    out["output_section"] = clean(r.section.out, 60)
    region = m.region_of(addr)
    if region is not None:
        out["region"] = clean(region.name, 40)
    return out


# --------------------------------------------------------------------------- ESP-IDF panic

XTENSA_EXCCAUSE: dict[int, tuple[str, str]] = {
    0: ("IllegalInstruction", "Executed bytes that are not an instruction. Typical causes: a corrupted function pointer or return address, a smashed stack, or execution of data."),
    1: ("Syscall", "A SYSCALL instruction was executed."),
    2: ("InstructionFetchError", "The processor could not fetch the instruction at PC."),
    3: ("LoadStoreError", "Byte or halfword access to memory that only allows 32-bit access, for example IRAM."),
    4: ("Level1Interrupt", "Level-1 interrupt."),
    5: ("Alloca", "MOVSP instruction with a register window that needs to be spilled."),
    6: ("IntegerDivideByZero", "Integer division by zero."),
    8: ("Privileged", "Privileged instruction executed at a lower privilege level."),
    9: ("LoadStoreAlignment", "Unaligned load or store."),
    12: ("InstrPIFDataError", "Bus data error on instruction fetch."),
    13: ("LoadStorePIFDataError", "Bus data error on a load or store."),
    14: ("InstrPIFAddrError", "Bus address error on instruction fetch."),
    15: ("LoadStorePIFAddrError", "Bus address error on a load or store."),
    16: ("InstTLBMiss", "Instruction TLB miss."),
    17: ("InstTLBMultiHit", "Instruction TLB multiple hit."),
    18: ("InstFetchPrivilege", "Instruction fetch with insufficient privilege."),
    20: ("InstrFetchProhibited", "Jumped to an address that cannot hold code. Typical causes: a bad function pointer, a NULL callback, or stack corruption."),
    24: ("LoadStoreTLBMiss", "Data TLB miss."),
    25: ("LoadStoreTLBMultiHit", "Data TLB multiple hit."),
    26: ("LoadStorePrivilege", "Load or store with insufficient privilege."),
    28: ("LoadProhibited", "Read from an address that is not mapped. Most often a NULL (or small) pointer."),
    29: ("StoreProhibited", "Write to an address that is not mapped or not writable. Most often a NULL (or small) pointer."),
}

RISCV_MCAUSE: dict[int, tuple[str, str]] = {
    0: ("Instruction address misaligned", "Jump or branch to a misaligned address."),
    1: ("Instruction access fault", "Instruction fetch from an address that cannot be fetched. Often a bad function pointer or return address."),
    2: ("Illegal instruction", "Executed bytes that are not a valid instruction. Often data or a corrupted pointer."),
    3: ("Breakpoint", "EBREAK executed."),
    4: ("Load address misaligned", "Misaligned load."),
    5: ("Load access fault", "Load from an address that is not accessible. Most often a NULL (or small) pointer."),
    6: ("Store/AMO address misaligned", "Misaligned store or atomic."),
    7: ("Store/AMO access fault", "Store to an address that is not accessible or not writable. Most often a NULL (or small) pointer."),
    8: ("Environment call from U-mode", "ECALL from user mode."),
    11: ("Environment call from M-mode", "ECALL from machine mode."),
    12: ("Instruction page fault", "Instruction page fault."),
    13: ("Load page fault", "Load page fault."),
    15: ("Store/AMO page fault", "Store page fault."),
}

# Strings the ESP-IDF panic handler prints, with what each one means.
_TEXT_HINTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"Task watchdog got triggered", re.I), "Task watchdog: a task did not feed the watchdog in time. The listed tasks, or a busy loop, are the lead."),
    (re.compile(r"Interrupt wdt timeout on CPU", re.I), "Interrupt watchdog: interrupts were blocked for too long, usually by a long critical section or a spin loop."),
    (re.compile(r"Stack canary watchpoint triggered", re.I), "FreeRTOS stack overflow: the task named in the message wrote past its stack. Raise its stack size or reduce its stack use."),
    (re.compile(r"Brownout detector was triggered", re.I), "Supply voltage dipped below the brownout threshold. Check the power supply and decoupling before looking at code."),
    (re.compile(r"abort\(\) was called at PC", re.I), "abort() was called, usually by a failed assert or an unhandled error. The PC in that line is where."),
    (re.compile(r"assert failed:", re.I), "An assert() failed. The text after it names the function, file and expression."),
    (re.compile(r"Cache disabled but cached memory region accessed", re.I), "Code ran from flash or read flash-mapped data while the cache was disabled, for example in an ISR not placed in IRAM during a flash write."),
    (re.compile(r"Core\s+\d+ was running in ISR context", re.I), "The crash happened inside an interrupt handler."),
    (re.compile(r"heap corruption detected|CORRUPT HEAP", re.I), "The heap checker found corruption: a buffer overrun or a double free."),
]

_RE_PANIC = re.compile(r"Guru Meditation Error:\s*Core\s+(\d+)\s+panic'ed\s*\(([^)]*)\)\.?\s*(.*)")
_RE_REG = re.compile(r"\b([A-Z][A-Z0-9_]{1,9})\s*:\s*0x([0-9a-fA-F]{1,16})\b")
_RE_BT_LINE = re.compile(r"Backtrace:\s*(.*)")
_RE_BT_PAIR = re.compile(r"0x([0-9a-fA-F]{8}):0x([0-9a-fA-F]{8})")
_RE_ELF_SHA = re.compile(r"ELF file SHA256:\s*([0-9a-fA-F]{6,64})")
_RE_STACK_ROW = re.compile(r"^\s*([0-9a-fA-F]{8}):((?:\s+0x[0-9a-fA-F]{8}){1,8})\s*$", re.M)
_RE_ABORT_PC = re.compile(r"abort\(\) was called at PC 0x([0-9a-fA-F]{8}) on core (\d+)")

MAX_TEXT = 200_000


def _xtensa_pc(v: int) -> int:
    """Xtensa call-window return addresses carry the window size in the top two bits."""
    return (v & 0x3FFFFFFF) | 0x40000000 if v & 0x80000000 else v


def decode_esp_panic(text: str, m: MapFile | None, stack_limit: int = 16) -> dict[str, Any]:
    if len(text) > MAX_TEXT:
        raise ToolError(f"panic text is {len(text)} characters; the limit is {MAX_TEXT}")
    result: dict[str, Any] = {"arch": None, "frames": []}
    notes: list[str] = []

    pm = _RE_PANIC.search(text)
    if pm:
        result["core"] = int(pm.group(1))
        result["reason"] = clean(pm.group(2), 80)
        result["unhandled"] = "unhandled" in pm.group(3).lower()
    ap = _RE_ABORT_PC.search(text)
    if ap:
        result["abort_pc"] = describe_address(m, int(ap.group(1), 16))
    sha = _RE_ELF_SHA.search(text)
    if sha:
        result["elf_sha256_prefix"] = sha.group(1).lower()
        notes.append("Check that the ELF SHA256 matches the build the map file came from. A map from another build gives wrong names.")

    # Registers: only between "register dump:" and the next block.
    reg_text = text
    rd = re.search(r"register dump:?", text, re.I)
    if rd:
        tail = text[rd.end():]
        stop = re.search(r"Backtrace:|Stack memory:|ELF file SHA256", tail)
        reg_text = tail[: stop.start()] if stop else tail
    regs = {k: int(v, 16) for k, v in _RE_REG.findall(reg_text)}
    if regs:
        result["registers"] = {k: hx(v) for k, v in list(regs.items())[:48]}

    if "MEPC" in regs:
        result["arch"] = "riscv"
        mc = regs.get("MCAUSE")
        if mc is not None:
            name, why = RISCV_MCAUSE.get(mc & 0x7FFFFFFF, (f"cause {mc & 0x7FFFFFFF}", "Not in the table of common RISC-V causes."))
            interrupt = bool(mc & 0x80000000)
            result["cause"] = {"mcause": hx(mc), "name": ("Interrupt: " if interrupt else "") + name, "meaning": why}
        result["frames"] = []
        frames: list[dict[str, Any]] = [dict(describe_address(m, regs["MEPC"]), role="MEPC (faulting instruction)")]
        if "RA" in regs:
            frames.append(dict(describe_address(m, regs["RA"], regs["RA"] - 1), role="RA (return address)"))
        result["frames"] = frames
        fault_addr = regs.get("MTVAL")
        if fault_addr is not None:
            result["fault_address"] = _fault_address_info(m, fault_addr)
    elif "PC" in regs or "EXCCAUSE" in regs:
        result["arch"] = "xtensa"
        ec = regs.get("EXCCAUSE")
        if ec is not None:
            name, why = XTENSA_EXCCAUSE.get(ec, (f"EXCCAUSE {ec}", "Not in the table of Xtensa exception causes."))
            result["cause"] = {"exccause": hx(ec), "name": name, "meaning": why}
        if "EXCVADDR" in regs:
            result["fault_address"] = _fault_address_info(m, regs["EXCVADDR"])
        frames = []
        if "PC" in regs:
            frames.append(dict(describe_address(m, _xtensa_pc(regs["PC"])), role="PC (faulting instruction)"))
        bt = _RE_BT_LINE.search(text)
        if bt:
            body = bt.group(1)
            if "CORRUPTED" in body:
                result["backtrace_corrupted"] = True
                notes.append("The backtrace is marked CORRUPTED: the stack was damaged, so frames after the last valid one are unreliable.")
            pairs = _RE_BT_PAIR.findall(body)[:64]
            for i, (pc_s, sp_s) in enumerate(pairs):
                pc = _xtensa_pc(int(pc_s, 16))
                if i == 0 and frames and frames[0]["address"] == hx(pc):
                    continue  # the same instruction as PC
                d = describe_address(m, pc, pc - 1 if i > 0 else None)
                d["sp"] = "0x" + sp_s.lower()
                d["role"] = "backtrace"
                frames.append(d)
        result["frames"] = frames
    else:
        notes.append("No ESP-IDF register dump found. Paste the lines from 'Guru Meditation Error' through 'Backtrace:' or 'Stack memory:'.")

    if m is not None and result["arch"] == "riscv":
        cands = _stack_candidates(text, m, stack_limit)
        if cands:
            result["stack_candidates"] = cands
            notes.append("Stack words that point into code are a heuristic: stale return addresses show up too.")

    hints = [h for pat, h in _TEXT_HINTS if pat.search(text)]
    fa = result.get("fault_address")
    if fa and fa.get("null_like"):
        hints.append(f"The fault address {fa['address']} is below 0x1000, so a NULL pointer plus a field offset of 0x{fa['value']:x} is likely. The offset points at the field being accessed.")
    if hints:
        result["hints"] = hints
    if notes:
        result["notes"] = notes
    return result


def _fault_address_info(m: MapFile | None, v: int) -> dict[str, Any]:
    info: dict[str, Any] = {"address": hx(v), "value": v, "null_like": v < 0x1000}
    if m is not None:
        region = m.region_of(v)
        if region is not None:
            info["region"] = clean(region.name, 40)
    info["value"] = v
    return info


def _stack_candidates(text: str, m: MapFile, limit: int) -> list[dict[str, Any]]:
    sp = text.find("Stack memory:")
    if sp < 0:
        return []
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for row in _RE_STACK_ROW.finditer(text[sp:]):
        base = int(row.group(1), 16)
        for i, w in enumerate(re.findall(r"0x([0-9a-fA-F]{8})", row.group(2))):
            v = int(w, 16)
            if v in seen or v == 0:
                continue
            r = m.resolve(v - 1)
            if r is not None and r.section.out.lower().find("text") >= 0:
                seen.add(v)
                d = describe_address(m, v, v - 1)
                d["stack_address"] = hx(base + 4 * i)
                out.append(d)
                if len(out) >= limit:
                    return out
    return out


# --------------------------------------------------------------------------- Cortex-M

_CFSR_BITS: list[tuple[int, str, str, str]] = [
    (0, "MMFSR", "IACCVIOL", "Instruction access violation: fetch from a region the MPU or the memory map does not allow. Often a bad function pointer."),
    (1, "MMFSR", "DACCVIOL", "Data access violation: load or store the MPU does not allow. MMFAR holds the address when MMARVALID is set."),
    (3, "MMFSR", "MUNSTKERR", "MemManage fault while unstacking on exception return."),
    (4, "MMFSR", "MSTKERR", "MemManage fault while stacking for exception entry. The stack pointer is invalid or the stack overflowed into protected memory."),
    (5, "MMFSR", "MLSPERR", "MemManage fault during lazy FP state preservation."),
    (7, "MMFSR", "MMARVALID", "MMFAR holds a valid fault address."),
    (8, "BFSR", "IBUSERR", "Bus error on instruction fetch. Often a jump to an invalid address."),
    (9, "BFSR", "PRECISERR", "Precise data bus error. BFAR holds the faulting address when BFARVALID is set and the stacked PC is the faulting instruction."),
    (10, "BFSR", "IMPRECISERR", "Imprecise data bus error: a buffered write failed later. The stacked PC may be some instructions after the real cause and there is no fault address."),
    (11, "BFSR", "UNSTKERR", "Bus fault while unstacking on exception return."),
    (12, "BFSR", "STKERR", "Bus fault while stacking for exception entry. The stack pointer is invalid or the stack overflowed."),
    (13, "BFSR", "LSPERR", "Bus fault during lazy FP state preservation."),
    (15, "BFSR", "BFARVALID", "BFAR holds a valid fault address."),
    (16, "UFSR", "UNDEFINSTR", "Undefined instruction. Executing data, a corrupted pointer, or an instruction the core lacks (for example FPU code with no FPU)."),
    (17, "UFSR", "INVSTATE", "Invalid EPSR state. Most often a branch to a function address whose Thumb bit (bit 0) is clear."),
    (18, "UFSR", "INVPC", "Invalid PC load on exception return, usually a corrupted EXC_RETURN or stack frame."),
    (19, "UFSR", "NOCP", "Coprocessor access with no coprocessor. Commonly FPU instructions executed before the FPU was enabled in CPACR."),
    (20, "UFSR", "STKOF", "Stack overflow detected by the stack limit check (Armv8-M)."),
    (24, "UFSR", "UNALIGNED", "Unaligned access with trapping enabled (CCR.UNALIGN_TRP)."),
    (25, "UFSR", "DIVBYZERO", "Integer divide by zero with trapping enabled (CCR.DIV_0_TRP)."),
]

_HFSR_BITS: list[tuple[int, str, str]] = [
    (1, "VECTTBL", "Bus fault while reading the vector table during exception handling."),
    (30, "FORCED", "A configurable fault (MemManage, BusFault or UsageFault) escalated to HardFault. The cause is in CFSR."),
    (31, "DEBUGEVT", "Debug event with the debug system disabled."),
]

_EXC_RETURN: dict[int, str] = {
    0xFFFFFFF1: "Return to Handler mode, MSP, standard frame. The fault happened inside another exception handler.",
    0xFFFFFFF9: "Return to Thread mode, MSP, standard frame. The fault happened in code running on the main stack.",
    0xFFFFFFFD: "Return to Thread mode, PSP, standard frame. The fault happened in a task or thread. The faulting stack is PSP.",
    0xFFFFFFE1: "Return to Handler mode, MSP, extended (FP) frame.",
    0xFFFFFFE9: "Return to Thread mode, MSP, extended (FP) frame.",
    0xFFFFFFED: "Return to Thread mode, PSP, extended (FP) frame. The fault happened in a task that uses the FPU.",
}


def decode_cortexm_fault(
    cfsr: int,
    hfsr: int | None = None,
    mmfar: int | None = None,
    bfar: int | None = None,
    exc_return: int | None = None,
    pc: int | None = None,
    lr: int | None = None,
    m: MapFile | None = None,
) -> dict[str, Any]:
    for name, v in (("cfsr", cfsr), ("hfsr", hfsr), ("mmfar", mmfar), ("bfar", bfar), ("exc_return", exc_return), ("pc", pc), ("lr", lr)):
        if v is not None and v > 0xFFFFFFFF:
            raise ToolError(f"{name} does not fit in 32 bits")
    set_bits = [
        {"bit": b, "register": reg, "name": n, "meaning": why}
        for b, reg, n, why in _CFSR_BITS
        if cfsr >> b & 1
    ]
    out: dict[str, Any] = {
        "cfsr": hx(cfsr),
        "mmfsr": hx(cfsr & 0xFF, 2),
        "bfsr": hx(cfsr >> 8 & 0xFF, 2),
        "ufsr": hx(cfsr >> 16 & 0xFFFF, 4),
        "cfsr_bits": set_bits,
    }
    reserved = cfsr & ~sum(1 << b for b, *_ in _CFSR_BITS)
    if reserved:
        out["cfsr_unknown_bits"] = hx(reserved)
    notes: list[str] = []
    if hfsr is not None:
        out["hfsr"] = hx(hfsr)
        out["hfsr_bits"] = [{"bit": b, "name": n, "meaning": why} for b, n, why in _HFSR_BITS if hfsr >> b & 1]
    mm_valid = bool(cfsr >> 7 & 1)
    bf_valid = bool(cfsr >> 15 & 1)
    if mmfar is not None:
        if mm_valid:
            out["fault_address"] = describe_address(m, mmfar)
            out["fault_address"]["source"] = "MMFAR"
        else:
            notes.append("MMFAR was given but MMARVALID is clear, so MMFAR is not a fault address.")
    if bfar is not None:
        if bf_valid:
            out["fault_address"] = describe_address(m, bfar)
            out["fault_address"]["source"] = "BFAR"
            if bfar < 0x1000:
                notes.append(f"BFAR 0x{bfar:08x} is below 0x1000: a NULL pointer plus a field offset of 0x{bfar:x} is likely.")
        else:
            notes.append("BFAR was given but BFARVALID is clear, so BFAR is not a fault address.")
    if (cfsr >> 10 & 1) and not (cfsr >> 9 & 1):
        notes.append("Only IMPRECISERR is set: there is no reliable fault address or PC. Disable write buffering (ACTLR.DISDEFWBUF) while debugging to make the fault precise.")
    if exc_return is not None:
        out["exc_return"] = {"value": hx(exc_return), "meaning": _EXC_RETURN.get(exc_return, "Not a standard Armv7-M EXC_RETURN value.")}
    if pc is not None:
        out["pc"] = describe_address(m, pc)
    if lr is not None:
        out["lr"] = describe_address(m, lr & ~1, (lr & ~1) - 1 if lr >= 2 else None)
    if not set_bits and not (hfsr or 0):
        notes.append("No fault bits are set in CFSR or HFSR. The registers may have been read after being cleared, or the crash was not a fault.")
    if notes:
        out["notes"] = notes
    return out
