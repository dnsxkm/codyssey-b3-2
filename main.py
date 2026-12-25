"""CLI 진입점 - 수집 -> 안전 모드 -> 프롬프트 -> API -> 검증 -> 출력 흐름을 연결한다.

사용법: python3 main.py commit | pr   (옵션은 --help)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from gitgen import ai_client, formatter, git_info, prompts, safety
from gitgen.errors import AppError


def log(level: str, message: str) -> None:
    """진행 로그는 stderr로 보내 결과(stdout)와 섞이지 않게 한다."""
    print(f"[{level}] {message}", file=sys.stderr, flush=True)


# ---------- 옵션 ----------
def _temperature(value: str) -> float:
    number = float(value)
    if not 0 <= number <= 2:
        raise argparse.ArgumentTypeError("0 이상 2 이하로 입력하세요.")
    return number


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("1 이상으로 입력하세요.")
    return number


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    api = common.add_argument_group("AI 설정")
    api.add_argument("--model", default=ai_client.DEFAULT_MODEL, help="모델 이름 (기본: %(default)s)")
    api.add_argument("--temperature", type=_temperature, default=ai_client.DEFAULT_TEMPERATURE,
                     help="0~2, 낮을수록 일관된 표현 (기본: %(default)s)")
    api.add_argument("--max-tokens", type=_positive, default=ai_client.DEFAULT_MAX_TOKENS,
                     help="최대 출력 토큰 수 (기본: %(default)s)")
    context = common.add_argument_group("맥락")
    context.add_argument("--reason", default="", help="변경 이유. diff만으로는 알 수 없는 배경을 적는다")
    context.add_argument("--convention", type=Path, help="팀 컨벤션 파일 경로 (예: conventions/team.md)")
    safe = common.add_argument_group("안전 모드")
    safe.add_argument("--safe-mode", action=argparse.BooleanOptionalAction, default=True,
                      help="민감정보 마스킹 + diff 양 제한 (기본: 켜짐)")
    safe.add_argument("--max-files", type=_positive, default=safety.MAX_FILES, help="보낼 최대 파일 수 (기본: %(default)s)")
    safe.add_argument("--max-lines", type=_positive, default=safety.MAX_LINES, help="보낼 최대 줄 수 (기본: %(default)s)")
    common.add_argument("--dry-run", action="store_true", help="API를 부르지 않고 보낼 프롬프트만 출력")

    parser = argparse.ArgumentParser(description="Git 변경 사항으로 커밋 메시지와 PR 초안을 만듭니다.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("commit", parents=[common], help="커밋 메시지 생성")
    pr = commands.add_parser("pr", parents=[common], help="PR 제목/본문 생성")
    pr.add_argument("--base", default="main", help="비교할 기준 브랜치 (기본: %(default)s)")
    return parser


# ---------- 단계별 처리 ----------
def collect(args: argparse.Namespace) -> git_info.Changes | None:
    """변경 사항을 모은다. 변경이 없으면 None."""
    is_pr = args.command == "pr"
    changes = git_info.collect_for_pr(args.base) if is_pr else git_info.collect_for_commit()
    log("INFO", f"현재 브랜치: {changes.branch}")
    log("INFO", f"Git status 수집 완료: {changes.status_count}개 파일 변경 감지")

    if not changes.diff:
        if changes.untracked:
            raise AppError(
                f"새 파일만 있어 git diff가 비어 있습니다: {', '.join(changes.untracked[:3])}",
                "git add <파일>로 스테이징한 뒤 다시 실행하세요.",
            )
        log("INFO", "변경 사항이 없습니다. 초안을 생성하지 않고 종료합니다.")
        return None

    log("INFO", f"Git diff 수집 완료: {len(changes.diff.splitlines())}줄, {changes.source}")
    if changes.untracked:
        log("WARN", f"git add 하지 않은 새 파일 {len(changes.untracked)}개는 초안에 반영되지 않습니다.")
    if is_pr and changes.status_count > len(changes.untracked):
        log("WARN", "아직 커밋하지 않은 변경도 초안에 포함됩니다.")
    return changes


def protect(args: argparse.Namespace, changes: git_info.Changes) -> bool:
    """안전 모드를 적용한다. diff가 잘렸으면 True."""
    if not args.safe_mode:
        log("WARN", "안전 모드 OFF: diff 전체를 그대로 보냅니다.")
        return False
    result = safety.apply_safe_mode(changes.diff, args.max_files, args.max_lines)
    changes.diff = result.diff
    masked = ", ".join(f"{name} {count}건" for name, count in result.masked.items()) or "없음"
    log("INFO", f"안전 모드 ON: 마스킹 {masked} / 전송 {len(result.diff.splitlines())}줄")
    if result.skipped_files:
        log("WARN", f"민감 파일은 내용을 보내지 않습니다: {', '.join(result.skipped_files)}")
    if not result.diff:
        raise AppError("민감 파일을 빼고 나니 보낼 변경 내용이 없습니다.", "이 파일을 커밋해도 되는지 먼저 확인하세요.")
    if result.truncated:
        log("WARN", f"diff가 길어 최대 {args.max_files}개 파일, {args.max_lines}줄까지만 보냅니다.")
    return result.truncated


def read_convention(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise AppError(f"컨벤션 파일을 읽을 수 없습니다: {path} ({e})") from None


def print_result(command: str, text: str) -> None:
    """규칙을 검증하고 구획을 나눠 출력한다."""
    if command == "commit":
        title, body, warnings = formatter.format_commit(text)
        print("\n--- Commit Message ---")
        print(f"{title}\n\n{body}" if body else title)
    else:
        title, body, warnings = formatter.format_pr(text)
        print(f"\n--- PR Title ---\n{title}")
        print(f"\n--- PR Body ---\n{body}")
    print("----------------------", flush=True)
    for warning in warnings:
        log("WARN", warning)
    log("INFO", "AI가 만든 초안입니다. 내용을 검토한 뒤 적용하세요.")


def run(args: argparse.Namespace) -> None:
    changes = collect(args)
    if changes is None:
        return
    truncated = protect(args, changes)
    convention = read_convention(args.convention)
    system, user = prompts.build_prompt(args.command, changes, args.reason, convention, truncated)

    if args.dry_run:
        print(f"--- System ---\n{system}\n\n--- User ---\n{user}")
        log("INFO", "dry-run: API를 호출하지 않았습니다. (호출 0회)")
        return

    api_key = ai_client.get_api_key()
    log("INFO", f"AI API 요청 중... (model={args.model}, temperature={args.temperature}, max_tokens={args.max_tokens})")
    result = ai_client.generate(system, user, api_key, args.model, args.temperature, args.max_tokens)
    log("DONE", f"생성 완료 (API 호출 1회, 입력 {result.input_tokens} / 출력 {result.output_tokens} 토큰)")
    if result.truncated:
        log("WARN", "출력이 중간에 끊겼습니다. --max-tokens 값을 늘려 다시 실행하세요.")
    print_result(args.command, result.text)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        run(args)
    except AppError as e:
        log("ERROR", e.message)
        if e.hint:
            log("HINT", e.hint)
        return 1
    except KeyboardInterrupt:
        log("INFO", "사용자가 중단했습니다.")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
