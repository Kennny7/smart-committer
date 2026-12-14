import time
from unittest.mock import MagicMock, patch

from smart_committer.config import Config, resolve_provider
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
