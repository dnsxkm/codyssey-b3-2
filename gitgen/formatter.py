"""출력 검증과 후처리 - AI 결과가 규칙을 어기면 코드로 고치고, 고친 내용을 알린다.

재생성 대신 후처리를 택했다. API를 다시 부르지 않아 1회 호출이 보장되고 결과가 항상 규칙을 지킨다.
"""

from __future__ import annotations

import re

COMMIT_TITLE_RECOMMENDED = 50
COMMIT_TITLE_MAX = 72
PR_TITLE_MAX = 80
PR_SECTIONS = ("Why", "What", "How to Test")
PLACEHOLDER = "- (작성 필요: AI가 이 섹션을 만들지 못했습니다)"

_BULLET = re.compile(r"^(\s*)(?:[-*•]|\d+[.)])\s+")
_TITLE_LABEL = re.compile(r"^(?:#+\s*)?(?:(?:커밋|PR)\s*)?(?:제목|title)\s*:\s*", re.I)
_HEADER = re.compile(r"^#{1,6}\s*(.+?)\s*$")


def _clean_lines(text: str) -> list[str]:
    """코드 블록 표시(```)를 없애고 앞뒤 빈 줄을 정리한다."""
    return [line.rstrip() for line in text.strip().splitlines() if not line.strip().startswith("```")]


def _split_title(text: str) -> tuple[str, list[str]]:
    lines = _clean_lines(text)
    while lines and not lines[0]:
        lines.pop(0)
    if not lines:
        return "", []
    title = _TITLE_LABEL.sub("", lines[0]).strip().strip("`*").removeprefix("# ").rstrip(".").strip()
    return title, lines[1:]


def _fit_title(title: str, limit: int, warnings: list[str]) -> str:
    """제한을 넘으면 단어 경계에서 자르고 '…'를 붙인다."""
    if len(title) <= limit:
        return title
    warnings.append(f"제목이 {len(title)}자라 {limit}자 이내로 줄였습니다. 뜻이 통하는지 확인하세요.")
    cut = title[: limit - 1]
    if " " in cut[limit // 2:]:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,.") + "…"


def _to_bullets(lines: list[str]) -> list[str]:
    """빈 줄은 버리고 모든 줄을 '- ' 불릿으로 통일한다."""
    result = []
    for line in lines:
        if not line.strip():
            continue
        match = _BULLET.match(line)
        result.append(f"{match[1]}- {line[match.end():]}" if match else f"- {line.strip()}")
    return result


def format_commit(text: str) -> tuple[str, str, list[str]]:
    """(제목, 본문, 경고 목록)을 돌려준다."""
    warnings: list[str] = []
    title, rest = _split_title(text)
    if not title:
        title = "(제목 작성 필요)"
        warnings.append("AI가 커밋 제목을 만들지 못했습니다. 직접 작성하세요.")
    title = _fit_title(title, COMMIT_TITLE_MAX, warnings)
    if not warnings and len(title) > COMMIT_TITLE_RECOMMENDED:
        warnings.append(f"제목이 {len(title)}자입니다. {COMMIT_TITLE_RECOMMENDED}자 이내를 권장합니다.")
    return title, "\n".join(_to_bullets(rest)), warnings


def _section_name(line: str) -> str | None:
    """'## Why (변경 배경)' -> 'Why'. 헤더가 아니면 None."""
    match = _HEADER.match(line) or re.match(r"^\*\*(.+?)\*\*:?$", line)
    if not match:
        return None
    for name in PR_SECTIONS:
        if match[1].lower().startswith(name.lower()):
            return name
    return match[1]  # 팀 컨벤션으로 추가한 섹션 (예: Checklist)


def format_pr(text: str) -> tuple[str, str, list[str]]:
    """(제목, 본문, 경고 목록)을 돌려준다. 본문에는 필수 섹션 3개가 항상 들어간다."""
    warnings: list[str] = []
    title, rest = _split_title(text)
    if _section_name(title) in PR_SECTIONS or title in PR_SECTIONS or title.startswith("##"):
        rest = [title if title.startswith("#") else f"## {title}", *rest]
        title = ""
    if not title:
        title = "(제목 작성 필요)"
        warnings.append("AI가 PR 제목을 만들지 못했습니다. 직접 작성하세요.")
    title = _fit_title(title, PR_TITLE_MAX, warnings)

    sections: dict[str, list[str]] = {name: [] for name in PR_SECTIONS}
    current: str | None = None
    for line in rest:
        name = _section_name(line)
        if name:
            current = name
            sections.setdefault(name, [])
        elif current:
            sections[current].append(line)

    blocks = []
    for name, lines in sections.items():
        bullets = _to_bullets(lines)
        if not bullets:
            bullets = [PLACEHOLDER]
            warnings.append(f"'{name}' 섹션이 비어 있습니다. 직접 작성하세요.")
        blocks.append(f"## {name}\n" + "\n".join(bullets))
    return title, "\n\n".join(blocks), warnings
