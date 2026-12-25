"""Git 변경 사항 수집 - git status와 git diff만 사용한다."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from gitgen.errors import AppError


@dataclass
class Changes:
    """프롬프트에 넣을 변경 사항 묶음"""

    branch: str
    status_count: int                                   # git status에 나온 파일 수
    untracked: list[str] = field(default_factory=list)  # 아직 git add 하지 않은 새 파일
    files: list[str] = field(default_factory=list)      # diff에 포함된 파일 ("M  main.py")
    diff: str = ""
    source: str = ""                                    # 어떤 diff를 썼는지 (로그용)


def _git(*args: str) -> str:
    """git 명령을 실행하고 출력(stdout)을 문자열로 돌려준다."""
    # quotepath=false: 한글 파일명이 \355\225... 로 깨지지 않게 한다
    command = ["git", "-c", "core.quotepath=false", *args]
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise AppError("git 명령을 찾을 수 없습니다.", "Git을 설치한 뒤 다시 실행하세요.") from None
    if result.returncode != 0:
        reason = (result.stderr.strip() or "원인 메시지 없음").splitlines()[0]
        raise AppError(f"git {args[0]} 실행 실패: {reason}")
    return result.stdout


def _diff(*args: str) -> tuple[list[str], str]:
    """(파일 목록, diff 본문)을 돌려준다."""
    names = _git("diff", "--name-status", *args)
    text = _git("diff", "--no-color", "--no-ext-diff", *args)
    return [line.replace("\t", "  ") for line in names.splitlines()], text


def _parse_branch(header: str) -> str:
    """'## main...origin/main [ahead 1]' -> 'main'"""
    name = header.removeprefix("## ").removeprefix("No commits yet on ")
    return name.split("...")[0]


def _read_status() -> Changes:
    if not Path(".git").exists():
        raise AppError(
            "현재 폴더가 Git 프로젝트의 루트가 아닙니다.",
            "프로젝트 루트로 이동하거나 git init을 먼저 실행하세요.",
        )
    header, *entries = _git("status", "--porcelain", "--branch", "-uall").splitlines()
    return Changes(
        branch=_parse_branch(header),
        status_count=len(entries),
        untracked=[line[3:] for line in entries if line.startswith("??")],
    )


def collect_for_commit() -> Changes:
    """커밋용: 스테이징한 변경이 있으면 그것만, 없으면 작업 폴더의 변경을 쓴다."""
    changes = _read_status()
    changes.files, changes.diff = _diff("--cached")
    changes.source = "git diff --cached (스테이징된 변경)"
    if not changes.diff:
        changes.files, changes.diff = _diff()
        changes.source = "git diff (스테이징 전 변경)"
    return changes


def collect_for_pr(base: str) -> Changes:
    """PR용: base에서 갈라진 뒤의 모든 변경. 이미 커밋한 내용도 포함된다."""
    changes = _read_status()
    try:
        changes.files, changes.diff = _diff("--merge-base", base)
    except AppError as e:
        raise AppError(
            f"기준 브랜치 '{base}'와 비교할 수 없습니다. ({e.message})",
            "--base로 기준 브랜치를 지정하세요. 예) --base origin/main",
        ) from None
    changes.source = f"git diff --merge-base {base}"
    return changes
