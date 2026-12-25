# AI 커밋/PR 초안 생성기

Git 변경 사항(`git status`, `git diff`)을 AI API로 보내 커밋 메시지와 PR 초안을 만드는 터미널 도구다.
Python 3.10 이상, Git 2.30 이상, 표준 라이브러리만 사용한다. 웹 화면과 원격 저장소 자동 반영 기능은 없다.

## 설치와 API Key 설정

```bash
git clone https://github.com/dnsxkm/codyssey-b3-2.git
cd codyssey-b3-2
export AI_API_KEY="YOUR_KEY"
```

- 키는 [Google AI Studio](https://aistudio.google.com/apikey)에서 발급한다.
- 환경변수로만 읽는다. 코드나 파일에 적지 않는다. 터미널을 새로 열면 `export`를 다시 실행한다.

## 사용법

Git 프로젝트의 **루트 폴더**에서 실행한다.

커밋 메시지 생성

```bash
python3 main.py commit
```

PR 제목/본문 생성

```bash
python3 main.py pr --reason "초안 작성 시간을 줄이려고"
```

API를 호출하지 않고 보낼 내용만 확인

```bash
python3 main.py commit --dry-run
```

다른 프로젝트에서 쓸 때는 그 프로젝트의 루트에서 `python3 <이 폴더 경로>/main.py commit`을 실행한다.

| 명령 | 사용하는 diff |
| --- | --- |
| `commit` | 스테이징한 변경(`git diff --cached`). 없으면 스테이징 전 변경(`git diff`) |
| `pr` | 기준 브랜치에서 갈라진 뒤의 전체 변경(`git diff --merge-base main`). 이미 커밋한 내용도 포함 |

새 파일은 `git add`를 해야 diff에 나타난다.

| 옵션 | 기본값 | 설명 |
| --- | --- | --- |
| `--model` | `gemini-3.1-flash-lite` | 모델 이름 |
| `--temperature` | `0.3` | 0~2. 낮을수록 매번 비슷한 표현이 나온다 |
| `--max-tokens` | `2048` | 최대 출력 토큰. 모델의 사고(thinking) 토큰도 포함된다 |
| `--reason` | 없음 | 변경 이유. PR의 Why에 반영된다 |
| `--convention` | 없음 | 팀 컨벤션 파일 경로 |
| `--safe-mode` / `--no-safe-mode` | 켜짐 | 민감정보 보호 |
| `--max-files`, `--max-lines` | `10`, `200` | 안전 모드에서 보낼 최대 파일/줄 수 |
| `--dry-run` | 꺼짐 | 프롬프트만 출력하고 API는 호출하지 않는다 |
| `--base` (`pr` 전용) | `main` | 비교할 기준 브랜치 |

## 출력 예시

실제 실행 결과다. 기본 모델의 응답이 늦어 `gemini-3.5-flash-lite`로 실행했다.

커밋 메시지: `python3 main.py commit --model gemini-3.5-flash-lite`

```text
[INFO] 현재 브랜치: feature/commit-pr-generator
[INFO] Git status 수집 완료: 2개 파일 변경 감지
[INFO] Git diff 수집 완료: 140줄, git diff --cached (스테이징된 변경)
[WARN] git add 하지 않은 새 파일 1개는 초안에 반영되지 않습니다.
[INFO] 안전 모드 ON: 마스킹 비밀값 2건, 이메일 2건, 전화번호 2건 / 전송 140줄
[INFO] AI API 요청 중... (model=gemini-3.5-flash-lite, temperature=0.3, max_tokens=2048)
[DONE] 생성 완료 (API 호출 1회, 입력 2531 / 출력 45 토큰)

--- Commit Message ---
test: gitgen 모듈의 단위 테스트 추가

- safety, formatter, ai_client, git_info, prompts 기능 검증을 위한 테스트 코드 작성
- tests/test_gitgen.py 파일 추가
----------------------
[INFO] AI가 만든 초안입니다. 내용을 검토한 뒤 적용하세요.
```

PR 초안: `python3 main.py pr --model gemini-3.5-flash-lite --max-files 20 --max-lines 1500 --reason "커밋 메시지와 PR 설명을 쓰는 시간을 줄이려고"`

```text
--- PR Title ---
feat: 커밋 메시지와 PR 설명을 생성하는 gitgen 도구 추가

--- PR Body ---
## Why
- 커밋 메시지와 PR 설명을 쓰는 시간을 줄이려고

## What
- git status와 git diff를 수집하는 gitgen/git_info.py 파일 추가
- Gemini REST API를 호출하여 메시지를 생성하는 gitgen/ai_client.py 파일 추가
- 민감정보 마스킹과 diff 양을 제한하는 gitgen/safety.py 파일 추가
- AI 응답 결과를 검증하고 후처리하는 gitgen/formatter.py 파일 추가
- 프롬프트 템플릿과 CLI 진입점인 gitgen/prompts.py, main.py 파일 추가
- 단위 테스트 및 팀 컨벤션 문서 추가

## How to Test
- python3 -m unittest discover -s tests 명령으로 테스트 실행
- python3 main.py --help 명령으로 CLI 사용법 확인
----------------------
```

## 출력 검증

API를 다시 부르지 않고 코드로 고친다(후처리). 고친 부분은 `[WARN]`으로 알린다.

| 대상 | 규칙 | 어겼을 때 |
| --- | --- | --- |
| 커밋 제목 | 50자 권장, 최대 72자 | 50자 초과는 경고, 72자 초과는 단어 경계에서 자른다 |
| PR 제목 | 최대 80자 | 단어 경계에서 자른다 |
| PR 본문 | Why / What / How to Test, 섹션마다 불릿 1개 이상 | 빈 섹션에 `(작성 필요)`를 넣는다. 내용을 지어내지 않는다 |

## 민감정보와 안전 모드

diff에는 키나 개인정보가 섞일 수 있고, 무료 등급으로 보낸 내용은 Google 제품 개선에 쓰일 수 있다. 그래서 안전 모드가 기본으로 켜져 있다.

1. **파일 제외**: `.env`, `*.pem`, `*.key`, SSH 키, `credentials*.json`은 내용을 보내지 않는다. 파일 이름은 보낸다.
2. **마스킹**: API Key, 개인 키, `password = "..."` 같은 비밀값, 이메일, 휴대전화 번호를 `[MASKED_...]`로 바꾼다.
3. **양 제한**: 최대 10개 파일, 200줄만 보낸다. `--max-files`, `--max-lines`로 바꿀 수 있다.

정규표현식으로 찾기 때문에 모든 민감정보를 막지는 못한다. 중요한 저장소에서는 `--dry-run`으로 먼저 확인한다.

## 비용과 요청 횟수

- 명령 한 번에 API를 **1회**만 호출한다. 자동 재시도는 없다. 변경 사항이 없으면 호출하지 않는다.
- 로그에 호출 횟수와 토큰 수가 나온다. 한도를 넘으면 HTTP 429 오류가 나온다.

## 모델 선택 이유

`temperature`를 조절할 수 있어야 해서 `gemini-3.1-flash-lite`를 골랐다.
Google 문서에 따르면 `gemini-3.5-flash-lite`와 `gemini-3.6-flash`부터는 `temperature`가 [무시된다](https://ai.google.dev/gemini-api/docs/whats-new-gemini-3.6).
Google은 Gemini 3 모델에 기본값 1.0을 권장하지만, 짧고 일관된 문장이 필요한 작업이라 0.3을 기본값으로 두었다.

## 팀 컨벤션

`conventions/team.md`에 이전 팀 미션(B2-2)의 규칙을 정리했다. `--convention conventions/team.md`를 붙이면 프롬프트에 추가된다.

## 구조

```text
main.py              옵션 처리, 전체 흐름 연결
gitgen/git_info.py   git status / git diff 수집
gitgen/safety.py     민감 파일 제외, 마스킹, 양 제한
gitgen/prompts.py    프롬프트 구성
gitgen/ai_client.py  REST API 요청, 응답 해석, 오류 처리
gitgen/formatter.py  출력 검증과 후처리
tests/               python3 -m unittest discover -s tests (API 호출 없음)
```

## 주의사항

생성된 문구는 초안이다. diff와 맞는지 검토한 뒤 직접 커밋하거나 PR에 붙여 넣는다.
