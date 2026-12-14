from pathlib import Path

from .git_service import GitService
from .models import ChangeType, FileChange

_BINARY_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".bmp",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".whl",
    ".pyc",
    ".pyo",
}


def _describe_binary(path: Path, action: str) -> str:
    ext = path.suffix.lstrip(".").lower() or "binary"
    try:
        size = path.stat().st_size
        if size >= 1024 * 1024:
            size_str = f"{size / (1024 * 1024):.1f} MB"
        elif size >= 1024:
            size_str = f"{size / 1024:.1f} KB"
        else:
            size_str = f"{size} B"
        return f"(binary {ext} file {action}, {size_str})"
    except OSError:
        return f"(binary {ext} file {action})"


def _is_binary_file(path: Path) -> bool:
    if path.suffix.lower() in _BINARY_SUFFIXES:
        return True
    try:
        with path.open("rb") as fh:
            chunk = fh.read(2048)
        return b"\x00" in chunk
    except OSError:
        return True


def build_content_preview(git: GitService, change: FileChange, max_chars: int) -> str:
    """Build a concise diff or content preview to feed into the LLM."""
    rel = Path(change.path)

    if change.change_type is ChangeType.DELETED:
        diff = git.get_head_diff(change.path)
        if diff:
            return diff[:max_chars]
        return f"(deleted {rel.name})"

    if change.change_type is ChangeType.RENAMED and change.original_path:
        diff = git.get_head_diff(change.path)
        header = f"(renamed from {change.original_path} to {change.path})"
        return f"{header}\n{diff[:max_chars]}" if diff else header

    if change.change_type is ChangeType.ADDED:
        full = git.repo_root / change.path
        if full.is_dir():
            files = [
                str(f.relative_to(full)).replace("\\", "/")
                for f in full.rglob("*")
                if f.is_file()
            ]
            return f"(directory containing {len(files)} file(s): {', '.join(files[:8])})"
        if _is_binary_file(full):
            return _describe_binary(full, "added")
        try:
            data = full.read_text(encoding="utf-8", errors="replace")
        except (OSError, UnicodeError):
            return _describe_binary(full, "added")
        lines = data.splitlines()
        if len(data) > max_chars:
            return f"(new file, {len(lines)} lines; showing first {max_chars} chars)\n{data[:max_chars]}"
        return data

    full = git.repo_root / change.path
    if full.exists() and _is_binary_file(full):
        return _describe_binary(full, "modified")

    diff = git.get_head_diff(change.path)
    if not diff:
        return "(no diff available)"
    if "Binary files " in diff and " differ" in diff and len(diff) < 300:
        return _describe_binary(full, "modified")

    if len(diff) > max_chars:
        stat = git.get_diff_stat(change.path)
        prefix = f"Diff summary: {stat}\n\n" if stat else ""
        budget = max(200, max_chars - len(prefix))
        return f"{prefix}{diff[:budget]}"
    return diff


def build_batch_preview(git: GitService, changes: list[FileChange], max_chars: int = 4000) -> str:
    """Build a multi-file structural summary for batch or grouped commits."""
    lines: list[str] = []
    lines.append(f"Changed files count: {len(changes)}")
    for c in changes[:25]:
        lines.append(f"- [{c.change_type.value}] {c.path}")
    if len(changes) > 25:
        lines.append(f"... and {len(changes) - 25} more files")

    lines.append("\nSample diffs:")
    budget_per_file = max(150, max_chars // max(1, min(len(changes), 6)))
    for c in changes[:6]:
        preview = build_content_preview(git, c, budget_per_file)
        lines.append(f"--- {c.path} ({c.change_type.value}) ---")
        lines.append(preview[:budget_per_file])

    summary = "\n".join(lines)
    return summary[:max_chars]
