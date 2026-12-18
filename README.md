<div align="center">

<img src="assets/smart-committer-icon.png" alt="Smart Committer Icon" width="140" />

# Smart Committer

**AI-Powered Git Commit Automation CLI, Hook Engine, and REST Microservice**

*Supports Ollama, llama.cpp, vLLM, LM Studio, and any OpenAI-compatible `/v1` endpoint*

<br />

<a href="https://pypi.org/project/smart-committer/"><img src="https://img.shields.io/pypi/v/smart-committer.svg?style=for-the-badge&color=06b6d4" alt="PyPI Version" /></a>
<a href="https://github.com/Kennny7/smart-committer/releases"><img src="https://img.shields.io/badge/Release-v0.1.0-0f172a?style=for-the-badge" alt="Release v0.1.0" /></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-10b981?style=for-the-badge" alt="License: MIT" /></a>

<br /><br />

![Python Version](https://img.shields.io/badge/python-3.10%2B-blue)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)
![Package Manager](https://img.shields.io/badge/uv-ready-5c4ee5)
![Microservice](https://img.shields.io/badge/API-FastAPI%20%2B%20Uvicorn-009688)
![LLM Backends](https://img.shields.io/badge/LLM-Ollama%20%7C%20OpenAI%20v1-06b6d4)
![Windows Packages](https://img.shields.io/badge/Windows-Winget%20%7C%20Scoop%20%7C%20Choco-0284c7)

</div>

---

## Table of Contents

- [Overview](#overview)
- [Quick Start & Direct CLI Usage (`smart-committer` / `smc`)](#quick-start--direct-cli-usage-smart-committer--smc)
- [Architecture & Workflow](#architecture--workflow)
- [Installation Guide](#installation-guide)
- [Configuration (Ollama & OpenAI `/v1` Endpoints)](#configuration-ollama--openai-v1-endpoints)
- [Repository Path Resolution & Tree Depth](#repository-path-resolution--tree-depth)
- [Commit Modes & Styles](#commit-modes--styles)
- [Parallel Generation & Security Guard](#parallel-generation--security-guard)
- [Git Hook Integration](#git-hook-integration)
- [Microservice REST API Server](#microservice-rest-api-server)
- [Project Structure](#project-structure)
- [Troubleshooting & FAQ](#troubleshooting--faq)
- [License](#license)

---

## Overview

Smart Committer is a git commit automation engine and FastAPI microservice built for private, local-first, or self-hosted LLM workflows. It works seamlessly with both **Ollama** (`/api/generate`, `/api/tags`) and **OpenAI-compatible `/v1` endpoints** (such as `llama.cpp`, `vLLM`, `LM Studio`, `LocalAI`, or cloud OpenAI-compatible APIs).

Key capabilities:
- **Dual LLM Backend Support**: Auto-detects `/v1` OpenAI-compatible endpoints or native Ollama hosts.
- **Complete Commit Messages**: Eliminates mid-word truncation and strips reasoning tags (`<think>`, `<thought>`) while preserving complete subjects and optional multi-line bullet bodies.
- **True Parallel Generation**: Dispatches concurrent requests across a thread pool with thread-safe pooled HTTP clients and live active-worker progress tracking.
- **Short Global Alias (`smc`)**: Run `smart-committer` or `smc` directly from any directory without typing `uv run`.
- **Built-in Secret Scanner**: Flags private keys, AWS/GitHub/Slack tokens, JWTs, database URLs, and sensitive files before staging or committing.
- **REST Microservice Daemon**: Expose status, preview, commit, and raw diff generation over HTTP/OpenAPI (`/docs`).

---

## Quick Start & Direct CLI Usage (`smart-committer` / `smc`)

Install Smart Committer once globally (or via Windows Installer / Winget / Scoop / Chocolatey) and invoke it directly from any repository using either `smart-committer` or the short alias `smc`:

```powershell
# Install globally from PyPI or local source with uv
uv tool install smart-committer

# Now run directly from ANY directory (using --path . or omitting --path):
cd C:\path\to\your-project
smc --path . --mode single
smart-committer --mode single
```

You can also target another repository from anywhere:
```powershell
smc --path C:\path\to\another-repo --mode single
```

If developing locally from source without global installation:
```powershell
uv tool install --editable .
# Or via virtual environment:
uv run smc --mode single
```

---

## Architecture & Workflow

```mermaid
flowchart TD
    A["Git Repository Working Tree"] --> B["GitService: Inspect Status (-uall) & Repo Root"]
    B --> C["FileFilter: Default Ignores & Include/Exclude Rules"]
    C --> D["TreeDepth Resolver: Individual Files (0) or Depth Collapse (N)"]
    D --> E["SecretScanner: Inspect Keys, Tokens, & Sensitive Filenames"]
    E -- "Secret Flagged" --> F{"User Confirmation"}
    F -- "Abort" --> X["Stop Execution"]
    F -- "Proceed" --> G["Strategy Dispatcher: Single / All / Grouped"]
    E -- "Clean" --> G
    G --> H["ThreadPoolExecutor (Pooled HTTP/Ollama Clients)"]
    H --> I{"LLM Provider Auto-Detection"}
    I -- "/v1 Endpoint" --> J["OpenAI Chat Completions (/v1/chat/completions)"]
    I -- "Ollama Native" --> K["Ollama Generate API (/api/generate)"]
    J --> L["Message Cleaner & Word-Safe Formatter"]
    K --> L
    L --> M["Stage & Commit (Single / Atomic / Grouped)"]
    M --> N{"Push to Remote?"}
    N -- "Yes" --> O["Git Push"]
    N -- "No" --> P["Done"]
    O --> P
```

---

## Installation Guide

### 1. PyPI via `uv` or `pip` (Recommended for Developers)

```bash
# Global CLI + microservice installation (exposes `smart-committer` and `smc`)
uv tool install smart-committer

# Or via pip
pip install smart-committer
```

### 2. Windows Installer (Setup `.exe`)

Download `SmartCommitter-Setup-v0.1.0.exe` from the [GitHub Releases](https://github.com/Kennny7/smart-committer/releases) page. The installer places `smart-committer.exe` and `smc.cmd` on your user `PATH` automatically.

### 3. Windows Package Managers (Winget, Scoop, Chocolatey)

```powershell
# Winget
winget install Kennny7.SmartCommitter

# Scoop (Kennny7 bucket)
scoop bucket add kennny7 https://github.com/Kennny7/scoop-kennny7
scoop install smart-committer

# Chocolatey
choco install smart-committer
```

### 4. Standalone Executables (No Python Required)

Download the pre-built binary for your OS from [GitHub Releases](https://github.com/Kennny7/smart-committer/releases):
- Windows: `smart-committer.exe` or `smart-committer-v0.1.0-windows-x64.zip`
- Linux: `smart-committer-linux-amd64`
- macOS: `smart-committer-darwin-universal`

### 5. Docker & Docker Compose (Microservice Stack)

```bash
git clone https://github.com/Kennny7/smart-committer.git
cd smart-committer
docker-compose up -d
curl http://localhost:8000/api/v1/health
```

---

## Configuration (Ollama & OpenAI `/v1` Endpoints)

Create your global configuration in `~/.smart-committer/.env` (or in the `smart-committer` repo root `.env` when installed in editable mode). Configuration precedence (highest to lowest) is:

1. Explicit CLI flags (`--base-url`, `--model`, `--provider`, `--api-key`)
2. Explicit shell environment variables
3. `~/.smart-committer/.env`
4. `<smart-committer-repo>/.env` (editable installs only)
5. Current directory / parent `.env` — only used when neither (3) nor (4) exists, so running `smc` inside another project won't accidentally inherit that project's `.env` or API keys.

### Example 1: OpenAI-Compatible Server with Failover (`llama.cpp`, `vLLM`, `LM Studio`, `LocalAI`)

```env
LLM_PROVIDER=openai
LLM_BASE_URL=http://10.210.8.28:8080/v1
LLM_MODEL=Gemma-4-26B-A4B
LLM_FALLBACK_ENDPOINTS=http://10.210.8.27:8080/v1|backup-model,http://127.0.0.1:11434|qwen2.5:7b
LLM_HEALTH_TIMEOUT=5
LLM_API_KEY=
LLM_TIMEOUT=120
LLM_MAX_TOKENS=512
```

> Note: Legacy `OLLAMA_HOST=http://10.210.8.28:8080/v1` and `OLLAMA_MODEL=Gemma-4-26B-A4B` are also automatically detected as OpenAI-compatible when the URL contains `/v1` and `LLM_PROVIDER=auto`.

### Example 2: Local Ollama Daemon

```env
LLM_PROVIDER=ollama
LLM_BASE_URL=http://localhost:11434
LLM_MODEL=qwen2.5:7b
```

### Environment Variables Reference

| Variable | Default Value | Description |
| :--- | :--- | :--- |
| `LLM_PROVIDER` | `auto` | Backend API format: `auto`, `ollama`, or `openai` |
| `LLM_BASE_URL` | `http://localhost:11434` | LLM endpoint URL (`OPENAI_BASE_URL` and `OLLAMA_HOST` also supported) |
| `LLM_MODEL` | `qwen2.5:7b` | Model ID or name (`OPENAI_MODEL` and `OLLAMA_MODEL` also supported) |
| `LLM_API_KEY` | *(empty)* | Optional Bearer token (`OPENAI_API_KEY` also supported) |
| `LLM_FALLBACK_ENDPOINTS` | *(empty)* | Optional comma-separated failover list (`url\|model,url\|model,...`) |
| `LLM_HEALTH_TIMEOUT` | `5` | Connect/health-check timeout in seconds per endpoint during failover |
| `LLM_TIMEOUT` | `120` | HTTP request timeout in seconds |
| `LLM_MAX_TOKENS` | `512` | Max generation tokens to prevent mid-sentence cutoffs |
| `SMART_COMMITTER_MODE` | `single` | Default commit mode (`single`, `all`, `grouped`) |
| `SMART_COMMITTER_STYLE` | `conventional` | Commit format (`conventional`, `simple`, `gitmoji`) |
| `SMART_COMMITTER_CONCURRENCY` | `4` | Worker threads for parallel message generation |
| `SMART_COMMITTER_SECRET_SCAN` | `true` | Scan diffs and filenames for credentials |
| `SMART_COMMITTER_HOST` | `127.0.0.1` | Bind host for microservice REST API |
| `SMART_COMMITTER_PORT` | `8000` | Port for microservice REST API |
| `LOG_DIR` | `~/.smart-committer/logs` | Per-project audit log directory |
| `MAX_FILE_PREVIEW` | `2500` | Max characters per file sent to the model |
| `MAX_DIFF_PREVIEW` | `3500` | Max characters per batch diff sent to the model |

<details>
<summary>Default Ignore Rules</summary>

Smart Committer ignores the following patterns by default unless overridden with `--force-include`:
- **Git metadata**: `.git/`, `.git/**`
- **Virtual environments**: `venv/`, `.venv/`, `env/`, `ENV/`
- **Node & Web artifacts**: `node_modules/`, `.next/`, `.nuxt/`, `dist/`, `build/`, `package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`
- **Python artifacts**: `__pycache__/`, `*.py[cod]`, `*.egg-info/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`
- **Sensitive files**: `.env`, `.env.*` (except `.env.example`), `*.pem`, `*.key`, `*.pfx`, `id_rsa*`, `credentials.json`
- **Databases & Logs**: `*.db`, `*.sqlite`, `*.sqlite3`, `*.log`, `logs/`
- **Compiled binaries**: `*.exe`, `*.dll`, `*.so`, `*.dylib`, `target/`

</details>

---

## Repository Path Resolution & Tree Depth

- **Current directory**: Omit `--path` or pass `--path .` from anywhere inside a repository. Subdirectories automatically resolve up to the repository root (`git rev-parse --show-toplevel`).
- **External directory**: Pass `--path C:\path\to\repo`.
- **Tree depth (`--tree-depth N`)**:
  - `0` (default): Enumerates every changed/untracked file individually (`git status --porcelain=v1 -uall`).
  - `N > 0`: Collapses changes deeper than `N` directory segments into directory-level commits.

---

## Commit Modes & Styles

### Commit Modes
- **Single (`--mode single`, default)**: One commit per eligible file.
- **All (`--mode all` or `--all`)**: One atomic commit covering all eligible changes.
- **Grouped (`--mode grouped` or `--grouped`)**: Groups changes by top-level directory or module scope.

### Commit Styles (`--style`)
- **conventional** (default): `feat(auth): add jwt token refresh handler`
- **simple**: `Add JWT token refresh handler`
- **gitmoji**: `[FEAT] add jwt token refresh handler`

### Common CLI Flags

```powershell
# Preview without committing
smc --path . --dry-run

# Override endpoint, provider, and model on the fly
smc --base-url http://10.210.8.154:8080/v1 --provider openai -m Gemma-4-26B-A4B --mode single

# List available models from the active endpoint
smc models

# Interactive review before each commit
smc --interactive

# Higher concurrency, sign-off, auto-confirm, and push
smc --concurrency 8 -s -y --push
```

---

## Parallel Generation & Security Guard

- **Parallel Generation**: In `single` mode, diffs/previews and LLM requests execute concurrently across worker threads (`--concurrency N`), displaying active worker count and completion progress in real time.
- **Security Guard**: Scans filenames and diffs for private keys, AWS access keys, GitHub tokens, Slack tokens, generic API/Bearer tokens, database connection strings, and JWTs. Use `--skip-secret-scan` to bypass in trusted automation pipelines.

---

## Git Hook Integration

Install Smart Committer as a `prepare-commit-msg` hook so standard `git commit` invocations automatically receive an AI-drafted message:

```bash
smc hook install
# To remove:
smc hook uninstall
```

---

## Microservice REST API Server

Launch the FastAPI microservice daemon:

```bash
smc serve --host 127.0.0.1 --port 8000
```

OpenAPI / Swagger UI is served at `http://127.0.0.1:8000/docs`.

<details>
<summary>REST API Endpoints Reference</summary>

- `GET /api/v1/health` — Service health, active LLM provider, endpoint reachability, and listed models.
- `GET /api/v1/models` — List available models from the configured Ollama or OpenAI-compatible endpoint.
- `POST /api/v1/status` — Inspect eligible repository changes and security warnings.
- `POST /api/v1/preview` — Generate commit messages without mutating git history.
- `POST /api/v1/commit` — Generate messages, stage, commit, and optionally push.
- `POST /api/v1/generate` — Generate a commit message from a raw `diff_text` payload.

</details>

---

## Project Structure

```text
smart-committer/
├── .github/workflows/
│   ├── ci.yml                     # Lint, test, and Windows package smoke checks
│   └── release.yml                # Automated release: GitHub, PyPI, Scoop, Chocolatey
├── assets/
│   ├── smart-committer-icon.ico   # Windows application & installer icon
│   └── smart-committer-icon.png   # README & branding icon
├── manifests/k/Kennny7/SmartCommitter/0.1.0/
│   ├── Kennny7.SmartCommitter.yaml
│   ├── Kennny7.SmartCommitter.locale.en-US.yaml
│   └── Kennny7.SmartCommitter.installer.yaml
├── packaging/windows/
│   ├── build.ps1                  # PyInstaller, smoke test, zip, and Inno Setup builder
│   └── smart-committer.iss        # Inno Setup installer definition (with PATH & smc alias)
├── scripts/
│   └── build_executable.py        # Cross-platform PyInstaller build helper
├── src/smart_committer/
│   ├── cli.py                     # Terminal UI, progress bars, and execution modes
│   ├── config.py                  # Layered .env loader and provider configuration
│   ├── file_filter.py             # Pattern matching and default ignore rules
│   ├── git_service.py             # Git subprocess wrapper, grouping, and hooks
│   ├── logger.py                  # Per-project daily file logger
│   ├── main.py                    # CLI parser and entrypoint (`smart-committer` / `smc`)
│   ├── models.py                  # Enums and dataclasses
│   ├── ollama_service.py          # Unified Ollama & OpenAI /v1 parallel LLM service
│   ├── secret_scanner.py          # Credential and sensitive filename scanner
│   ├── server.py                  # FastAPI REST microservice daemon
│   └── utils.py                   # Diff and file content preview builders
├── tests/                         # Pytest unit test suite
├── .env.example                   # Environment template
├── docker-compose.yml             # App + Ollama container stack
├── Dockerfile                     # Multi-stage production container image
├── LICENSE                        # MIT License
├── pyproject.toml                 # Package metadata, scripts, and Ruff/Pytest config
└── smart-committer.spec           # PyInstaller specification
```

---

## Troubleshooting & FAQ

### `smart-committer` or `smc` is not recognized
- Install globally once: `uv tool install smart-committer` (or `uv tool install --editable .` from the repo), or install via Winget/Scoop/Chocolatey/Setup `.exe`.
- Ensure `%USERPROFILE%\.local\bin` (for `uv tool`) is in your Windows `PATH` and restart your terminal.

### Connecting to an OpenAI-compatible `/v1` server (`llama.cpp`, `vLLM`, `LM Studio`)
- Set `LLM_BASE_URL=http://<host>:<port>/v1` and `LLM_MODEL=<model-id>` (or `LLM_PROVIDER=openai`).
- Verify connectivity with `smc models`.

---

## License

This project is open-source software licensed under the [MIT License](LICENSE).
