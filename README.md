<div align="center">

<img src="assets/hero.svg" alt="Crashwright: a raw ESP32 panic dump and a linker map go in, function names come out" width="100%">

<br><br>

[![CI](https://img.shields.io/github/actions/workflow/status/TharunBabu-05/Crashwright/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0d1117)](https://github.com/TharunBabu-05/Crashwright/actions/workflows/ci.yml)
![MCP](https://img.shields.io/badge/MCP-2024--11%20to%202026--07-7C3AED?style=for-the-badge&labelColor=0d1117)
![Kiro](https://img.shields.io/badge/Kiro-MCP%20server-9046FF?style=for-the-badge&labelColor=0d1117)
![AWS Lambda](https://img.shields.io/badge/AWS%20Lambda-arm64-ED7100?style=for-the-badge&labelColor=0d1117)
![Amazon S3](https://img.shields.io/badge/Amazon%20S3-artifacts-3F8624?style=for-the-badge&labelColor=0d1117)
<br>
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white&labelColor=0d1117)
![Dependencies](https://img.shields.io/badge/runtime%20dependencies-0-22d3ee?style=for-the-badge&labelColor=0d1117)
![AWS SAM](https://img.shields.io/badge/IaC-AWS%20SAM-22d3ee?style=for-the-badge&labelColor=0d1117)
[![License](https://img.shields.io/badge/License-MIT-ff9900?style=for-the-badge&labelColor=0d1117)](LICENSE)

**A firmware crash is a list of addresses. The linker map says what lives at each one. Crashwright gives an AI assistant<br>both, as read-only tools, so it reports what the build says instead of guessing a function name.**

[Demo](#-demo) · [The idea](#-the-idea) · [Tools](#-the-eight-tools) · [Architecture](#%EF%B8%8F-architecture) · [Quick start](#-quick-start) · [Deploy](#%EF%B8%8F-deploy-on-aws) · [Limitations](#%EF%B8%8F-limitations)

</div>

<img src="assets/divider.svg" width="100%" alt="">

## 🎬 Demo

<div align="center">
<img src="assets/demo.gif" alt="Terminal demo: an ESP32 panic decoded against a map file, a Cortex-M fault decoded, a size diff between two builds, the MCP SDK client talking to the server over stdio and HTTP, and the test suite" width="92%">
</div>

<sub>Every line is real output, recorded by <code>tools/make_assets.py</code> from the files in <code>examples/artifacts/</code>. The ESP32 and STM32 map files and the panic text are <b>hand-written in the style of real ones</b> (see <a href="#%EF%B8%8F-limitations">Limitations</a>). The size diff compares two <b>real gcc builds</b>. The SDK client scene uses the official MCP Python SDK against this server.</sub>

## 💡 The idea

When a board crashes, the serial console prints registers and a backtrace of hex addresses. Turning those into `parse_packet+0x38 in proto.c` needs the `.map` file or the ELF of the exact build that crashed. A language model that is only shown the hex will make up names that sound right. A model that can ask a tool will not.

Crashwright is that tool, as a [Model Context Protocol](https://modelcontextprotocol.io) server:

- The **parsers decide**. Names come from the linker map, fault bits come from the Arm and Xtensa tables, register fields come from a `regmap.json`. The model never produces an address or a name.
- Every tool is **read-only** and annotated that way, so an IDE can auto-approve them.
- It runs in **two places with the same code**. Locally, Kiro starts it over stdio and it reads a build folder. On AWS, it is a Lambda function that reads map files your CI uploaded to S3, behind a bearer token.

It also reads the register maps that [Sheet2Silicon](https://github.com/TharunBabu-05/Sheet2Silicon) writes from datasheets, so one session can go from a crash to "the CONFIG register was `0x8583`, which means 128 SPS, single-shot, comparator off".

## 🧰 The eight tools

| Tool | Question it answers | Input |
| --- | --- | --- |
| `list_artifacts` | What builds and maps can I look at? | prefix |
| `map_summary` | How full are flash and RAM, and what is biggest? | map, top, group by object or archive |
| `map_diff` | What did this change cost? | two maps |
| `map_lookup` | What is at these addresses? | map, up to 64 addresses |
| `map_find` | Where is this symbol and how big is it? | map, name |
| `decode_esp_panic` | What does this ESP32 panic mean and which functions are on the stack? | panic text, optional map |
| `decode_cortexm_fault` | What do CFSR, HFSR, MMFAR, BFAR and EXC_RETURN say? | registers, optional map |
| `decode_register` | What do the bits of this peripheral register mean? | regmap, register, value |

`decode_esp_panic` handles Xtensa (ESP32, S2, S3) and RISC-V (C3, C6) dumps: exception cause, `EXCVADDR` or `MTVAL`, the backtrace (including the window bits in Xtensa return addresses and the `|<-CORRUPTED` marker), the ELF SHA256 line, and the text the panic handler prints for watchdog, brownout, stack canary and heap errors. For RISC-V, which prints no backtrace, it also lists stack words that point into code, and labels that as a heuristic.

### How sure is a name?

A map file has no symbol sizes and no static symbols. So every resolved address carries a `how` field:

| `how` | Meaning |
| --- | --- |
| `function-section` | The address is inside a `.text.foo` style section (`-ffunction-sections`). The name is exact, including static functions |
| `nearest-symbol` | The address is inside a plain `.text` section. The name is the nearest global symbol before it, and can be wrong if a static function sits in between |
| `section-only` | No name exists, for example a string pool. The section name is returned and nothing is invented |

## 🏗️ Architecture

<img src="assets/architecture.svg" alt="Architecture: Kiro reaches the same Crashwright code over stdio against a build directory, or over HTTPS to a Lambda function that reads map files from S3, a token from SSM and writes logs to CloudWatch" width="100%">

### Two protocol eras on one endpoint

MCP changed shape in 2026. Older clients (2024-11-05 to 2025-11-25) open with an `initialize` handshake. Version 2026-07-28 drops the handshake: every request carries its protocol version in `_meta`, and `server/discover` replaces `initialize`. Crashwright answers both, chosen per request.

```mermaid
sequenceDiagram
    autonumber
    participant K as Client
    participant S as Crashwright
    rect rgb(30, 41, 59)
    Note over K,S: Handshake era, 2024-11-05 to 2025-11-25
    K->>S: initialize (protocolVersion)
    S-->>K: same version if known, else 2025-11-25
    K->>S: notifications/initialized
    K->>S: tools/list, tools/call
    end
    rect rgb(30, 41, 59)
    Note over K,S: Stateless era, 2026-07-28
    K->>S: server/discover
    S-->>K: supportedVersions, capabilities, instructions
    K->>S: tools/call with _meta.protocolVersion
    S-->>K: result with resultType "complete"
    K->>S: same call with an unknown version
    S-->>K: error -32022 and the list of supported versions
    end
```

Over HTTP the stateless era also requires headers that mirror the body (`MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name`, with the base64 form for odd names). A mismatch is rejected with `400` and error `-32020`, as the specification requires.

| Part | File | Job |
| --- | --- | --- |
| Protocol core | [`protocol.py`](src/crashwright/protocol.py) | JSON-RPC dispatch for both eras, error codes, tool results |
| stdio | [`stdio.py`](src/crashwright/stdio.py) | One message per line, a size limit, logs on stderr only |
| HTTP | [`httpapi.py`](src/crashwright/httpapi.py) | Bearer token, origin check, size limit, header rules. A pure function, so Lambda and the local server share it |
| Lambda | [`lambda_handler.py`](src/crashwright/lambda_handler.py) | Function URL event in, response out. Token from SSM. Fails closed |
| Tools | [`tools.py`](src/crashwright/tools.py) | Registry, strict argument validation, result size bound |
| Map parser | [`mapfile.py`](src/crashwright/mapfile.py) | GNU ld map state machine, address index, region usage |
| Decoders | [`crash.py`](src/crashwright/crash.py), [`regmap.py`](src/crashwright/regmap.py) | Panic, fault and register decoding |
| Artifacts | [`store.py`](src/crashwright/store.py) | Local folder or S3, name validation, parsed-map cache |
| Infrastructure | [`template.yaml`](template.yaml) | Function URL, Lambda, private S3 bucket, least-privilege IAM, log group |

## 🛡️ Safety and security

The data is untrusted: a map file can hold any text in a symbol name, and a crash log is whatever came out of a device. The server is built on that assumption.

| Risk | What Crashwright does |
| --- | --- |
| A tool reading files it should not | Tools take an artifact **name**. Names are validated (no `..`, no absolute paths, no backslashes), then resolved under one root. Links that point outside the root are refused |
| Prompt injection through a symbol name | Strings from files lose control characters, ANSI escapes and bidi marks, and are cut to 160 characters. Tool descriptions tell the model that results are data. This lowers the risk. It does not remove it |
| A tool that changes something | None exists. All eight carry `readOnlyHint: true`, `destructiveHint: false`. The Lambda role has `s3:GetObject`, `s3:ListBucket` on one prefix and `ssm:GetParameter` on one parameter |
| An open endpoint | Function URL auth type is `NONE` because MCP clients do not sign SigV4. The function checks a bearer token in constant time, refuses browser `Origin` headers unless listed, and **refuses every request when no token can be loaded** (HTTP 503) |
| Oversized input | 1 MB request body, 4 MB stdio line, 200 000 characters of panic text, 48 MB map file, 60 KB result. Lists are cut and `truncated: true` is set |
| Leaking details | Internal errors return `internal error` and nothing else. Logs hold the tool name, success and latency, never the arguments (a test checks this) |
| Wrong build, wrong names | The panic's ELF SHA256 is returned so it can be compared with the map's build |

## 🚀 Quick start

No AWS account is needed. Python 3.12, no runtime dependencies.

```powershell
git clone https://github.com/TharunBabu-05/Crashwright.git
cd Crashwright
python -m venv .venv
.venv\Scripts\python -m pip install -e . -r requirements-dev.txt
cd examples\artifacts
..\..\.venv\Scripts\crashwright panic esp32_panic.txt --map esp32_app.map
..\..\.venv\Scripts\crashwright diff gcc_v1.map gcc_v2.map
..\..\.venv\Scripts\python ..\sdk_client.py
```

<details>
<summary>Linux and macOS</summary>

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e . -r requirements-dev.txt
cd examples/artifacts
crashwright panic esp32_panic.txt --map esp32_app.map
crashwright diff gcc_v1.map gcc_v2.map
python ../sdk_client.py
```

</details>

### Use it in Kiro

Put this in `.kiro/settings/mcp.json` (workspace) or `~/.kiro/settings/mcp.json`, with the folder that holds your build output:

```json
{
  "mcpServers": {
    "crashwright": {
      "command": "crashwright",
      "args": ["stdio", "--artifacts", "C:/path/to/your/firmware/build"],
      "autoApprove": ["list_artifacts", "map_summary", "map_diff", "map_lookup", "map_find", "decode_esp_panic", "decode_cortexm_fault", "decode_register"]
    }
  }
}
```

Then paste a panic into the chat and ask what crashed. Use the full path to `crashwright.exe` in `command` if it is not on `PATH`. Ready-made files are in [`examples/`](examples/).

### Commands

| Command | What it does |
| --- | --- |
| `crashwright stdio` | Serve MCP over stdin and stdout (this is what Kiro starts) |
| `crashwright http --port 8808 --token-env VAR` | Serve MCP over HTTP on this machine, for development |
| `crashwright tools` | List the tools |
| `crashwright call <tool> --args '{...}'` | Call one tool and print the JSON |
| `crashwright panic FILE --map NAME` | Decode a panic and print it as text (`-` reads stdin) |
| `crashwright fault --cfsr 0x8200 --bfar 0x4 --pc 0x... --map NAME` | Decode Cortex-M fault registers |
| `crashwright diff BEFORE AFTER` | Show what grew and shrank |
| `crashwright lookup MAP ADDR...` | Resolve addresses |

All of them take `--artifacts DIR` (default: the current folder) or `--s3-bucket` and `--s3-prefix`.

### Produce a map file

Add `-Wl,-Map=build/app.map` to the link step. With ESP-IDF the map is written to `build/<project>.map` already. Build with `-ffunction-sections` (ESP-IDF and most Cortex-M templates do) so that static functions can be named exactly.

<img src="assets/divider.svg" width="100%" alt="">

## ☁️ Deploy on AWS

Needs the [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) and the [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html). The template was deployed once to `ap-south-1` and tested end to end (results below).

```powershell
# 1. A bearer token, stored encrypted. CloudFormation cannot create SecureString parameters.
$b = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
$token = ($b | ForEach-Object { $_.ToString("x2") }) -join ""
aws ssm put-parameter --name /crashwright/token --type SecureString --value $token

# 2. Deploy
sam build
sam deploy --guided --stack-name crashwright

# 3. Upload a map from CI or by hand
aws s3 cp build/app.map s3://<BucketName output>/builds/app.map
```

Then point Kiro at the `McpUrl` output, with the token in an environment variable (see [`examples/kiro-aws.mcp.json`](examples/kiro-aws.mcp.json)):

```powershell
setx CRASHWRIGHT_TOKEN $token
```

In CI, attach the stack's `UploadPolicy` (write to `builds/` only) to the role that uploads maps. Name maps by commit, for example `builds/<sha>/app.map`, so a panic's ELF SHA can be matched to a build.

| Parameter | Default | Meaning |
| --- | --- | --- |
| `TokenParameterName` | `/crashwright/token` | SSM SecureString holding the token (16 characters or more) |
| `ArtifactPrefix` | `builds/` | Prefix the function may read and CI may write |
| `LogRetentionDays` | 30 | CloudWatch retention |

### A real run

Deployed with `sam deploy` on 25 Dec 2026 (Mumbai, `ap-south-1`). Five files were copied to the bucket, and [`examples/remote_client.py`](examples/remote_client.py) called the Function URL with the official MCP SDK client in both protocol eras. Both eras returned the same answers:

| Call | Result | Time |
| --- | --- | --- |
| `initialize` or `server/discover` | accepted, 2025-11-25 and 2026-07-28 | |
| `list_artifacts` | the five uploaded files | 148 to 370 ms |
| `decode_esp_panic` with `esp32_app.map` read from S3 | `LoadProhibited: parse_packet+0x38 <- sensor_read+0x16 <- app_main+0x10` | 95 to 116 ms round trip, 38 to 50 ms inside the function |
| `map_diff` of the two gcc builds | `bufbss +3072 bytes` | 76 ms inside the function |

CloudWatch showed a cold start of 922 ms (billed 1,005 ms) and 38 to 80 ms per tool call once warm, with 100 MB of the 512 MB used. The log lines hold the tool name, success flag and latency, and no arguments. [`examples/probe_remote.py`](examples/probe_remote.py) checked the edge cases against the live URL: no token and a wrong token both got `401`, a browser `Origin` got `403`, `GET` got `405`, and the name `../ssm/token` was refused as an invalid artifact name. These are single runs by one person, not a benchmark.

**Cost.** A Function URL, Lambda at 512 MB, a small S3 bucket and one SSM standard parameter fall inside or near the AWS free tier for personal use. There is no model, no database and no API Gateway in this stack. Anyone holding the token can invoke the function, so keep the token secret, rotate it by writing a new parameter value (the function re-reads it every 5 minutes), and set an [AWS Budgets](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-create.html) alert.

<details>
<summary>Clean up</summary>

```powershell
sam delete --stack-name crashwright
```

The bucket has a `Retain` policy, so empty and delete it yourself if you want it gone.

</details>

<img src="assets/divider.svg" width="100%" alt="">

## 🧪 Tests

```powershell
.venv\Scripts\python -m pytest
```

CI runs the suite and `cfn-lint` on every push. The 256 tests (255 run on Windows, one needs symlink rights) cover:

- **the official MCP Python SDK client** against the server over stdio and over HTTP, each in the handshake era and the stateless era
- the map parser on **real gcc output** for two builds, with every symbol address checked against `nm`, and a test that **compiles and links a program during the run** and does the same
- a hand-computed flash and RAM total, including the load address of `.data`, on an STM32-style map
- the parser on CRLF text, truncated and randomly mutated maps, and a 120 000-section map (parsed in about a second)
- every CFSR bit position, the HFSR bits, EXC_RETURN values, Xtensa window bits, RISC-V `MCAUSE`, and corrupted backtraces
- the HTTP layer: wrong, missing and near-miss tokens, origins, methods, sizes, header mismatches, base64 names, and a real socket
- the Lambda handler with a stand-in SSM client: token caching, a short token, an SSM error, and no token at all
- argument validation for every tool, path traversal names, a directory link that points outside the root, and an S3 store with a stand-in client
- **mutation checks** ([`tools/mutation_check.py`](tools/mutation_check.py)): 29 deliberate breaks of the code, such as disabling the token check, flipping a CFSR bit, keeping the Thumb bit in LR, skipping the sandbox check or removing the output bound. The tests catch all 29

## 🗺️ Roadmap

- [x] GNU ld map parser with region usage, lookup, find and diff
- [x] ESP-IDF panic decoder for Xtensa and RISC-V, Cortex-M fault decoder, regmap decoder
- [x] MCP server over stdio and Streamable HTTP, both protocol eras
- [x] Lambda handler, SAM template, S3 and local artifact stores
- [x] A deployment to a real AWS account, called with the MCP SDK client
- [ ] A session with Kiro against the deployed function
- [ ] Real ESP-IDF and arm-none-eabi map files as fixtures
- [ ] Reading the ELF directly (symbol sizes and static symbols from `.symtab`), so `nearest-symbol` can become exact
- [ ] DWARF line numbers, so a frame reads `proto.c:88` and not only `parse_packet+0x38`
- [ ] MCP resources for the artifacts, and tool output schemas

## ⚠️ Limitations

- **One deployment, one region, one account.** The stack was deployed and called once (see "A real run"). The automated tests of the S3 and SSM code still use stand-in clients, not AWS or moto, and CI does not deploy. Uploading maps from a CI job, token rotation and the `UploadPolicy` were not exercised.
- **No real embedded maps yet.** The map parser is tested on real gcc output (MinGW on Windows, and the host gcc in CI) and on `nm`. The STM32 and ESP32 map files and the panic dumps in the tests are **written by hand** in the format I know from ld, ESP-IDF and STM32CubeIDE, not produced by those toolchains. The ESP-IDF panic format and the EXCCAUSE and MCAUSE tables come from documentation, not from a board that I crashed.
- **Not used with a live Kiro session yet.** The server is tested against the official MCP SDK client. The Kiro configuration follows Kiro's documented format, but I have not run Kiro against it.
- **The 2026-07-28 protocol is new.** It is implemented from the published specification and checked against SDK 2.4.1 only. Server-sent event streams, resources, prompts, subscriptions and sessions are not implemented. Calls are plain request and response.
- **Names are only as good as the map.** The map must come from the build that crashed. Without `-ffunction-sections`, static functions cannot be named (see `how` above). There are no symbol sizes and no source lines.
- **Heuristic parts** are labelled as such in the output: nearest-symbol names and the stack words that look like return addresses.
- **Token auth is a shared secret.** One token, no per-user identity, no rate limit beyond Lambda's own concurrency. Fine for one person or one team, not for a public service.

<img src="assets/footer.svg" width="100%" alt="">

<div align="center">

MIT License · © 2026 Tharun Babu · Built with [Kiro](https://kiro.dev)

</div>
