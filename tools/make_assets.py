"""Regenerate the README images in assets/.

  python tools/make_assets.py            all SVGs and demo.gif
  python tools/make_assets.py --no-gif   SVGs only

The hero card shows the real output of the panic decoder on tests/fixtures/esp32_panic.txt, and
demo.gif is rendered from the real output of the commands it shows. The GIF needs Pillow and the
package installed (pip install -e . pillow mcp).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ART = ROOT / "examples" / "artifacts"
sys.path.insert(0, str(ROOT / "src"))

from crashwright import mapfile  # noqa: E402
from crashwright.crash import decode_esp_panic  # noqa: E402

MONO = "Consolas, 'SFMono-Regular', Menlo, 'DejaVu Sans Mono', monospace"
SANS = "'Segoe UI', Ubuntu, 'Helvetica Neue', Arial, sans-serif"
GRADIENT = """
    <linearGradient id="flow" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="700" y2="0" spreadMethod="reflect">
      <stop offset="0" stop-color="#a78bfa"/>
      <stop offset="0.5" stop-color="#22d3ee"/>
      <stop offset="1" stop-color="#ff9900"/>
      <animateTransform attributeName="gradientTransform" type="translate" from="0 0" to="1400 0" dur="9s" repeatCount="indefinite"/>
    </linearGradient>"""


def decoded_frames() -> list[dict]:
    m = mapfile.parse((ART / "esp32_app.map").read_text())
    return decode_esp_panic((ART / "esp32_panic.txt").read_text(), m)["frames"]


def hero_svg() -> str:
    frames = decoded_frames()
    rows = "".join(
        f'<text x="{x0}" y="{y}" font-family="{MONO}" font-size="12.5" font-weight="700" fill="#e6edf3">{escape(f["symbol"] + f["offset"])}</text>'
        f'<text x="{x0 + 178}" y="{y}" font-family="{MONO}" font-size="11.5" fill="#8b949e">{escape(f["object"].split("(")[-1].rstrip(")"))}</text>'
        for f, x0, y in ((fr, 834, 292 + 24 * i) for i, fr in enumerate(frames[:3]))
    )
    src = [
        ("Guru Meditation Error: Core  1", "#ff7b72"),
        ("panic'ed (LoadProhibited)", "#ff7b72"),
        ("EXCCAUSE: 0x0000001c", "#8b949e"),
        ("EXCVADDR: 0x00000010", "#ffb347"),
        ("Backtrace: 0x400d0140:0x3ffb4f40", "#c9d1d9"),
        ("           0x800d008e:0x3ffb4f60", "#c9d1d9"),
        ("           0x800d0030:0x3ffb4f90", "#c9d1d9"),
    ]
    left = "".join(f'<text x="{76 + 6.9 * (len(t) - len(t.lstrip()))}" y="{282 + 16.5 * i}" font-family="{MONO}" font-size="11.5" fill="{c}">{escape(t.lstrip())}</text>' for i, (t, c) in enumerate(src))
    path_a = "M390 310C430 310 450 310 492 310"
    path_b = "M708 310C750 310 770 310 804 310"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" xml:space="preserve" width="1200" height="420" viewBox="0 0 1200 420" role="img" aria-labelledby="title desc">
  <title id="title">Crashwright</title>
  <desc id="desc">A raw ESP32 panic dump goes into the Crashwright MCP server together with a linker map and comes out as function names with offsets</desc>
  <defs>{GRADIENT}
    <clipPath id="card"><rect width="1200" height="420" rx="28"/></clipPath>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#090d1c"/><stop offset="1" stop-color="#10172f"/></linearGradient>
    <pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" stroke="#ffffff" stroke-opacity="0.045"/></pattern>
    <radialGradient id="glowP"><stop offset="0" stop-color="#7c3aed" stop-opacity="0.5"/><stop offset="1" stop-color="#7c3aed" stop-opacity="0"/></radialGradient>
    <radialGradient id="glowC"><stop offset="0" stop-color="#06b6d4" stop-opacity="0.35"/><stop offset="1" stop-color="#06b6d4" stop-opacity="0"/></radialGradient>
    <radialGradient id="glowO"><stop offset="0" stop-color="#ff9900" stop-opacity="0.32"/><stop offset="1" stop-color="#ff9900" stop-opacity="0"/></radialGradient>
  </defs>
  <g clip-path="url(#card)">
    <rect width="1200" height="420" fill="url(#bg)"/><rect width="1200" height="420" fill="url(#grid)"/>
    <circle cx="180" cy="60" r="250" fill="url(#glowP)"><animate attributeName="cx" values="180;320;180" dur="14s" repeatCount="indefinite"/></circle>
    <circle cx="620" cy="440" r="240" fill="url(#glowC)"><animate attributeName="cy" values="440;380;440" dur="11s" repeatCount="indefinite"/></circle>
    <circle cx="1050" cy="70" r="230" fill="url(#glowO)"><animate attributeName="cx" values="1050;930;1050" dur="16s" repeatCount="indefinite"/></circle>
    <rect width="1200" height="5" fill="url(#flow)"/>

    <text x="600" y="108" text-anchor="middle" font-family="{SANS}" font-size="88" font-weight="800" letter-spacing="-1" fill="url(#flow)">Crashwright</text>
    <text x="600" y="156" text-anchor="middle" font-family="{SANS}" font-size="26" font-weight="600" fill="#e6edf3">An MCP server that turns a crash dump and a linker map into function names.</text>
    <text x="600" y="190" text-anchor="middle" font-family="{SANS}" font-size="14" font-weight="600" letter-spacing="3" fill="#8b949e">MCP  ·  KIRO  ·  AWS LAMBDA  ·  AMAZON S3  ·  CLOUDWATCH</text>

    <!-- raw dump -->
    <g>
      <rect x="56" y="232" width="334" height="156" rx="14" fill="#0d1117" stroke="#30363d" stroke-width="1.4"/>
      <circle cx="76" cy="250" r="5" fill="#f85149"><animate attributeName="opacity" values="1;0.3;1" dur="1.4s" repeatCount="indefinite"/></circle>
      <text x="90" y="254" font-family="{SANS}" font-size="11.5" font-weight="700" fill="#8b949e" letter-spacing="1.2">SERIAL CONSOLE</text>
      {left}
    </g>

    <!-- server -->
    <g>
      <rect x="492" y="246" width="216" height="128" rx="18" fill="#161b22" stroke="url(#flow)" stroke-width="2.4"/>
      <text x="600" y="290" text-anchor="middle" font-family="{SANS}" font-size="22" font-weight="800" fill="#e6edf3">crashwright</text>
      <text x="600" y="314" text-anchor="middle" font-family="{SANS}" font-size="12.5" fill="#8b949e">8 read-only MCP tools</text>
      <rect x="520" y="332" width="160" height="26" rx="13" fill="#0d1117" stroke="#30363d"/>
      <text x="600" y="349" text-anchor="middle" font-family="{MONO}" font-size="11.5" fill="#ffb347">app.map</text>
    </g>

    <!-- answer -->
    <g>
      <rect x="804" y="232" width="340" height="156" rx="14" fill="#0d1117" stroke="#3fb950" stroke-opacity="0.7" stroke-width="1.4"/>
      <circle cx="824" cy="250" r="5" fill="#3fb950"/>
      <text x="838" y="254" font-family="{SANS}" font-size="11.5" font-weight="700" fill="#8b949e" letter-spacing="1.2">DECODED</text>
      <text x="830" y="276" font-family="{SANS}" font-size="12" fill="#c9d1d9">LoadProhibited, NULL pointer + 0x10</text>
      {rows.replace('x="834"', 'x="830"').replace('x="1012"', 'x="1008"')}
      <text x="830" y="368" font-family="{MONO}" font-size="11" fill="#6e7681">libmain.a objects, resolved by section name</text>
    </g>

    <path d="{path_a}" fill="none" stroke="#30363d" stroke-width="1.8" stroke-dasharray="4 6"/>
    <path d="{path_b}" fill="none" stroke="#30363d" stroke-width="1.8" stroke-dasharray="4 6"/>
    <circle r="5" fill="#22d3ee"><animateMotion dur="1.8s" repeatCount="indefinite" path="{path_a}"/></circle>
    <circle r="5" fill="#a78bfa"><animateMotion dur="1.8s" begin="0.9s" repeatCount="indefinite" path="{path_a}"/></circle>
    <circle r="5" fill="#ff9900"><animateMotion dur="1.4s" repeatCount="indefinite" path="{path_b}"/></circle>
    <circle r="5" fill="#22d3ee"><animateMotion dur="1.4s" begin="0.7s" repeatCount="indefinite" path="{path_b}"/></circle>
  </g>
</svg>
"""


def divider_svg() -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="40" viewBox="0 0 1200 40" role="presentation" aria-hidden="true">
  <defs>{GRADIENT}
    <linearGradient id="fade" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset="0.12" stop-color="#fff" stop-opacity="1"/>
      <stop offset="0.88" stop-color="#fff" stop-opacity="1"/><stop offset="1" stop-color="#fff" stop-opacity="0"/>
    </linearGradient>
    <mask id="edges"><rect width="1200" height="40" fill="url(#fade)"/></mask>
  </defs>
  <g mask="url(#edges)">
    <path d="M0 20H1200" fill="none" stroke="#30363d" stroke-width="2"/>
    <path d="M0 20H1200" fill="none" stroke="url(#flow)" stroke-width="2" stroke-dasharray="2 14" stroke-linecap="round">
      <animate attributeName="stroke-dashoffset" from="0" to="-32" dur="1.6s" repeatCount="indefinite"/>
    </path>
    <g font-family="{MONO}" font-size="11" font-weight="700" fill="#484f58" text-anchor="middle">
      <rect x="276" y="9" width="48" height="22" rx="5" fill="#0d1117" stroke="#30363d"/><text x="300" y="24">0x4008</text>
      <rect x="576" y="9" width="48" height="22" rx="5" fill="#0d1117" stroke="#30363d"/><text x="600" y="24">0x400d</text>
      <rect x="876" y="9" width="48" height="22" rx="5" fill="#0d1117" stroke="#30363d"/><text x="900" y="24">0x3ffb</text>
    </g>
    <circle r="3.5" fill="#fff"><animateMotion dur="5s" repeatCount="indefinite" path="M0 20H1200"/></circle>
  </g>
</svg>
"""


def footer_svg() -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="150" viewBox="0 0 1200 150" role="img" aria-labelledby="title">
  <title id="title">Crashwright: the model reads the answer, the parser finds it</title>
  <defs>{GRADIENT}</defs>
  <path fill="url(#flow)" opacity="0.35"><animate attributeName="d" dur="10s" repeatCount="indefinite"
    values="M0 70Q150 40 300 70T600 70T900 70T1200 70V150H0Z;M0 70Q150 100 300 70T600 70T900 70T1200 70V150H0Z;M0 70Q150 40 300 70T600 70T900 70T1200 70V150H0Z"/></path>
  <path fill="url(#flow)" opacity="0.85"><animate attributeName="d" dur="7s" repeatCount="indefinite"
    values="M0 95Q150 120 300 95T600 95T900 95T1200 95V150H0Z;M0 95Q150 70 300 95T600 95T900 95T1200 95V150H0Z;M0 95Q150 120 300 95T600 95T900 95T1200 95V150H0Z"/></path>
  <text x="600" y="132" text-anchor="middle" font-family="{SANS}" font-size="17" font-weight="700" fill="#0d1117" letter-spacing="1.5">THE PARSER FINDS THE ANSWER  ·  THE MODEL EXPLAINS IT  ·  NOTHING IS WRITTEN</text>
</svg>
"""


# --------------------------------------------------------------------------- architecture

_STYLE = f"""
  <style>
    .t  {{ font-family: {SANS}; }}
    .m  {{ font-family: {MONO}; }}
    .h  {{ font-size: 15.5px; font-weight: 700; fill: #e6edf3; }}
    .d  {{ font-size: 12.5px; fill: #8b949e; }}
    .card {{ fill: #161b22; stroke: #30363d; stroke-width: 1.2; }}
    .flow {{ fill: none; stroke: #8b949e; stroke-width: 1.8; stroke-dasharray: 7 6; animation: dash 1.1s linear infinite; }}
    .flow.ai {{ stroke: #22d3ee; }} .flow.page {{ stroke: #ff9900; }} .flow.ok {{ stroke: #3fb950; }}
    @keyframes dash {{ to {{ stroke-dashoffset: -13; }} }}
  </style>"""


def _marker(mid: str, color: str) -> str:
    return (f'<marker id="{mid}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M0 0L10 5L0 10Z" fill="{color}"/></marker>')


def _card(x, y, w, h, title, lines, *, accent="#30363d", icon=None, mono_lines=False) -> str:
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" class="card" stroke="{accent}"/>']
    tx = x + 20
    if icon:
        out.append(f'<rect x="{x + 16}" y="{y + 16}" width="30" height="30" rx="7" fill="{icon[0]}"/>'
                   f'<text x="{x + 31}" y="{y + 37}" text-anchor="middle" font-family="Arial" font-size="{icon[2] if len(icon) > 2 else 17}" font-weight="800" fill="#fff">{escape(icon[1])}</text>')
        tx = x + 58
    out.append(f'<text x="{tx}" y="{y + 38}" class="t h">{escape(title)}</text>')
    cls = "m d" if mono_lines else "t d"
    for i, ln in enumerate(lines):
        out.append(f'<text x="{x + 20}" y="{y + 66 + 19 * i}" class="{cls}" font-size="{11.5 if mono_lines else 12.5}px">{escape(ln)}</text>')
    return "".join(out)


def architecture_svg() -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="720" viewBox="0 0 1200 720" role="img" aria-labelledby="title desc">
  <title id="title">Crashwright architecture</title>
  <desc id="desc">Kiro talks to the same Crashwright code in two ways. Locally it starts the server over stdio and reads a build directory. On AWS it calls a Lambda function URL with a bearer token; the function reads map files from S3 that CI uploaded, reads the token from SSM and logs to CloudWatch.</desc>
  {_STYLE}
  <defs>{GRADIENT}
    <pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" stroke="#ffffff" stroke-opacity="0.035"/></pattern>
    {_marker("arrow", "#8b949e")}{_marker("arrowAi", "#22d3ee")}{_marker("arrowPage", "#ff9900")}{_marker("arrowOk", "#3fb950")}
    <clipPath id="clip"><rect width="1200" height="720" rx="24"/></clipPath>
  </defs>
  <g clip-path="url(#clip)">
    <rect width="1200" height="720" fill="#0d1117"/><rect width="1200" height="720" fill="url(#grid)"/><rect width="1200" height="4" fill="url(#flow)"/>
    <text x="48" y="58" class="t" font-size="24" font-weight="700" fill="#e6edf3">One set of tools, two ways to run it</text>
    <text x="48" y="84" class="t d" font-size="13.5px">The model asks a question. Parsers answer from the build artifacts. Nothing in this system writes to a device, a bucket or a repository.</text>

    <!-- client -->
    {_card(40, 250, 200, 210, "Kiro", ["IDE or CLI", "any MCP client", "", "asks in plain language,", "gets structured answers"], icon=("#7c3aed", "K"))}
    <path d="M150 318 c0 -18 14 -30 30 -24" fill="none" stroke="none"/>

    <!-- local path -->
    <text x="292" y="122" class="t" font-size="12" font-weight="700" letter-spacing="2" fill="#22d3ee">LOCAL</text>
    <path d="M240 290C262 250 262 168 320 168" class="flow ai" marker-end="url(#arrowAi)"/>
    <text x="236" y="196" class="m d" font-size="10.5px" text-anchor="end">stdio, JSON lines</text>
    {_card(322, 128, 260, 110, "crashwright stdio", ["started by Kiro on demand", "stdout carries protocol only"], accent="#22d3ee")}
    <path d="M582 183H846" class="flow ok" marker-end="url(#arrowOk)"/>
    <text x="714" y="172" class="m d" font-size="10.5px" text-anchor="middle">read</text>
    {_card(848, 128, 304, 110, "Build directory", ["app.map, panic logs, regmap.json", "names checked, no path escapes"], icon=("#238636", "D"))}

    <!-- aws path -->
    <text x="292" y="318" class="t" font-size="12" font-weight="700" letter-spacing="2" fill="#ff9900">ON AWS</text>
    <path d="M240 420C262 470 262 480 320 480" class="flow page" marker-end="url(#arrowPage)"/>
    <text x="322" y="430" class="m d" font-size="10.5px">HTTPS POST + Bearer token</text>
    {_card(322, 440, 230, 100, "Function URL", ["auth type NONE,", "token checked in code"], icon=("#ed7100", "U", 16), accent="#ff9900")}
    <path d="M552 490H600" class="flow page" marker-end="url(#arrowPage)"/>
    {_card(602, 420, 250, 140, "Lambda: crashwright", ["Python 3.12, arm64, no deps", "origin, size, token checks", "fails closed without a token"], icon=("#ed7100", "λ"), accent="#ff9900")}
    <path d="M852 462C880 462 880 410 906 410" class="flow ok" marker-end="url(#arrowOk)"/>
    <path d="M852 492C880 492 880 510 906 510" class="flow" marker-end="url(#arrow)"/>
    <path d="M852 522C880 522 880 596 906 596" class="flow" marker-end="url(#arrow)"/>
    {_card(908, 360, 244, 100, "S3 bucket", ["builds/ prefix, private,", "encrypted, TLS only"], icon=("#3f8624", "S3", 13), accent="#3fb950")}
    {_card(908, 474, 244, 72, "SSM Parameter Store", ["bearer token, SecureString"], icon=("#e7157b", "P", 16))}
    {_card(908, 560, 244, 72, "CloudWatch Logs", ["tool name and latency only"], icon=("#e7157b", "L", 16))}

    <!-- CI -->
    {_card(908, 252, 244, 76, "CI job", ["aws s3 cp app.map ..."], icon=("#6e7681", "CI", 13))}
    <path d="M1030 328V358" class="flow ok" marker-end="url(#arrowOk)"/>
    <text x="1042" y="348" class="m d" font-size="10.5px">PutObject</text>

    <!-- legend -->
    <g class="m d" font-size="11px">
      <line x1="322" y1="640" x2="352" y2="640" stroke="#22d3ee" stroke-width="2"/><text x="360" y="644">local, stdio</text>
      <line x1="470" y1="640" x2="500" y2="640" stroke="#ff9900" stroke-width="2"/><text x="508" y="644">remote, HTTPS</text>
      <line x1="640" y1="640" x2="670" y2="640" stroke="#3fb950" stroke-width="2"/><text x="678" y="644">reads and uploads</text>
    </g>
    <!-- shared core -->
    <rect x="40" y="494" width="240" height="176" rx="14" fill="#0d1117" stroke="url(#flow)" stroke-width="1.8"/>
    <text x="60" y="524" class="t h">Same code in both</text>
    <text x="60" y="548" class="m d" font-size="11.5px">protocol: 2 eras</text>
    <text x="60" y="567" class="m d" font-size="11.5px">tools: 8, read-only</text>
    <text x="60" y="586" class="m d" font-size="11.5px">GNU ld map parser</text>
    <text x="60" y="605" class="m d" font-size="11.5px">ESP-IDF panic decoder</text>
    <text x="60" y="624" class="m d" font-size="11.5px">Cortex-M fault decoder</text>
    <text x="60" y="643" class="m d" font-size="11.5px">regmap field decoder</text>
  </g>
  <rect x="0.5" y="0.5" width="1199" height="719" rx="24" fill="none" stroke="#30363d"/>
</svg>
"""


# --------------------------------------------------------------------------- GIF

GIF_W, GIF_H = 1000, 640
FRAME_PAD, BAR_H, TEXT_PAD, FONT_SIZE, LINE_H = 18, 38, 20, 15, 21
PROMPT = "PS Crashwright> "
C_BG, C_BAR, C_TEXT, C_DIM = (13, 17, 23), (22, 27, 34), (230, 237, 243), (139, 148, 158)
C_PROMPT, C_CMD, C_FLAG = (126, 231, 135), (121, 192, 255), (210, 168, 255)
C_GREEN, C_RED, C_YELLOW, C_CYAN, C_ORANGE = (63, 185, 80), (255, 123, 114), (227, 179, 65), (86, 212, 221), (255, 153, 0)

SCENES = [
    (None, "cd examples/artifacts"),
    ("# An ESP32 panic, named against the map of the build that crashed", "crashwright panic esp32_panic.txt --map esp32_app.map"),
    ("# Cortex-M HardFault registers, with the stacked PC resolved", "crashwright fault --cfsr 0x8200 --bfar 0x4 --pc 0x080003b4 --map stm32f407_app.map"),
    ("# What did this change cost?", "crashwright diff gcc_v1.map gcc_v2.map"),
    ("# The same tools as an MCP server, driven by the official SDK client", "python ../sdk_client.py"),
    (None, "python -m pytest -q"),
]


def _run(command: str, cwd: Path) -> str:
    parts = command.split()
    if parts[0] == "cd":
        return ""
    is_pytest = "pytest" in command
    if parts[0] == "crashwright":
        args = [sys.executable, "-m", "crashwright", *parts[1:]]
    else:
        args = [sys.executable, *parts[1:]]
    env = {**os.environ, "CRASHWRIGHT_LOG": "ERROR", "PYTHONIOENCODING": "utf-8"}
    run = subprocess.run(args, cwd=ROOT if is_pytest else cwd, capture_output=True, text=True, env=env)
    return (run.stdout + (run.stderr if is_pytest else "")).rstrip("\n")

def _color(line: str):
    s = line.strip()
    if "passed" in s:
        return C_GREEN
    if s.startswith(("ESP32", "CFSR", "region")):
        return C_ORANGE
    if s.startswith(("#", "PC ", "LR ")):
        return C_CYAN
    if s.startswith(("frames", "hints", "notes", "largest changes", "stack words")):
        return C_DIM
    if s.startswith("+") and s[1:2].isdigit():
        return C_RED
    if s.startswith("fault address"):
        return C_YELLOW
    if s.startswith(("stdio", "http")):
        return C_YELLOW
    return C_TEXT


def _segments(command: str) -> list:
    if command.startswith("#"):
        return [(command, C_DIM)]
    out = []
    for i, word in enumerate(command.split(" ")):
        color = C_CMD if i == 0 else C_FLAG if word.startswith("-") else C_TEXT
        out.append(((" " if i else "") + word, color))
    return out


class Terminal:
    def __init__(self, font):
        from PIL import Image, ImageDraw

        self.Image, self.ImageDraw, self.font = Image, ImageDraw, font
        self.char_w = font.getlength("M")
        self.cols = int((GIF_W - 2 * FRAME_PAD - 2 * TEXT_PAD) // self.char_w)
        self.top = FRAME_PAD + BAR_H + 14
        self.rows = (GIF_H - FRAME_PAD - 12 - self.top) // LINE_H
        self.lines: list[list] = [[]]
        self.frames, self.durations = [], []
        self.base = self._base()

    def _base(self):
        img = self.Image.new("RGB", (GIF_W, GIF_H))
        stops = [(167, 139, 250), (34, 211, 238), (255, 153, 0)]
        px = img.load()
        for x in range(GIF_W):
            t = x / (GIF_W - 1) * 2
            a, b = (stops[0], stops[1]) if t < 1 else (stops[1], stops[2])
            f = t if t < 1 else t - 1
            color = tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))
            for y in range(GIF_H):
                px[x, y] = color
        draw = self.ImageDraw.Draw(img)
        box = (FRAME_PAD, FRAME_PAD, GIF_W - FRAME_PAD, GIF_H - FRAME_PAD)
        draw.rounded_rectangle(box, radius=14, fill=C_BG)
        draw.rounded_rectangle((box[0], box[1], box[2], box[1] + BAR_H), radius=14, fill=C_BAR)
        draw.rectangle((box[0], box[1] + BAR_H - 14, box[2], box[1] + BAR_H), fill=C_BAR)
        for i, color in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
            cx, cy = box[0] + 22 + i * 20, box[1] + BAR_H // 2
            draw.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=color)
        title = "Crashwright  ·  crashwright"
        draw.text((GIF_W / 2 - self.font.getlength(title) / 2, box[1] + 10), title, font=self.font, fill=C_DIM)
        return img

    def write(self, text: str, color) -> None:
        for ch in text:
            if ch == "\n":
                self.lines.append([])
                continue
            if sum(len(t) for t, _ in self.lines[-1]) >= self.cols:
                self.lines.append([])
            line = self.lines[-1]
            if line and line[-1][1] == color:
                line[-1] = (line[-1][0] + ch, color)
            else:
                line.append((ch, color))

    def render(self, cursor: bool):
        img = self.base.copy()
        draw = self.ImageDraw.Draw(img)
        visible = self.lines[-self.rows:]
        for row, line in enumerate(visible):
            x, y = FRAME_PAD + TEXT_PAD, self.top + row * LINE_H
            for text, color in line:
                draw.text((x, y), text, font=self.font, fill=color)
                x += self.font.getlength(text)
            if cursor and row == len(visible) - 1:
                draw.rectangle((x + 1, y + 2, x + self.char_w - 1, y + LINE_H - 3), fill=C_TEXT)
        return img

    def snap(self, ms: int, cursor: bool = True) -> None:
        self.frames.append(self.render(cursor))
        self.durations.append(ms)

    def type(self, segments, per_frame: int, ms: int) -> None:
        for text, color in segments:
            for i in range(0, len(text), per_frame):
                self.write(text[i:i + per_frame], color)
                self.snap(ms)

    def output(self, text: str) -> None:
        self.write("\n", C_TEXT)
        for line in text.splitlines():
            if not line.strip():
                continue
            self.write(line + "\n", _color(line))
            self.snap(45, cursor=False)


def _font():
    from PIL import ImageFont

    for path in ["C:/Windows/Fonts/consola.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "/System/Library/Fonts/Menlo.ttc"]:
        if Path(path).exists():
            return ImageFont.truetype(path, FONT_SIZE)
    return ImageFont.load_default(size=FONT_SIZE)


def _condense(command: str, text: str) -> str:
    """Keep the demo readable: the SDK client prints four sessions, the GIF shows two."""
    if "sdk_client" in command:
        keep, block = [], None
        for line in text.splitlines():
            if line[:1] != " ":
                block = line.startswith(("stdio, handshake", "http + token, stateless"))
            if block:
                keep.append(line)
        return "\n".join(keep)
    if command.startswith("python -m pytest"):
        return text.splitlines()[-1] if text.strip() else text
    return text


def demo_gif(path: Path) -> None:
    from PIL import Image

    outputs = [_condense(cmd, _run(cmd, ART)) for _, cmd in SCENES]
    for (_, cmd), out in zip(SCENES, outputs):
        if cmd != "cd examples/artifacts" and not out.strip():
            sys.exit(f"command produced no output: {cmd}")
    term = Terminal(_font())
    term.write(PROMPT, C_PROMPT)
    term.snap(700)
    for (comment, command), output in zip(SCENES, outputs):
        if comment:
            term.type(_segments(comment), 5, 22)
            term.write("\n", C_TEXT)
            term.lines[-1] = [(PROMPT, C_PROMPT)]
            term.snap(250)
        term.type(_segments(command), 5, 22)
        term.snap(300)
        if output:
            term.output(output)
        else:
            term.write("\n", C_TEXT)
        term.write(PROMPT, C_PROMPT)
        term.snap(3600 if output else 400)
        if command.startswith("crashwright") or "sdk_client" in command:
            term.lines = [[(PROMPT, C_PROMPT)]]
            term.snap(150)
    term.durations[-1] = 4500

    sample = Image.new("RGB", (GIF_W, GIF_H * 2))
    sample.paste(term.frames[len(term.frames) // 2], (0, 0))
    sample.paste(term.frames[-1], (0, GIF_H))
    palette = sample.quantize(colors=200, method=Image.Quantize.MEDIANCUT)
    frames = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in term.frames]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=term.durations, loop=0, optimize=False, disposal=1)
    print(f"{path.name}: {len(frames)} frames, {path.stat().st_size / 1024:.0f} KB")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--no-gif", action="store_true", help="skip demo.gif")
    args = parser.parse_args()
    ASSETS.mkdir(exist_ok=True)
    for name, fn in (("hero.svg", hero_svg), ("architecture.svg", architecture_svg), ("divider.svg", divider_svg), ("footer.svg", footer_svg)):
        (ASSETS / name).write_text(fn(), encoding="utf-8", newline="\n")
    print("hero.svg, architecture.svg, divider.svg, footer.svg written")
    if not args.no_gif:
        demo_gif(ASSETS / "demo.gif")


if __name__ == "__main__":
    main()
