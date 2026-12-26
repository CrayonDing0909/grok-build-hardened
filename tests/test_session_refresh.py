import contextlib
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ask_grok.py"
SIGN_IN_PHRASE = "請 Dylan 重新登入 Grok"

FAKE_GROK = r'''#!/usr/bin/python3
import json, os, subprocess, sys, time
SCENARIO = __SCENARIO__
STATE = __STATE__
CALLS = __CALLS__
PIDS = __PIDS__
RESPONSE = __RESPONSE__
args = sys.argv[1:]
if args == ["--version"]:
    print("grok 1.0.46")
    sys.exit(0)
with open(CALLS, "a") as fh:
    fh.write(json.dumps({"argv": args, "home": os.environ.get("HOME")}) + "\n")
if "models" in args:
    if SCENARIO == "refresh_ok":
        with open(STATE, "w") as fh:
            fh.write("refreshed")
        print("grok-4.7")
        print("grok-4.7-mini")
        sys.exit(0)
    if SCENARIO == "unauthenticated":
        print("Error: not authenticated. Run `grok login` to sign in.", file=sys.stderr)
        sys.exit(1)
    if SCENARIO == "hang":
        child = subprocess.Popen(["/bin/sleep", "1000"])
        with open(PIDS, "w") as fh:
            fh.write("%d %d" % (os.getpid(), child.pid))
        while True:
            time.sleep(1)
if not os.path.exists(STATE):
    print("Couldn't set model 'grok-4.7': unknown model id", file=sys.stderr)
    sys.exit(1)
print(RESPONSE)
'''
GROK_TEXT = "LOBSTER-READONLY-47"
DEFAULT_RESPONSE = {"text": GROK_TEXT, "modelUsage": {"grok-4.7": {}}}


def load_module():
    spec = importlib.util.spec_from_file_location("ask_grok_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class SessionRefreshTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ask-grok-test-")).resolve()
        self.grok_home = self.tmp / "grok-home"
        self.grok_home.mkdir()
        auth = self.grok_home / "auth.json"
        auth.write_text("{}", encoding="utf-8")
        auth.chmod(0o600)
        self.state = self.tmp / "refreshed.flag"
        self.calls = self.tmp / "calls.jsonl"
        self.pids = self.tmp / "pids.txt"
        self.module = load_module()

    def tearDown(self):
        if self.pids.exists():
            for pid in self.pids.read_text().split():
                try:
                    os.kill(int(pid), 9)
                except (ProcessLookupError, ValueError):
                    pass
        import shutil
        shutil.rmtree(str(self.tmp), ignore_errors=True)

    def install_fake(self, scenario, response):
        source = (
            FAKE_GROK.replace("__SCENARIO__", repr(scenario))
            .replace("__STATE__", repr(str(self.state)))
            .replace("__CALLS__", repr(str(self.calls)))
            .replace("__PIDS__", repr(str(self.pids)))
            .replace("__RESPONSE__", repr(json.dumps(response)))
        )
        fake = self.tmp / "grok"
        fake.write_text(source, encoding="utf-8")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        return fake

    def run_wrapper(self, scenario, refresh_timeout=2, response=DEFAULT_RESPONSE):
        fake = self.install_fake(scenario, response)
        m = self.module
        out, err = io.StringIO(), io.StringIO()
        argv = ["ask_grok.py", "--mode", "consult", "--prompt", "SECRET-PROMPT-MARKER", "--timeout", "20"]
        with mock.patch.object(m, "GROK_BIN", fake), \
                mock.patch.object(m, "GROK_HOME", self.grok_home), \
                mock.patch.object(m, "ISOLATED_HOME", self.tmp / "isolated"), \
                mock.patch.object(m, "DEFAULT_CWD", self.tmp / "scratch"), \
                mock.patch.object(m, "REFRESH_TIMEOUT_S", refresh_timeout, create=True), \
                mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            start = time.monotonic()
            code = m.main()
            elapsed = time.monotonic() - start
        self.output = out.getvalue() + err.getvalue()
        stream = out.getvalue() if code == 0 else err.getvalue()
        return code, json.loads(stream), elapsed

    def recorded_calls(self):
        if not self.calls.exists():
            return []
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def test_expired_session_is_refreshed_before_sandboxed_call(self):
        code, payload, _ = self.run_wrapper("refresh_ok")
        self.assertEqual(payload, {
            "ok": True,
            "model": "grok-4.7",
            "route": "grok-4.7",
            "mode": "consult",
            "text": "LOBSTER-READONLY-47",
        })
        self.assertEqual(code, 0)

    def test_hanging_refresh_reports_sign_in_and_leaves_no_process(self):
        code, payload, elapsed = self.run_wrapper("hang", refresh_timeout=2)
        self.assertNotEqual(code, 0)
        self.assertEqual(set(payload), {"ok", "error"})
        self.assertFalse(payload["ok"])
        self.assertIn(SIGN_IN_PHRASE, payload["error"])
        self.assertNotIn("unknown model", payload["error"])
        self.assertLess(elapsed, 10)
        pids = [int(p) for p in self.pids.read_text().split()]
        deadline = time.monotonic() + 3
        while any(pid_alive(p) for p in pids) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual([p for p in pids if pid_alive(p)], [])
        self.assertFalse(any("models" not in c["argv"] for c in self.recorded_calls()),
                         "sandboxed model call must not run after a failed refresh")

    def test_unauthenticated_refresh_reports_sign_in(self):
        code, payload, _ = self.run_wrapper("unauthenticated")
        self.assertNotEqual(code, 0)
        self.assertEqual(set(payload), {"ok", "error"})
        self.assertIn(SIGN_IN_PHRASE, payload["error"])
        self.assertNotIn("unknown model", payload["error"])

    def test_refresh_sends_no_prompt_and_model_call_keeps_sandbox(self):
        self.run_wrapper("refresh_ok")
        calls = self.recorded_calls()
        refresh = [c for c in calls if "models" in c["argv"]]
        model = [c for c in calls if "models" not in c["argv"]]
        self.assertEqual([c["argv"] for c in refresh], [["--no-auto-update", "models"]])
        self.assertEqual(refresh[0]["home"], str(self.tmp / "isolated"))
        self.assertEqual(len(model), 1)
        argv = model[0]["argv"]
        self.assertEqual(argv[argv.index("--sandbox") + 1], "strict")
        self.assertEqual(argv[argv.index("--tools") + 1], "read_file,grep,list_dir")
        self.assertEqual(argv[argv.index("--model") + 1], "grok-4.7")
        self.assertIn("--disable-web-search", argv)
        self.assertLess(calls.index(refresh[0]), calls.index(model[0]))

    def assert_route_rejected(self, response):
        code, payload, _ = self.run_wrapper("refresh_ok", response=response)
        self.assertEqual(code, 3)
        self.assertIs(payload["ok"], False)
        self.assertNotIn(GROK_TEXT, self.output)
        return payload

    def test_missing_model_usage_fails_closed(self):
        self.assert_route_rejected({"text": GROK_TEXT})

    def test_null_model_usage_fails_closed(self):
        self.assert_route_rejected({"text": GROK_TEXT, "modelUsage": None})

    def test_empty_model_usage_fails_closed(self):
        self.assert_route_rejected({"text": GROK_TEXT, "modelUsage": {}})

    def test_extra_model_after_pinned_model_fails_closed(self):
        payload = self.assert_route_rejected(
            {"text": GROK_TEXT, "modelUsage": {"grok-4.7": {}, "other-model": {}}})
        self.assertIn("other-model", payload["route"])

    def test_extra_model_before_pinned_model_fails_closed(self):
        self.assert_route_rejected(
            {"text": GROK_TEXT, "modelUsage": {"other-model": {}, "grok-4.7": {}}})

    def test_only_another_model_fails_closed(self):
        payload = self.assert_route_rejected(
            {"text": GROK_TEXT, "modelUsage": {"other-model": {}}})
        self.assertEqual(payload["route"], "other-model")

    def test_non_object_model_usage_fails_closed(self):
        for usage in ("grok-4.7", GROK_TEXT, ["grok-4.7"], [], 47, 0, True, False, ""):
            with self.subTest(modelUsage=usage):
                self.assert_route_rejected({"text": GROK_TEXT, "modelUsage": usage})

    def test_non_object_response_fails_closed(self):
        self.assert_route_rejected([DEFAULT_RESPONSE])


if __name__ == "__main__":
    unittest.main()
