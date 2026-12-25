"""API를 부르지 않는 테스트. 실행: python3 -m unittest discover -s tests"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gitgen import ai_client, formatter, git_info, prompts, safety  # noqa: E402
from gitgen.errors import AppError  # noqa: E402


class SafetyTest(unittest.TestCase):
    def test_masks_secrets_but_not_code(self):
        # 가짜 값도 이어 붙여 만든다. 저장소에 키 모양 문자열을 남기지 않기 위해서다.
        google_key = "AIza" + "x" * 35
        text = "\n".join([
            f'+key = "{google_key}"', '+password = "hunter2hunter2"', "+export AI_API_KEY=abcdef123456",
            "+mail: kim@example.com", "+tel: 010-1234-5678", "+max_tokens = args.max_tokens",
        ])
        masked, counts = safety.mask(text)
        for secret in (google_key, "hunter2", "abcdef123456", "kim@example.com", "010-1234-5678"):
            self.assertNotIn(secret, masked)
        self.assertIn("+max_tokens = args.max_tokens", masked)
        self.assertEqual(counts, {"API Key": 1, "비밀값": 2, "이메일": 1, "전화번호": 1})

    def test_skips_env_and_limits(self):
        diff = "diff --git a/.env b/.env\n+KEY=1\n" + "".join(
            f"diff --git a/f{i} b/f{i}\n+line\n" for i in range(12))
        result = safety.apply_safe_mode(diff, max_files=10, max_lines=5)
        self.assertEqual(result.skipped_files, [".env"])
        self.assertEqual(len(result.diff.splitlines()), 5)
        self.assertTrue(result.truncated)


class FormatterTest(unittest.TestCase):
    def test_commit_cleanup(self):
        title, body, warnings = formatter.format_commit("```\n제목: feat: 로그인 추가.\n\n* a.py 추가\nb.py 수정\n```")
        self.assertEqual(title, "feat: 로그인 추가")
        self.assertEqual(body, "- a.py 추가\n- b.py 수정")
        self.assertEqual(warnings, [])

    def test_commit_title_limits(self):
        title, _, warnings = formatter.format_commit("feat: " + "가나다 " * 30)
        self.assertLessEqual(len(title), 72)
        self.assertTrue(title.endswith("…"))
        self.assertEqual(len(warnings), 1)
        title, _, warnings = formatter.format_commit("feat: " + "가" * 50)
        self.assertEqual(len(title), 56)  # 50~72자는 경고만 하고 자르지 않는다
        self.assertEqual(len(warnings), 1)

    def test_pr_fills_missing_section(self):
        title, body, warnings = formatter.format_pr("feat: 추가\n\n**What**\n1. 기능\n\n## Why (배경)\n이유 문장")
        self.assertEqual(title, "feat: 추가")
        self.assertEqual(body, f"## Why\n- 이유 문장\n\n## What\n- 기능\n\n## How to Test\n{formatter.PLACEHOLDER}")
        self.assertEqual(len(warnings), 1)

    def test_pr_without_title_and_extra_section(self):
        title, body, _ = formatter.format_pr("## Why\n- a\n## What\n- b\n## How to Test\n- c\n## Checklist\n- [ ] d")
        self.assertEqual(title, "(제목 작성 필요)")
        self.assertTrue(body.startswith("## Why\n- a"))
        self.assertTrue(body.endswith("## Checklist\n- [ ] d"))


class AIClientTest(unittest.TestCase):
    def test_error_messages(self):
        raw = json.dumps({"error": {"message": "API key not valid."}})
        self.assertIn("인증 실패", ai_client._http_error(400, raw, "m").message)
        self.assertIn("요청 한도 초과", ai_client._http_error(429, "", "m").message)
        self.assertIn("모델을 찾을 수 없음", ai_client._http_error(404, "{}", "m").message)

    def test_parse_response(self):
        def reply(parts, finish):
            return {"candidates": [{"content": {"parts": parts}, "finishReason": finish}]}
        result = ai_client._parse_response(reply([{"text": "생각", "thought": True}, {"text": "feat: a"}], "MAX_TOKENS"))
        self.assertEqual((result.text, result.truncated), ("feat: a", True))
        with self.assertRaises(AppError):
            ai_client._parse_response(reply([], "MAX_TOKENS"))
        with self.assertRaises(AppError):
            ai_client._parse_response({"promptFeedback": {"blockReason": "SAFETY"}})


class GitInfoTest(unittest.TestCase):
    def setUp(self):
        self.old = os.getcwd()
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)

    def test_flow(self):
        with self.assertRaises(AppError):  # git init 전
            git_info.collect_for_commit()
        self.git("init", "-b", "main")
        Path("한글.txt").write_text("1\n", encoding="utf-8")
        self.assertEqual(git_info.collect_for_commit().untracked, ["한글.txt"])

        self.git("add", ".")               # 첫 커밋 전에도 동작
        changes = git_info.collect_for_commit()
        self.assertEqual((changes.branch, changes.files), ("main", ["A  한글.txt"]))

        self.git("commit", "-m", "init")
        self.assertEqual(git_info.collect_for_commit().diff, "")

        self.git("switch", "-c", "feature/x")
        Path("한글.txt").write_text("2\n", encoding="utf-8")
        self.assertIn("+2", git_info.collect_for_commit().diff)
        self.git("commit", "-am", "change")
        self.assertEqual(git_info.collect_for_commit().diff, "")   # 커밋하면 일반 diff는 비지만
        self.assertIn("+2", git_info.collect_for_pr("main").diff)  # PR용 diff에는 남아 있다
        with self.assertRaises(AppError):
            git_info.collect_for_pr("no-such-branch")


class PromptTest(unittest.TestCase):
    def test_context_is_included(self):
        changes = git_info.Changes(branch="feature/x", status_count=1, files=["M  a.py"], diff="+1")
        system, user = prompts.build_prompt("pr", changes, "이유", "팀 규칙", truncated=True)
        self.assertIn("팀 규칙", system)
        for expected in ("feature/x", "이유", "M  a.py", "+1", "일부만"):
            self.assertIn(expected, user)


if __name__ == "__main__":
    unittest.main()
