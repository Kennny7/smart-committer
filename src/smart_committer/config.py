import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import find_dotenv, load_dotenv

_logger = logging.getLogger("smart_committer.config")
_LOADED_ENV_FILES: list[Path] = []


def _load_env_layers() -> None:
    """Load environment files in priority order without overwriting explicit shell vars.

    Priority (highest to lowest):
      1. Explicit shell environment variables (preserved via override=False)
      2. Global user config (~/.smart-committer/.env)
      3. Editable-install repository config (<smart-committer>/.env)
      4. CWD / parent .env ONLY when neither (2) nor (3) exists, so running `smc`
         inside another project (e.g. an app with its own .env) cannot silently
         override smart-committer's LLM configuration or leak its API keys.
    """
    _LOADED_ENV_FILES.clear()
    seen: set[Path] = set()

    def _try_load(path: Path) -> bool:
        resolved = path.resolve()
        if resolved in seen or not resolved.is_file():
            return False
        load_dotenv(resolved, override=False)
        seen.add(resolved)
        _LOADED_ENV_FILES.append(resolved)
        return True

    user_loaded = _try_load(Path.home() / ".smart-committer" / ".env")
    # Editable-install config so global `smc`/`smart-committer` works from any directory
    repo_loaded = _try_load(Path(__file__).resolve().parents[2] / ".env")

    if not user_loaded and not repo_loaded:
        cwd_env = find_dotenv(usecwd=True)
        if cwd_env:
            _try_load(Path(cwd_env))


def get_loaded_env_files() -> list[Path]:
    """Return the .env files loaded during startup, in priority order."""
    return list(_LOADED_ENV_FILES)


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


@dataclass(frozen=True)
class LLMEndpoint:
    base_url: str
    model: str
    provider: str = "auto"
    api_key: str = ""

    @property
    def resolved_provider(self) -> str:
        return resolve_provider(self.base_url, self.provider, self.api_key)

    @property
    def key(self) -> tuple[str, str]:
        return (self.base_url.strip().rstrip("/").lower(), self.model.strip().lower())


def _infer_fallback_provider(base_url: str) -> str:
    parsed = urlparse(base_url)
    path = parsed.path.rstrip("/").lower()
    if path.endswith("/v1") or "/v1/" in path:
        return "openai"
    if parsed.port == 11434:
        return "ollama"
    return "auto"


def parse_fallback_endpoints(
    raw: str,
    api_key: str = "",
) -> list[LLMEndpoint]:
    """Parse comma-separated `url|model` fallback entries into LLMEndpoint objects."""
    if not raw or not raw.strip():
        return []

    endpoints: list[LLMEndpoint] = []
    for entry in raw.split(","):
        item = entry.strip()
        if not item:
            continue
        if "|" in item:
            url_part, model_part = item.split("|", 1)
        else:
            url_part, model_part = item, ""

        base_url = url_part.strip().rstrip("/")
        model = model_part.strip()
        parsed = urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            _logger.warning("Ignoring invalid LLM fallback endpoint entry: %r", item)
            continue

        provider = _infer_fallback_provider(base_url)
        effective_key = api_key.strip() if provider == "openai" else ""
        endpoints.append(
            LLMEndpoint(
                base_url=base_url,
                model=model,
                provider=provider,
                api_key=effective_key,
            )
        )
    return endpoints


def deduplicate_endpoints(endpoints: list[LLMEndpoint]) -> list[LLMEndpoint]:
    """Preserve priority order while removing duplicate (base_url, model) entries."""
    seen: set[tuple[str, str]] = set()
    unique: list[LLMEndpoint] = []
    for ep in endpoints:
        if ep.key in seen:
            continue
        seen.add(ep.key)
        unique.append(ep)
    return unique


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
    llm_fallback_endpoints: str = field(
        default_factory=lambda: _env_str("LLM_FALLBACK_ENDPOINTS", default="")
    )
    llm_health_timeout: float = field(
        default_factory=lambda: float(_env_str("LLM_HEALTH_TIMEOUT", default="5"))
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

    @property
    def endpoint_candidates(self) -> list[LLMEndpoint]:
        """Return deduplicated [primary, *fallbacks] endpoints in priority order."""
        primary = LLMEndpoint(
            base_url=self.llm_base_url.strip().rstrip("/"),
            model=self.llm_model.strip(),
            provider=self.llm_provider,
            api_key=self.llm_api_key.strip(),
        )
        fallbacks = parse_fallback_endpoints(
            self.llm_fallback_endpoints,
            api_key=self.llm_api_key,
        )
        return deduplicate_endpoints([primary, *fallbacks])

    def override(self, **kwargs) -> "Config":
        alias_map = {
            "ollama_host": "llm_base_url",
            "ollama_model": "llm_model",
        }
        explicit_target = False
        explicit_fallbacks = False
        for k, v in kwargs.items():
            if v is None:
                continue
            target = alias_map.get(k, k)
            if target in ("llm_base_url", "llm_model"):
                explicit_target = True
            if target == "llm_fallback_endpoints":
                explicit_fallbacks = True
            if hasattr(self, target):
                setattr(self, target, v.strip() if isinstance(v, str) else v)
        if explicit_target and not explicit_fallbacks:
            # Explicit CLI host/model override should not silently redirect to env fallbacks
            self.llm_fallback_endpoints = ""
        return self
