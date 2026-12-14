import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import find_dotenv, load_dotenv


def _load_env_layers() -> None:
    """Load environment files in priority order without overwriting explicit shell vars."""
    cwd_env = find_dotenv(usecwd=True)
    if cwd_env:
        load_dotenv(cwd_env, override=False)

    user_env = Path.home() / ".smart-committer" / ".env"
    if user_env.is_file():
        load_dotenv(user_env, override=False)

    # Editable-install fallback so global `smc`/`smart-committer` works from any directory
    repo_env = Path(__file__).resolve().parents[2] / ".env"
    if repo_env.is_file():
        load_dotenv(repo_env, override=False)


_load_env_layers()


def _expand(p: str) -> Path:
    return Path(os.path.expanduser(p)).resolve()


def _env_str(*names: str, default: str = "") -> str:
    for name in names:
        val = os.getenv(name)
        if val is not None and val.strip():
            return val.strip()
    return default


def resolve_provider(base_url: str, provider: str = "auto", api_key: str = "") -> str:
    """Resolve effective LLM provider ('ollama' or 'openai') from config and URL."""
    norm = (provider or "auto").strip().lower()
    if norm in ("ollama", "openai", "openai-compatible", "v1"):
        return "ollama" if norm == "ollama" else "openai"

    url = (base_url or "").strip()
    parsed = urlparse(url)
    path = parsed.path.rstrip("/").lower()
    if path.endswith("/v1") or "/v1/" in path:
        return "openai"

    # Explicit OpenAI-style env vars without OLLAMA_HOST also indicate OpenAI-compatible
    if (
        (os.getenv("OPENAI_BASE_URL") or os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or api_key)
        and not os.getenv("OLLAMA_HOST")
    ):
        return "openai"

    return "ollama"


@dataclass
class Config:
    llm_provider: str = field(
        default_factory=lambda: _env_str("LLM_PROVIDER", default="auto").lower()
    )
    llm_base_url: str = field(
        default_factory=lambda: _env_str(
            "LLM_BASE_URL",
            "OPENAI_BASE_URL",
            "OLLAMA_HOST",
            default="http://localhost:11434",
        )
    )
    llm_model: str = field(
        default_factory=lambda: _env_str(
            "LLM_MODEL",
            "OPENAI_MODEL",
            "OLLAMA_MODEL",
            default="qwen2.5:7b",
        )
    )
    llm_api_key: str = field(
        default_factory=lambda: _env_str("LLM_API_KEY", "OPENAI_API_KEY", default="")
    )
    llm_timeout: float = field(
        default_factory=lambda: float(_env_str("LLM_TIMEOUT", default="120"))
    )
    llm_max_tokens: int = field(
        default_factory=lambda: int(_env_str("LLM_MAX_TOKENS", default="512"))
    )
    llm_reasoning_effort: str = field(
        default_factory=lambda: _env_str("LLM_REASONING_EFFORT", default="none").lower()
    )
    log_dir: Path = field(
        default_factory=lambda: _expand(_env_str("LOG_DIR", default="~/.smart-committer/logs"))
    )
    max_file_preview: int = field(
        default_factory=lambda: int(_env_str("MAX_FILE_PREVIEW", default="2500"))
    )
    max_diff_preview: int = field(
        default_factory=lambda: int(_env_str("MAX_DIFF_PREVIEW", default="3500"))
    )
    commit_mode: str = field(
        default_factory=lambda: _env_str("SMART_COMMITTER_MODE", default="single")
    )
    commit_style: str = field(
        default_factory=lambda: _env_str("SMART_COMMITTER_STYLE", default="conventional")
    )
    concurrency: int = field(
        default_factory=lambda: int(_env_str("SMART_COMMITTER_CONCURRENCY", default="4"))
    )
    secret_scan: bool = field(
        default_factory=lambda: _env_str("SMART_COMMITTER_SECRET_SCAN", default="true").lower()
        in ("1", "true", "yes")
    )
    server_host: str = field(
        default_factory=lambda: _env_str("SMART_COMMITTER_HOST", default="127.0.0.1")
    )
    server_port: int = field(
        default_factory=lambda: int(_env_str("SMART_COMMITTER_PORT", default="8000"))
    )

    @property
    def ollama_host(self) -> str:
        return self.llm_base_url

    @ollama_host.setter
    def ollama_host(self, value: str) -> None:
        self.llm_base_url = value

    @property
    def ollama_model(self) -> str:
        return self.llm_model

    @ollama_model.setter
    def ollama_model(self, value: str) -> None:
        self.llm_model = value

    @property
    def resolved_provider(self) -> str:
        return resolve_provider(self.llm_base_url, self.llm_provider, self.llm_api_key)

    def override(self, **kwargs) -> "Config":
        alias_map = {
            "ollama_host": "llm_base_url",
            "ollama_model": "llm_model",
        }
        for k, v in kwargs.items():
            if v is None:
                continue
            target = alias_map.get(k, k)
            if hasattr(self, target):
                setattr(self, target, v.strip() if isinstance(v, str) else v)
        return self
