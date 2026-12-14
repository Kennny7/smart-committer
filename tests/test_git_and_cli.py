import subprocess
from pathlib import Path

from smart_committer.git_service import GitService
from smart_committer.main import _build_parser


def test_git_service_handles_non_repo(tmp_path: Path):
    git = GitService(tmp_path)
    assert not git.is_repo()


def test_git_service_works_from_subdirectory(tmp_path: Path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    sub = tmp_path / "pkg" / "sub"
    sub.mkdir(parents=True)
    target = sub / "hello.py"
    target.write_text("print('hi')\n", encoding="utf-8")

    git = GitService(sub)
    assert git.is_repo()
    assert git.repo_root.resolve() == tmp_path.resolve()

    entries = git.get_status()
    paths = [p for _, p, _ in entries]
    assert "pkg/sub/hello.py" in paths


def test_cli_parser_supports_dot_path_and_llm_flags():
    parser = _build_parser()
    args = parser.parse_args(
        [
            "--path",
            ".",
            "--base-url",
            "http://10.210.8.154:8080/v1",
            "--provider",
            "openai",
            "-m",
            "Gemma-4-26B-A4B",
            "--mode",
            "single",
        ]
    )
    assert args.path == "."
    assert args.base_url == "http://10.210.8.154:8080/v1"
    assert args.provider == "openai"
    assert args.model == "Gemma-4-26B-A4B"
    assert args.mode == "single"
