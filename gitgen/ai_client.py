"""AI API 연동 - Gemini REST API를 표준 라이브러리(urllib)로 호출한다."""

from __future__ import annotations

import http.client
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from gitgen.errors import AppError

API_KEY_ENV = "AI_API_KEY"
BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
TIMEOUT_SECONDS = 60

# 이 모델보다 새로운 gemini-3.5-flash-lite, 3.6-flash 등은 temperature를 무시한다 (README 참고)
DEFAULT_MODEL = "gemini-3.1-flash-lite"
DEFAULT_TEMPERATURE = 0.3
DEFAULT_MAX_TOKENS = 2048


@dataclass
class AIResult:
    text: str
    truncated: bool  # max_tokens에 걸려 중간에 끊겼는지
    input_tokens: int
    output_tokens: int


def get_api_key() -> str:
    key = os.environ.get(API_KEY_ENV, "").strip()
    if not key:
        raise AppError(
            f"{API_KEY_ENV} 환경변수가 설정되지 않았습니다.",
            f'예) export {API_KEY_ENV}="YOUR_KEY"',
        )
    return key


def generate(system: str, user: str, api_key: str, model: str, temperature: float, max_tokens: int) -> AIResult:
    """요청 구성 -> 전송 -> 응답 해석. API를 정확히 1번 호출한다."""
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
    }
    request = urllib.request.Request(
        f"{BASE_URL}/{urllib.parse.quote(model, safe='')}:generateContent",
        data=json.dumps(body).encode("utf-8"),
        # 키는 URL이 아닌 헤더에 넣는다. URL은 로그에 남기 쉽다.
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            data = json.load(response)
    except urllib.error.HTTPError as e:  # 서버가 4xx/5xx로 응답한 경우 (URLError보다 먼저 잡아야 한다)
        raise _http_error(e.code, e.read().decode("utf-8", "replace"), model) from None
    except TimeoutError:
        raise AppError(f"API 응답 시간 초과 ({TIMEOUT_SECONDS}초)", "잠시 후 다시 실행하세요.") from None
    except urllib.error.URLError as e:   # 서버에 닿지도 못한 경우
        hint = "인터넷 연결을 확인하세요."
        if isinstance(e.reason, ssl.SSLCertVerificationError):
            hint = "macOS: '/Applications/Python 3.x/Install Certificates.command'를 실행하세요."
        raise AppError(f"네트워크 오류: {e.reason}", hint) from None
    except (OSError, ValueError, http.client.HTTPException) as e:   # 연결이 끊기거나 JSON이 아닌 응답
        raise AppError(f"API 응답을 읽지 못했습니다: {e}", "잠시 후 다시 실행하세요.") from None
    return _parse_response(data)


def _http_error(code: int, raw: str, model: str) -> AppError:
    """HTTP 상태 코드를 사용자가 이해할 수 있는 원인으로 바꾼다."""
    try:
        detail = json.loads(raw)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        detail = raw[:200] or "상세 메시지 없음"

    # Gemini는 잘못된 키에 401이 아니라 400을 돌려주기도 한다
    if code in (401, 403) or (code == 400 and "api key" in detail.lower()):
        cause, hint = "인증 실패", f"{API_KEY_ENV} 값과 키의 권한을 확인하세요."
    elif code == 404:
        cause, hint = f"모델을 찾을 수 없음 ({model})", "--model 값을 확인하세요."
    elif code == 429:
        cause, hint = "요청 한도 초과", "잠시 후 다시 실행하거나 AI Studio에서 한도를 확인하세요."
    elif code >= 500:
        cause, hint = "AI 서버 오류", "잠시 후 다시 실행하세요."
    else:
        cause, hint = "잘못된 요청", "--model, --temperature, --max-tokens 값을 확인하세요."
    return AppError(f"API 호출 실패 - {cause} (HTTP {code}): {detail}", hint)


def _parse_response(data: dict) -> AIResult:
    """candidates[0].content.parts[].text 를 꺼낸다."""
    candidates = data.get("candidates") or []
    if not candidates:
        reason = data.get("promptFeedback", {}).get("blockReason", "알 수 없음")
        raise AppError(f"AI가 결과를 만들지 않았습니다. (차단 사유: {reason})")

    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    finish = candidates[0].get("finishReason", "")
    if not text:
        hint = "--max-tokens 값을 늘려 보세요." if finish == "MAX_TOKENS" else "다시 실행해 보세요."
        raise AppError(f"AI 응답이 비어 있습니다. (종료 사유: {finish or '알 수 없음'})", hint)

    usage = data.get("usageMetadata", {})
    return AIResult(
        text=text,
        truncated=finish == "MAX_TOKENS",
        input_tokens=usage.get("promptTokenCount", 0),
        output_tokens=usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0),
    )
