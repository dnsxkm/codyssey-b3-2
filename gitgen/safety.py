"""안전 모드 - diff를 외부 API로 보내기 전에 민감정보를 가리고 양을 줄인다."""

from __future__ import annotations

import re
from dataclasses import dataclass
from fnmatch import fnmatch

MAX_FILES = 10
MAX_LINES = 200

# 내용을 통째로 보내지 않을 파일
SENSITIVE_FILES = (".env", ".env.*", "*.pem", "*.key", "id_rsa*", "id_ed25519*", "credentials*.json")

# (이름, 패턴, 바꿀 문자열). 위에서부터 차례로 적용한다.
MASK_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("개인 키", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
     "[MASKED_PRIVATE_KEY]"),
    ("API Key", re.compile(r"\b(?:AIza[\w-]{30,}|AQ\.[\w-]{20,}|sk-[\w-]{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|AKIA[A-Z0-9]{16})"),
     "[MASKED_API_KEY]"),
    # password = "값", "api_key": "값" 처럼 이름으로 알 수 있는 비밀값
    ("비밀값", re.compile(r"""(?i)((?:api_?key|secret|token|passw(?:or)?d)\w*["']?\s*[:=]\s*)(["'])(?!\[MASKED)[^"'\n]{6,}\2"""),
     r"\1\2[MASKED_SECRET]\2"),
    # export AI_API_KEY=값 처럼 따옴표가 없는 환경변수
    ("비밀값", re.compile(r"\b([A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD)=)(?![\"'\[$])\S{6,}"),
     r"\1[MASKED_SECRET]"),
    ("이메일", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[MASKED_EMAIL]"),
    ("전화번호", re.compile(r"\b01[016789]-?\d{3,4}-?\d{4}\b"), "[MASKED_PHONE]"),
]


@dataclass
class SafeResult:
    diff: str
    masked: dict[str, int]    # 규칙 이름 -> 가린 개수
    skipped_files: list[str]  # 내용을 보내지 않은 민감 파일
    truncated: bool           # 파일/줄 제한으로 잘렸는지


def split_by_file(diff: str) -> list[str]:
    """diff 전체를 파일별 조각으로 나눈다."""
    return [part for part in re.split(r"(?m)^(?=diff --git )", diff) if part.strip()]


def _file_name(part: str) -> str:
    """'diff --git a/x/.env b/x/.env' -> 'x/.env'"""
    return part.splitlines()[0].rsplit(" b/", 1)[-1].strip('"')


def mask(text: str) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    for name, pattern, replacement in MASK_RULES:
        text, n = pattern.subn(replacement, text)
        if n:
            counts[name] = counts.get(name, 0) + n
    return text, counts


def apply_safe_mode(diff: str, max_files: int = MAX_FILES, max_lines: int = MAX_LINES) -> SafeResult:
    """민감 파일 제외 -> 마스킹 -> 파일/줄 수 제한 순서로 처리한다."""
    parts, skipped = [], []
    for part in split_by_file(diff):
        name = _file_name(part)
        if any(fnmatch(name.rsplit("/", 1)[-1], rule) for rule in SENSITIVE_FILES):
            skipped.append(name)
        else:
            parts.append(part)

    # 자르기 전에 가려야 비밀값이 중간에 잘려 규칙을 빠져나가지 않는다
    masked_text, counts = mask("".join(parts[:max_files]))
    lines = masked_text.splitlines()
    return SafeResult(
        diff="\n".join(lines[:max_lines]),
        masked=counts,
        skipped_files=skipped,
        truncated=len(parts) > max_files or len(lines) > max_lines,
    )
