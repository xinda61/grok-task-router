"""离线测试：用本地假服务器代替 Grok API，不需要 API Key，也不联网。"""
import io
import json
import os
import sys
import threading
import unittest
from contextlib import redirect_stdout, redirect_stderr
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import router

AGENTS = ["dsh", "ZCode", "WorkBuddy"]
GOOD = {
    "difficulty": "中等", "reason": "涉及两个文件", "executor": "WorkBuddy",
    "verifier": "ZCode", "steps": ["读配置", "改脚本"],
    "done_criteria": ["脚本能跑通"], "do_not_touch": [], "ask_user_first": False,
}


class FakeGrok(BaseHTTPRequestHandler):
    reply = GOOD
    status = 200
    seen = {}

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        FakeGrok.seen = {
            "path": self.path,
            "auth": self.headers.get("Authorization"),
            "body": json.loads(self.rfile.read(n)),
        }
        payload = {"output": [{"type": "message", "content": [
            {"type": "output_text", "text": json.dumps(FakeGrok.reply, ensure_ascii=False)}]}]}
        raw = json.dumps(payload).encode()
        self.send_response(FakeGrok.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


class RouterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), FakeGrok)
        cls.url = "http://127.0.0.1:%d/v1" % cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        FakeGrok.reply, FakeGrok.status = GOOD, 200
        os.environ["XAI_API_KEY"] = "test-key"

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = router.main(list(argv) + ["--base-url", self.url])
        return code, out.getvalue(), err.getvalue()

    def test_end_to_end_brief(self):
        code, out, _ = self.run_cli("把日志脚本改成按天切分")
        self.assertEqual(code, 0)
        self.assertIn("**执行**：WorkBuddy", out)
        self.assertIn("**校验**：ZCode", out)
        self.assertIn("脚本能跑通", out)
        self.assertEqual(FakeGrok.seen["path"], "/v1/responses")
        self.assertEqual(FakeGrok.seen["auth"], "Bearer test-key")
        self.assertEqual(FakeGrok.seen["body"]["input"], "把日志脚本改成按天切分")

    def test_json_output(self):
        code, out, _ = self.run_cli("x", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["difficulty"], "中等")

    def test_hard_task_always_asks_user(self):
        FakeGrok.reply = dict(GOOD, difficulty="困难", ask_user_first=False)
        code, out, _ = self.run_cli("重构整个模块")
        self.assertEqual(code, 0)
        self.assertIn("先给用户看计划", out)

    def test_same_executor_and_verifier_rejected(self):
        FakeGrok.reply = dict(GOOD, verifier="WorkBuddy")
        code, _, err = self.run_cli("x")
        self.assertEqual(code, 1)
        self.assertIn("不能是同一个", err)

    def test_unknown_agent_rejected(self):
        FakeGrok.reply = dict(GOOD, executor="Claude")
        code, _, err = self.run_cli("x")
        self.assertEqual(code, 1)
        self.assertIn("不在团队成员里", err)

    def test_bad_difficulty_rejected(self):
        with self.assertRaises(ValueError):
            router.parse_plan(json.dumps(dict(GOOD, difficulty="hard")), AGENTS)

    def test_http_error_reported(self):
        FakeGrok.status = 401
        code, _, err = self.run_cli("x")
        self.assertEqual(code, 1)
        self.assertIn("HTTP 401", err)

    def test_missing_key(self):
        del os.environ["XAI_API_KEY"]
        code, _, err = self.run_cli("x")
        self.assertEqual(code, 2)
        self.assertIn("XAI_API_KEY", err)

    def test_fenced_json_and_chat_shape(self):
        plan = router.parse_plan("```json\n%s\n```" % json.dumps(GOOD), AGENTS)
        self.assertEqual(plan["executor"], "WorkBuddy")
        self.assertEqual(router.extract_text(
            {"choices": [{"message": {"content": "hi"}}]}), "hi")


if __name__ == "__main__":
    unittest.main()
