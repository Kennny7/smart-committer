import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse

import httpx
import ollama

from .config import LLMEndpoint, deduplicate_endpoints, resolve_provider
from .logger import get_logger
from .models import ChangeType, CommitGroup, CommitStyle, FileChange

logger = get_logger(__name__)

_PROMPT_SINGLE_CONVENTIONAL = """You are a senior engineer writing a git commit message for a single file change.

File: {path} (filename: {filename})
Change type: {change_type}
{context}

Strict rules:
- Summarize WHAT actually changed and WHY based on the diff or content (added functions, bug fixes, config options, CI steps, tests, dependencies, etc.).
- NEVER write generic messages like "update {filename}" or include the full file path in the commit message.
- Format: <type>(<scope>): <concise description of the change>
- Allowed types: feat, fix, docs, style, refactor, test, chore, build, ci, perf
- Keep <scope> short (e.g. module, folder, or component name, not a directory path).
- Keep it concise (ideally <= 72 characters) on ONE complete line; never end mid-word or mid-sentence.
- Output ONLY the commit message. No quotes, no markdown, no conversational text.

Commit message:"""

_PROMPT_SINGLE_SIMPLE = """You are a software engineer writing a clean, direct, imperative git commit message.

File: {path} (filename: {filename})
Change type: {change_type}
{context}

Strict rules:
- Summarize WHAT actually changed based on the diff or content.
- NEVER write generic messages like "Update {filename}" or repeat the full file path.
- Start with an imperative verb (e.g. Add, Fix, Configure, Refactor, Remove).
- Keep it concise (ideally <= 72 characters) on ONE complete line; never end mid-word or mid-sentence.
- Output ONLY the commit message. No quotes, no markdown, no explanation.

Commit message:"""

_PROMPT_SINGLE_GITMOJI = """You are a developer writing a git commit message with text tags.

File: {path} (filename: {filename})
Change type: {change_type}
{context}

Strict rules:
- Summarize WHAT actually changed based on the diff or content.
- NEVER write generic messages like "update {filename}" or repeat the full file path.
- Format: [<TAG>] <concise description of the change>
- Allowed tags: [FEAT], [FIX], [DOCS], [STYLE], [REFACTOR], [TEST], [CHORE], [PERF], [BUILD], [CI]
- Keep it concise (ideally <= 72 characters) on ONE complete line; never end mid-word or mid-sentence.
- Output ONLY the commit message. No quotes, no markdown.

Commit message:"""

_PROMPT_BATCH_CONVENTIONAL = """You are a lead architect writing an atomic git commit message for multiple related changes.

Summary of changes:
{context}

Strict rules:
- Summarize the actual features, fixes, or refactors shown in the diffs.
- Output ONLY the complete commit message. No quotes, no markdown, no preamble.
- Line 1: <type>(<scope>): <high-level summary> (concise, complete sentence)
- Allowed types: feat, fix, docs, style, refactor, test, chore, build, ci, perf
- Optional body: list 2 to 4 bullet points starting with '- ' detailing key updates.

Commit message:"""

_FALLBACK_TYPES = {
    ChangeType.ADDED: "feat",
    ChangeType.MODIFIED: "chore",
    ChangeType.DELETED: "chore",
    ChangeType.RENAMED: "refactor",
}

_FALLBACK_VERBS = {
    ChangeType.ADDED: "add",
    ChangeType.MODIFIED: "update",
    ChangeType.DELETED: "remove",
    ChangeType.RENAMED: "rename",
}

_THINK_TAG_RE = re.compile(
    r"<(?:think|thought|\|thought\|)>.*?</(?:think|thought|\|thought\|)>",
    re.DOTALL | re.IGNORECASE,
)
_PREAMBLE_RE = re.compile(
    r"^(?:commit message|suggested commit message|here is the commit message)\s*:\s*",
    re.IGNORECASE,
)


def _normalize_openai_base(host: str) -> str:
    base = host.strip().rstrip("/")
    parsed = urlparse(base)
    path = parsed.path.rstrip("/").lower()
    if path.endswith("/v1"):
        return base
    return f"{base}/v1"


def model_matches(target_model: str, available: list[str], provider: str) -> bool:
    """Return True when target_model is present in the endpoint's listed models."""
    if not target_model or not available:
        return True
    if target_model in available:
        return True
    return provider == "openai" and any(target_model.lower() in m.lower() for m in available)


class OllamaService:
    def __init__(
        self,
        model: str,
        host: str,
        style: CommitStyle = CommitStyle.CONVENTIONAL,
        provider: str = "auto",
        api_key: str = "",
        timeout: float = 120.0,
        max_tokens: int = 512,
        reasoning_effort: str = "none",
        fallback_endpoints: list[LLMEndpoint] | None = None,
        health_timeout: float = 5.0,
    ):
        self.model = model.strip()
        self.host = host.strip()
        self.style = style
        self.api_key = api_key.strip()
        self.timeout = timeout
        self.health_timeout = health_timeout
        self.max_tokens = max_tokens
        self.reasoning_effort = (reasoning_effort or "").strip().lower()
        self.provider = resolve_provider(self.host, provider, self.api_key)
        self._thread_local = threading.local()
        self._endpoint_lock = threading.Lock()
        self._reasoning_effort_map: dict[tuple[str, str], bool] = {}

        primary_ep = LLMEndpoint(
            base_url=self.host.rstrip("/"),
            model=self.model,
            provider=provider,
            api_key=self.api_key,
        )
        self._endpoints = deduplicate_endpoints([primary_ep, *(fallback_endpoints or [])])
        self._active_index = 0

        if self.provider == "ollama":
            self._default_ollama_client = ollama.Client(host=self.host, timeout=self.timeout)
            self.client = self._default_ollama_client
        else:
            self._default_ollama_client = None
            self.client = None

    @property
    def active_endpoint(self) -> LLMEndpoint:
        with self._endpoint_lock:
            return self._endpoints[self._active_index]

    @property
    def _reasoning_effort_supported(self) -> bool:
        key = self.active_endpoint.key
        return self._reasoning_effort_map.get(key, True)

    @_reasoning_effort_supported.setter
    def _reasoning_effort_supported(self, value: bool) -> None:
        self._reasoning_effort_map[self.active_endpoint.key] = value

    def _get_ollama_client(self, host: str | None = None) -> ollama.Client:
        # Honor externally injected/mocked self.client in tests
        target_host = (host or self.host).strip()
        if (
            self.client is not None
            and self.client is not self._default_ollama_client
            and target_host.rstrip("/") == self.host.rstrip("/")
        ):
            return self.client
        clients: dict[str, ollama.Client] | None = getattr(
            self._thread_local, "ollama_clients", None
        )
        if clients is None:
            clients = {}
            self._thread_local.ollama_clients = clients
        client = clients.get(target_host)
        if client is None:
            client = ollama.Client(host=target_host, timeout=self.timeout)
            clients[target_host] = client
        return client

    def _get_http_client(self) -> httpx.Client:
        client = getattr(self._thread_local, "http_client", None)
        if client is None:
            connect_timeout = min(self.timeout, self.health_timeout)
            client = httpx.Client(
                timeout=httpx.Timeout(timeout=self.timeout, connect=connect_timeout),
                limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
            )
            self._thread_local.http_client = client
        return client

    @staticmethod
    def health_check(
        host: str,
        provider: str = "auto",
        api_key: str = "",
        timeout: float = 10.0,
    ) -> list[str]:
        clean_host = host.strip()
        effective = resolve_provider(clean_host, provider, api_key)

        if effective == "openai":
            base_url = _normalize_openai_base(clean_host)
            url = f"{base_url}/models"
            headers = {"User-Agent": "smart-committer"}
            if api_key.strip():
                headers["Authorization"] = f"Bearer {api_key.strip()}"
            try:
                with httpx.Client(timeout=timeout) as client:
                    resp = client.get(url, headers=headers)
                    resp.raise_for_status()
                    data = resp.json()
            except Exception as e:
                raise RuntimeError(
                    f"Cannot reach OpenAI-compatible endpoint at {base_url}: {e}"
                ) from e
            models = data.get("data", [])
            return [m.get("id", "") for m in models if isinstance(m, dict) and m.get("id")]

        url = clean_host.rstrip("/") + "/api/tags"
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.get(url, headers={"User-Agent": "smart-committer"})
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            raise RuntimeError(f"Cannot reach Ollama at {clean_host}: {e}") from e
        return [m.get("name") or m.get("model", "") for m in data.get("models", [])]

    @staticmethod
    def select_healthy_endpoint(
        endpoints: list[LLMEndpoint],
        timeout: float = 5.0,
    ) -> tuple[LLMEndpoint, list[str], list[tuple[LLMEndpoint, str]]]:
        """Probe endpoints in priority order and return the first healthy match.

        Returns (selected_endpoint, available_models, skipped_endpoints).
        Prefers an endpoint that both responds and advertises its configured model;
        falls back to the first reachable endpoint if none advertise an exact match.
        """
        if not endpoints:
            raise RuntimeError("No LLM endpoints configured.")

        skipped: list[tuple[LLMEndpoint, str]] = []
        first_mismatch: tuple[LLMEndpoint, list[str], int] | None = None

        for ep in endpoints:
            try:
                available = OllamaService.health_check(
                    ep.base_url,
                    provider=ep.provider,
                    api_key=ep.api_key,
                    timeout=timeout,
                )
            except RuntimeError as e:
                skipped.append((ep, str(e)))
                continue

            resolved = ep
            if not ep.model and available:
                resolved = LLMEndpoint(
                    base_url=ep.base_url,
                    model=available[0],
                    provider=ep.provider,
                    api_key=ep.api_key,
                )

            if not available or model_matches(
                resolved.model, available, resolved.resolved_provider
            ):
                return resolved, available, skipped

            reason = (
                f"model '{resolved.model}' not listed by {resolved.base_url} "
                f"(available: {', '.join(available)})"
            )
            if first_mismatch is None:
                first_mismatch = (resolved, available, len(skipped))
            skipped.append((resolved, reason))

        if first_mismatch is not None:
            fallback_ep, fallback_models, mismatch_idx = first_mismatch
            return fallback_ep, fallback_models, skipped[:mismatch_idx]

        details = "; ".join(f"{ep.base_url} ({ep.model or 'auto'}): {err}" for ep, err in skipped)
        raise RuntimeError(f"All configured LLM endpoints are unreachable: {details}")

    def _generate_raw(
        self,
        prompt: str,
        max_tokens: int,
        stop: list[str] | None = None,
        endpoint: LLMEndpoint | None = None,
    ) -> str:
        ep = endpoint or self.active_endpoint
        ep_provider = ep.resolved_provider
        ep_key = ep.key
        if ep_provider == "openai":
            base_url = _normalize_openai_base(ep.base_url)
            url = f"{base_url}/chat/completions"
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "smart-committer",
            }
            if ep.api_key:
                headers["Authorization"] = f"Bearer {ep.api_key}"

            payload: dict[str, object] = {
                "model": ep.model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a precise git commit message generator. "
                            "Reply with ONLY the complete commit message and no markdown fences or preamble."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.2,
                "max_tokens": max_tokens,
            }
            if stop:
                payload["stop"] = stop
            if (
                self._reasoning_effort_map.get(ep_key, True)
                and self.reasoning_effort
                and self.reasoning_effort != "auto"
            ):
                payload["reasoning_effort"] = self.reasoning_effort

            client = self._get_http_client()
            resp = client.post(url, json=payload, headers=headers)
            if resp.status_code in (400, 422) and "reasoning_effort" in payload:
                # Retry cleanly if server rejects reasoning_effort parameter
                self._reasoning_effort_map[ep_key] = False
                retry_payload = {k: v for k, v in payload.items() if k != "reasoning_effort"}
                resp = client.post(url, json=retry_payload, headers=headers)

            resp.raise_for_status()
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                return ""
            message = choices[0].get("message") or {}
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content

            # If reasoning consumed max_tokens without emitting content, retry with larger budget
            if message.get("reasoning_content") and max_tokens < 1024:
                payload.pop("reasoning_effort", None)
                payload["max_tokens"] = 1024
                retry_resp = client.post(url, json=payload, headers=headers)
                retry_resp.raise_for_status()
                retry_choices = retry_resp.json().get("choices") or []
                if retry_choices:
                    retry_content = (retry_choices[0].get("message") or {}).get("content")
                    if isinstance(retry_content, str) and retry_content.strip():
                        return retry_content

            text = choices[0].get("text")
            return text if isinstance(text, str) else ""

        client = self._get_ollama_client(ep.base_url)
        options: dict[str, object] = {
            "temperature": 0.2,
            "num_predict": max_tokens,
        }
        if stop:
            options["stop"] = stop
        resp = client.generate(
            model=ep.model,
            prompt=prompt,
            options=options,
        )
        raw = (
            resp["response"]
            if isinstance(resp, dict)
            else getattr(resp, "response", "")
        )
        return raw or ""

    def _call_with_failover(
        self,
        prompt: str,
        max_tokens: int,
        stop: list[str] | None = None,
    ) -> str:
        """Call the active endpoint, failing over cleanly across configured fallbacks."""
        with self._endpoint_lock:
            start_idx = self._active_index
            endpoints = list(self._endpoints)

        total = len(endpoints)
        if total == 1:
            raw = self._generate_raw(prompt, max_tokens=max_tokens, stop=stop, endpoint=endpoints[0])
            return self._clean_message(raw)

        last_error: Exception | None = None
        for offset in range(total):
            idx = (start_idx + offset) % total
            ep = endpoints[idx]
            try:
                raw = self._generate_raw(prompt, max_tokens=max_tokens, stop=stop, endpoint=ep)
                msg = self._clean_message(raw)
                if msg:
                    if idx != start_idx:
                        with self._endpoint_lock:
                            if self._active_index == start_idx:
                                self._active_index = idx
                                self.host = ep.base_url
                                self.model = ep.model
                                self.provider = ep.resolved_provider
                                self.api_key = ep.api_key
                        logger.warning(
                            "Switched active LLM to fallback %s (%s)", ep.model, ep.base_url
                        )
                    return msg
                if offset < total - 1:
                    logger.warning(
                        "LLM endpoint %s (%s) returned empty response; trying fallback",
                        ep.base_url,
                        ep.model,
                    )
            except Exception as e:
                last_error = e
                if offset < total - 1:
                    logger.warning(
                        "LLM endpoint %s (%s) failed (%s); trying fallback",
                        ep.base_url,
                        ep.model,
                        e,
                    )

        if last_error is not None:
            raise last_error
        return ""

    def _clean_message(self, raw: str) -> str:
        text = _THINK_TAG_RE.sub("", raw or "").strip()
        raw_lines = text.splitlines()
        filtered_lines = [
            line.strip()
            for line in raw_lines
            if line.strip() and not line.strip().startswith("```")
        ]
        if not filtered_lines:
            return ""

        first_line = _PREAMBLE_RE.sub("", filtered_lines[0]).strip()
        subject = first_line.lstrip("#* ").strip('`"\'')
        if subject.startswith("- "):
            subject = subject[2:].strip()
        if not subject:
            return ""

        if len(filtered_lines) > 1:
            body_lines = [
                line.strip("`")
                for line in filtered_lines[1:]
                if line.strip()
            ]
            if body_lines and (
                body_lines[0].startswith("-")
                or body_lines[0].startswith("*")
                or len(body_lines) > 1
            ):
                body = "\n".join(body_lines)
                return f"{subject}\n\n{body}"

        # Preserve complete words/sentences; only wrap onto body if exceedingly long
        if len(subject) > 100:
            split_at = subject.rfind(" ", 0, 100)
            if split_at > 30:
                head = subject[:split_at].rstrip()
                tail = subject[split_at:].strip()
                if tail:
                    return f"{head}\n\n{tail}"

        return subject

    def generate_message(self, change: FileChange) -> str:
        context = (
            f"Diff / content preview:\n{change.content_preview}"
            if change.content_preview
            else ""
        )

        if self.style == CommitStyle.SIMPLE:
            template = _PROMPT_SINGLE_SIMPLE
        elif self.style == CommitStyle.GITMOJI:
            template = _PROMPT_SINGLE_GITMOJI
        else:
            template = _PROMPT_SINGLE_CONVENTIONAL

        filename = Path(change.path).name or change.path
        prompt = template.format(
            path=change.path,
            filename=filename,
            change_type=change.change_type.value,
            context=context,
        )

        try:
            # Never pass "\n\n" in stop sequences: thinking models emit "\n\n" inside reasoning blocks
            msg = self._call_with_failover(
                prompt,
                max_tokens=max(self.max_tokens, 512),
                stop=["```"],
            )
        except Exception as e:
            logger.warning("LLM call failed for %s: %s", change.path, e)
            return self._fallback(change)

        if not msg:
            logger.warning("LLM returned empty commit message for %s; using fallback", change.path)
            return self._fallback(change)
        return msg

    def generate_batch_message(self, context_summary: str, scope_hint: str | None = None) -> str:
        prompt = _PROMPT_BATCH_CONVENTIONAL.format(context=context_summary)
        try:
            msg = self._call_with_failover(
                prompt,
                max_tokens=max(self.max_tokens, 768),
                stop=["```"],
            )
            if msg:
                return msg
            logger.warning("LLM returned empty batch commit message; using fallback")
        except Exception as e:
            logger.warning("LLM batch generation failed: %s", e)

        scope = scope_hint or "project"
        return f"chore({scope}): update project files and dependencies"

    def generate_group_message(self, group: CommitGroup, preview: str) -> str:
        prompt = (
            f"You are a developer committing changes to scope '{group.scope}'.\n"
            f"Files in this group ({len(group.files)}):\n"
            + "\n".join(f"- {f.path}" for f in group.files[:15])
            + f"\n\nContext preview:\n{preview}\n\n"
            + "Strict rules:\n"
            + "- Summarize WHAT changed in these files.\n"
            + f"- Format: <type>({group.scope}): <short description>\n"
            + "- Allowed types: feat, fix, docs, style, refactor, test, chore, perf\n"
            + "- Keep it concise (ideally <= 72 characters) on one complete line; never end mid-word.\n"
            + "- Output ONLY the complete commit message."
        )
        try:
            msg = self._call_with_failover(
                prompt,
                max_tokens=max(self.max_tokens, 512),
                stop=["```"],
            )
            if msg:
                return msg
            logger.warning("LLM returned empty group message for %s; using fallback", group.scope)
        except Exception as e:
            logger.warning("LLM group generation failed for %s: %s", group.scope, e)

        return f"chore({group.scope}): update {len(group.files)} file(s)"

    def generate_parallel(
        self,
        changes: list[FileChange],
        max_workers: int = 4,
        on_progress: Callable[[int, int, FileChange, str], None] | None = None,
        prepare_change: Callable[[FileChange], None] | None = None,
        on_start: Callable[[int, FileChange], None] | None = None,
    ) -> list[str]:
        """Generate messages for candidates concurrently using a thread pool."""
        if not changes:
            return []

        results: list[str] = [""] * len(changes)
        total = len(changes)
        workers = max(1, min(max_workers, total))
        active_lock = threading.Lock()
        active_count = 0

        def _process(idx: int, change: FileChange) -> str:
            nonlocal active_count
            with active_lock:
                active_count += 1
                current_active = active_count
            if on_start:
                on_start(current_active, change)
            try:
                if prepare_change is not None and not change.content_preview:
                    prepare_change(change)
                return self.generate_message(change)
            finally:
                with active_lock:
                    active_count -= 1

        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_index = {
                executor.submit(_process, idx, change): idx
                for idx, change in enumerate(changes)
            }

            for completed_count, future in enumerate(as_completed(future_to_index), 1):
                idx = future_to_index[future]
                change = changes[idx]
                try:
                    msg = future.result()
                except Exception as e:
                    logger.warning("Error generating for %s: %s", change.path, e)
                    msg = self._fallback(change)

                results[idx] = msg
                change.suggested_message = msg
                if on_progress:
                    on_progress(completed_count, total, change, msg)

        return results

    def _fallback(self, change: FileChange) -> str:
        prefix = _FALLBACK_TYPES.get(change.change_type, "chore")
        verb = _FALLBACK_VERBS.get(change.change_type, "update")
        name = Path(change.path).name or change.path
        if self.style == CommitStyle.GITMOJI:
            return f"[{prefix.upper()}] {verb} {name}"
        if self.style == CommitStyle.SIMPLE:
            return f"{verb.capitalize()} {name}"
        return f"{prefix}: {verb} {name}"


LLMService = OllamaService
