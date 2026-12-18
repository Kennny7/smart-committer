import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from smart_committer import config as config_mod
from smart_committer.config import (
    Config,
    LLMEndpoint,
    parse_fallback_endpoints,
    resolve_provider,
)
from smart_committer.models import ChangeType, CommitStyle, FileChange
from smart_committer.ollama_service import OllamaService, _normalize_openai_base


def test_ollama_fallback():
    service = OllamaService("test-model", "http://localhost:11434", CommitStyle.CONVENTIONAL)
    change = FileChange(path="src/utils.py", status="M", change_type=ChangeType.MODIFIED)
    msg = service._fallback(change)
    assert msg == "chore: update utils.py"

    service_simple = OllamaService("test-model", "http://localhost:11434", CommitStyle.SIMPLE)
    msg_simple = service_simple._fallback(change)
    assert msg_simple == "Update utils.py"

    service_gitmoji = OllamaService("test-model", "http://localhost:11434", CommitStyle.GITMOJI)
    msg_gitmoji = service_gitmoji._fallback(change)
    assert msg_gitmoji == "[CHORE] update utils.py"

    added = FileChange(path="a/b/new_mod.py", status="??", change_type=ChangeType.ADDED)
    assert service._fallback(added) == "feat: add new_mod.py"


def test_clean_message_preserves_complete_sentences():
    service = OllamaService("test-model", "http://localhost:11434")
    raw = "```\nfeat(cli): add support for batch commits\n```"
    assert service._clean_message(raw) == "feat(cli): add support for batch commits"

    # Must NOT chop mid-word at 72 chars
    long_subject = (
        "feat(analytics): integrate real-time crime prediction streaming pipeline cleanly"
    )
    assert len(long_subject) == 80
    assert service._clean_message(long_subject) == long_subject

    # Extremely long (>100 chars) wraps at word boundary rather than cutting mid-word
    very_long = (
        "feat(pipeline): implement distributed streaming ingestion and real-time feature "
        "extraction for analytics service"
    )
    cleaned = service._clean_message(very_long)
    assert "\n\n" in cleaned
    first_line, body = cleaned.split("\n\n", 1)
    assert len(first_line) <= 100
    assert f"{first_line} {body}" == very_long


def test_clean_message_strips_thinking_and_preamble():
    service = OllamaService("Gemma-4-26B-A4B", "http://10.210.8.154:8080/v1")
    raw = (
        "<thought>Analyzing git diff for config changes...</thought>\n"
        "Commit message: feat(config): support OpenAI /v1 endpoints"
    )
    assert service._clean_message(raw) == "feat(config): support OpenAI /v1 endpoints"


def test_provider_detection_and_openai_url():
    assert resolve_provider("http://10.210.8.154:8080/v1") == "openai"
    assert resolve_provider("http://localhost:11434") == "ollama"
    assert resolve_provider("http://10.210.8.154:8080", provider="openai") == "openai"
    assert _normalize_openai_base("http://10.210.8.154:8080/v1/") == "http://10.210.8.154:8080/v1"
    assert _normalize_openai_base("http://10.210.8.154:8080") == "http://10.210.8.154:8080/v1"


def test_openai_health_check_and_generation():
    mock_models_resp = MagicMock()
    mock_models_resp.json.return_value = {"data": [{"id": "Gemma-4-26B-A4B"}]}
    mock_models_resp.raise_for_status.return_value = None

    mock_chat_resp = MagicMock()
    mock_chat_resp.json.return_value = {
        "choices": [{"message": {"content": "feat(api): add OpenAI v1 client support"}}]
    }
    mock_chat_resp.raise_for_status.return_value = None

    with patch("smart_committer.ollama_service.httpx.Client") as mock_client_cls:
        client_inst = mock_client_cls.return_value
        client_inst.__enter__.return_value = client_inst
        client_inst.get.return_value = mock_models_resp
        client_inst.post.return_value = mock_chat_resp

        models = OllamaService.health_check("http://10.210.8.154:8080/v1")
        assert models == ["Gemma-4-26B-A4B"]

        service = OllamaService("Gemma-4-26B-A4B", "http://10.210.8.154:8080/v1")
        assert service.provider == "openai"
        change = FileChange(
            path="src/client.py",
            status="M",
            change_type=ChangeType.MODIFIED,
            content_preview="+ def call(): ...",
        )
        msg = service.generate_message(change)
        assert msg == "feat(api): add OpenAI v1 client support"


def test_generate_parallel_is_concurrent_and_preserves_order():
    service = OllamaService("test-model", "http://localhost:11434")
    changes = [
        FileChange(path=f"file_{i}.py", status="M", change_type=ChangeType.MODIFIED)
        for i in range(6)
    ]

    def slow_gen(change: FileChange) -> str:
        # Reverse sleep slightly to exercise out-of-order completion
        idx = int(change.path.split("_")[1].split(".")[0])
        time.sleep(0.15 if idx % 2 == 0 else 0.12)
        return f"chore: update {change.path}"

    service.generate_message = slow_gen  # type: ignore[method-assign]

    start = time.perf_counter()
    results = service.generate_parallel(changes, max_workers=3)
    elapsed = time.perf_counter() - start

    assert results == [f"chore: update file_{i}.py" for i in range(6)]
    # 6 items * ~0.135s sequentially would be ~0.81s; with 3 workers ~0.30s
    assert elapsed < 0.65


def test_config_legacy_ollama_v1_env(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("OLLAMA_HOST", "http://10.210.8.154:8080/v1")
    monkeypatch.setenv("OLLAMA_MODEL", "Gemma-4-26B-A4B ")

    cfg = Config()
    assert cfg.llm_base_url == "http://10.210.8.154:8080/v1"
    assert cfg.llm_model == "Gemma-4-26B-A4B"
    assert cfg.resolved_provider == "openai"


def test_openai_retries_without_reasoning_effort_on_400():
    bad_resp = MagicMock(status_code=400)
    ok_resp = MagicMock(status_code=200)
    ok_resp.json.return_value = {
        "choices": [{"message": {"content": "fix(auth): validate refresh token expiry"}}]
    }
    ok_resp.raise_for_status.return_value = None

    service = OllamaService("some-model", "http://10.210.8.154:8080/v1", reasoning_effort="none")
    mock_client = MagicMock()
    mock_client.post.side_effect = [bad_resp, ok_resp]
    service._thread_local.http_client = mock_client

    change = FileChange(
        path="src/auth.py",
        status="M",
        change_type=ChangeType.MODIFIED,
        content_preview="+ check_expiry()",
    )
    msg = service.generate_message(change)
    assert msg == "fix(auth): validate refresh token expiry"
    assert not service._reasoning_effort_supported
    first_payload = mock_client.post.call_args_list[0].kwargs["json"]
    second_payload = mock_client.post.call_args_list[1].kwargs["json"]
    assert first_payload["reasoning_effort"] == "none"
    assert "reasoning_effort" not in second_payload
    assert "\n\n" not in first_payload.get("stop", [])


def test_parse_fallback_endpoints_and_deduplication(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_BASE_URL", "http://10.210.9.107:8000/v1")
    monkeypatch.setenv("LLM_MODEL", "qwen38")
    monkeypatch.setenv("LLM_API_KEY", "sk-test")
    monkeypatch.setenv(
        "LLM_FALLBACK_ENDPOINTS",
        "http://10.210.9.107:8000/v1/|qwen38, "
        "http://10.210.8.28:8080/v1|google/gemma-4-26B-A4B-it-qat-q4_0-gguf, "
        "not-a-url|bad-model, "
        "http://127.0.0.1:11434|qwen2.5:7b",
    )

    cfg = Config()
    eps = cfg.endpoint_candidates
    assert len(eps) == 3
    assert eps[0].base_url == "http://10.210.9.107:8000/v1"
    assert eps[0].model == "qwen38"
    assert eps[1].base_url == "http://10.210.8.28:8080/v1"
    assert eps[1].provider == "openai"
    assert eps[1].api_key == "sk-test"
    assert eps[2].base_url == "http://127.0.0.1:11434"
    assert eps[2].provider == "ollama"
    assert eps[2].api_key == ""

    # Explicit CLI host/model override clears env fallbacks so tests hit the target server
    cfg.override(llm_base_url="http://custom:8080/v1")
    assert len(cfg.endpoint_candidates) == 1
    assert cfg.endpoint_candidates[0].base_url == "http://custom:8080/v1"

    assert parse_fallback_endpoints("") == []


def test_env_precedence_skips_unrelated_cwd_dotenv(tmp_path: Path, monkeypatch):
    fake_home = tmp_path / "home"
    user_env = fake_home / ".smart-committer" / ".env"
    user_env.parent.mkdir(parents=True)
    fake_pkg_file = tmp_path / "repo" / "src" / "smart_committer" / "config.py"
    fake_pkg_file.parent.mkdir(parents=True)
    fake_pkg_file.write_text("", encoding="utf-8")
    repo_env = tmp_path / "repo" / ".env"
    other_project = tmp_path / "other_project"
    other_project.mkdir()
    cwd_env = other_project / ".env"
    cwd_env.write_text(
        "LLM_BASE_URL=http://wrong-project:8000/v1\n"
        "LLM_MODEL=wrong-model\n"
        "LLM_API_KEY=leaked-key\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(config_mod.Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(config_mod, "__file__", str(fake_pkg_file))
    monkeypatch.chdir(other_project)

    for var in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    # Case 1: repo .env exists -> ignores unrelated cwd .env (no model override or key leak)
    repo_env.write_text("LLM_BASE_URL=http://repo:8000/v1\nLLM_MODEL=repo-model\n", encoding="utf-8")
    config_mod._load_env_layers()
    assert config_mod.os.getenv("LLM_BASE_URL") == "http://repo:8000/v1"
    assert config_mod.os.getenv("LLM_MODEL") == "repo-model"
    assert config_mod.os.getenv("LLM_API_KEY") is None
    assert config_mod.get_loaded_env_files() == [repo_env.resolve()]

    # Case 2: user ~/.smart-committer/.env beats repo .env and still ignores cwd .env
    for var in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    user_env.write_text("LLM_BASE_URL=http://user:8000/v1\nLLM_MODEL=user-model\n", encoding="utf-8")
    config_mod._load_env_layers()
    assert config_mod.os.getenv("LLM_BASE_URL") == "http://user:8000/v1"
    assert config_mod.os.getenv("LLM_MODEL") == "user-model"
    assert config_mod.get_loaded_env_files() == [user_env.resolve(), repo_env.resolve()]

    # Case 3: explicit shell env var wins over both user and repo .env
    monkeypatch.setenv("LLM_MODEL", "shell-model")
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    config_mod._load_env_layers()
    assert config_mod.os.getenv("LLM_MODEL") == "shell-model"
    assert config_mod.os.getenv("LLM_BASE_URL") == "http://user:8000/v1"

    # Case 4: neither user nor repo .env exists -> cwd .env still works for standalone installs
    user_env.unlink()
    repo_env.unlink()
    for var in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    config_mod._load_env_layers()
    assert config_mod.os.getenv("LLM_BASE_URL") == "http://wrong-project:8000/v1"
    assert config_mod.os.getenv("LLM_MODEL") == "wrong-model"
    assert config_mod.get_loaded_env_files() == [cwd_env.resolve()]


def test_select_healthy_endpoint_failover_and_mismatch():
    ep1 = LLMEndpoint("http://dead:8000/v1", "qwen38", provider="openai")
    ep2 = LLMEndpoint("http://mismatch:8080/v1", "expected-model", provider="openai")
    ep3 = LLMEndpoint("http://good:8080/v1", "gemma-4", provider="openai")

    def fake_health(host, provider="auto", api_key="", timeout=10.0):
        if host == ep1.base_url:
            raise RuntimeError("connection refused")
        if host == ep2.base_url:
            return ["other-model"]
        return ["gemma-4"]

    with patch.object(OllamaService, "health_check", side_effect=fake_health):
        selected, models, skipped = OllamaService.select_healthy_endpoint(
            [ep1, ep2, ep3], timeout=2.0
        )
        assert selected == ep3
        assert models == ["gemma-4"]
        assert len(skipped) == 2

        # When none match their advertised model, pick the first reachable mismatch
        fallback, fb_models, fb_skipped = OllamaService.select_healthy_endpoint(
            [ep1, ep2], timeout=2.0
        )
        assert fallback == ep2
        assert fb_models == ["other-model"]
        assert len(fb_skipped) == 1

        # When all endpoints are unreachable, raise RuntimeError with details
        with pytest.raises(RuntimeError, match="All configured LLM endpoints are unreachable"):
            OllamaService.select_healthy_endpoint([ep1], timeout=2.0)


def test_select_healthy_endpoint_fills_empty_model():
    ep = LLMEndpoint("http://auto:8080/v1", "", provider="openai")
    with patch.object(OllamaService, "health_check", return_value=["served-model"]):
        selected, models, skipped = OllamaService.select_healthy_endpoint([ep], timeout=2.0)
        assert selected.model == "served-model"
        assert models == ["served-model"]
        assert skipped == []


def test_runtime_failover_promotes_healthy_fallback():
    fb1 = LLMEndpoint("http://backup-1:8080/v1", "gemma-4", provider="openai")
    fb2 = LLMEndpoint("http://backup-2:8080/v1", "qwen-backup", provider="openai")
    service = OllamaService(
        "qwen38",
        "http://primary:8000/v1",
        provider="openai",
        fallback_endpoints=[fb1, fb2],
    )

    fail_resp = MagicMock()
    fail_resp.status_code = 503
    fail_resp.raise_for_status.side_effect = RuntimeError("503 unavailable")

    empty_resp = MagicMock()
    empty_resp.status_code = 200
    empty_resp.raise_for_status.return_value = None
    empty_resp.json.return_value = {"choices": [{"message": {"content": ""}}]}

    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.raise_for_status.return_value = None
    ok_resp.json.return_value = {
        "choices": [{"message": {"content": "fix(config): handle endpoint failover"}}]
    }

    mock_client = MagicMock()
    mock_client.post.side_effect = [fail_resp, empty_resp, ok_resp]
    service._thread_local.http_client = mock_client

    change = FileChange(
        path="src/config.py",
        status="M",
        change_type=ChangeType.MODIFIED,
        content_preview="+ parse_fallback_endpoints()",
    )
    msg = service.generate_message(change)
    assert msg == "fix(config): handle endpoint failover"
    assert service.host == "http://backup-2:8080/v1"
    assert service.model == "qwen-backup"

    # Subsequent failure across all endpoints returns static commit fallback
    mock_client.post.side_effect = RuntimeError("all down")
    assert service.generate_message(change) == "chore: update config.py"
