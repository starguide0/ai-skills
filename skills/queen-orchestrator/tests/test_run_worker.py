#!/usr/bin/env python3
"""Stdlib unit tests for queen-orchestrator scripts/run_worker.py."""

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
DEFAULT_PROVIDERS_PATH = SKILL_ROOT / "resources" / "providers.default.json"

sys.path.insert(0, str(SCRIPTS_DIR))
import run_worker  # noqa: E402


def _make_worker_payload(role: str = "analyst", status: str = "OK") -> dict:
    return {
        "status": status,
        "role": role,
        "summary": "Completed task.",
        "verified_facts": [{"claim": "checked", "evidence": "file.py:1"}],
        "assumptions": [],
        "missing_facts": [],
        "changed_files": [],
        "checks": {"command": "pytest", "passed": True, "note": "ok"},
        "open_issues": [],
    }


def _make_request(work_dir: Path, **overrides) -> run_worker.WorkerRequest:
    defaults = dict(
        role="analyst",
        tier="standard",
        effort="",
        mode="direct-edit",
        sandbox="read-only",
        work_dir=str(work_dir),
        task_spec='{"goal": "test"}',
        prompt_text='{"goal": "test"}',
        raw_prompt=False,
        schema_path=run_worker.SCHEMA_PATH,
        custom_schema=None,
        context_files=[],
        include_diff=False,
        timeout_override=0,
        ttl_days=7,
        max_context_chars=0,
    )
    defaults.update(overrides)
    return run_worker.WorkerRequest(**defaults)


class TestSubprocessTree(unittest.TestCase):
    def test_timeout_terminates_grandchild(self):
        parent_code = (
            "import pathlib, subprocess, sys, time\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
            "pathlib.Path(sys.argv[1]).write_text(str(child.pid), encoding='ascii')\n"
            "time.sleep(30)\n"
        )
        with tempfile.TemporaryDirectory() as td:
            pid_file = Path(td) / "grandchild.pid"
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                run_worker.run_subprocess_tree(
                    [sys.executable, "-c", parent_code, str(pid_file)],
                    input="x" * (1024 * 1024),
                    timeout=1.5,
                )
            self.assertLess(time.monotonic() - started, 10, "timeout stalled on subprocess I/O")
            pid = int(pid_file.read_text(encoding="ascii"))
            self.assertGrandchildExited(pid)

    def assertGrandchildExited(self, pid):
        if os.name == "nt":
            import _winapi

            try:
                handle = _winapi.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
            except OSError as exc:
                if exc.winerror != 87:  # ERROR_INVALID_PARAMETER (PID is gone)
                    raise
                return
            try:
                self.assertEqual(_winapi.WaitForSingleObject(handle, 3000), 0)
            finally:
                _winapi.CloseHandle(handle)
        else:
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                try:
                    os.kill(pid, 0)
                    if sys.platform == "linux":
                        # An orphan can remain as a zombie until its new parent reaps it.
                        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
                        if state == "Z":
                            return
                except (ProcessLookupError, FileNotFoundError):
                    return
                time.sleep(0.02)
            self.fail(f"grandchild PID {pid} is still running")


class _FakeHTTPResponse:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestProvidersDefaultJson(unittest.TestCase):
    def test_default_providers_schema_and_flags(self):
        data = json.loads(DEFAULT_PROVIDERS_PATH.read_text(encoding="utf-8"))
        self.assertIn("read-only-json", data["routing"])
        providers = data["providers"]
        self.assertIs(providers["opencode-cli"]["supports_read_only"], False)
        for pid in ("local-ollama", "local-lmstudio", "openrouter-free"):
            self.assertEqual(providers[pid]["max_context_chars"], 60000)
            self.assertEqual(providers[pid]["capabilities"], ["analyst", "reviewer"])


class TestValidateAgainstSchema(unittest.TestCase):
    def test_rejects_bool_for_int_and_number(self):
        self.assertFalse(run_worker.validate_against_schema(True, {"type": "integer"}))
        self.assertFalse(run_worker.validate_against_schema(False, {"type": "integer"}))
        self.assertFalse(run_worker.validate_against_schema(True, {"type": "number"}))
        self.assertFalse(run_worker.validate_against_schema(False, {"type": "number"}))
        self.assertTrue(run_worker.validate_against_schema(True, {"type": "boolean"}))
        self.assertTrue(run_worker.validate_against_schema(3, {"type": "integer"}))
        self.assertTrue(run_worker.validate_against_schema(3.0, {"type": "integer"}))
        self.assertFalse(run_worker.validate_against_schema(3.5, {"type": "integer"}))
        self.assertFalse(run_worker.validate_against_schema(float("nan"), {"type": "number"}))
        self.assertFalse(run_worker.validate_against_schema(float("inf"), {"type": "number"}))

    def test_type_list_enum_const_and_boolean_schema(self):
        self.assertTrue(run_worker.validate_against_schema(None, {"type": ["string", "null"]}))
        self.assertFalse(run_worker.validate_against_schema(1, {"type": ["string", "null"]}))
        self.assertFalse(run_worker.validate_against_schema(True, {"enum": [1, "a"]}))
        self.assertTrue(run_worker.validate_against_schema(1, {"enum": [1, "a"]}))
        self.assertFalse(run_worker.validate_against_schema(True, {"const": 1}))
        self.assertTrue(run_worker.validate_against_schema(False, {"const": False}))
        self.assertTrue(run_worker.validate_against_schema("anything", True))
        self.assertFalse(run_worker.validate_against_schema("anything", False))

    def test_anyof_oneof_object_array_string_number_constraints(self):
        schema = {
            "type": "object",
            "required": ["id", "tags", "score", "choice"],
            "additionalProperties": False,
            "properties": {
                "id": {"type": "string", "minLength": 2},
                "tags": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 2,
                    "items": {"type": "string", "minLength": 1},
                },
                "score": {"type": "number", "minimum": 0, "maximum": 10},
                "choice": {
                    "oneOf": [
                        {"type": "integer", "minimum": 5},
                        {"type": "integer", "maximum": 5},
                    ]
                },
                "meta": {
                    "anyOf": [
                        {"type": "null"},
                        {"type": "object", "additionalProperties": {"type": "integer"}},
                    ]
                },
            },
        }
        valid = {"id": "ab", "tags": ["x"], "score": 5.5, "choice": 1, "meta": {"k": 2}}
        self.assertTrue(run_worker.validate_against_schema(valid, schema))

        bad_extra = {**valid, "extra": 1}
        self.assertFalse(run_worker.validate_against_schema(bad_extra, schema))

        bad_required = {"id": "ab", "tags": ["x"], "score": 5}
        self.assertFalse(run_worker.validate_against_schema(bad_required, schema))

        bad_min_len = {**valid, "id": "a"}
        self.assertFalse(run_worker.validate_against_schema(bad_min_len, schema))

        bad_items_min = {**valid, "tags": []}
        self.assertFalse(run_worker.validate_against_schema(bad_items_min, schema))

        bad_items_max = {**valid, "tags": ["a", "b", "c"]}
        self.assertFalse(run_worker.validate_against_schema(bad_items_max, schema))

        bad_min = {**valid, "score": -0.1}
        self.assertFalse(run_worker.validate_against_schema(bad_min, schema))

        bad_max = {**valid, "score": 10.1}
        self.assertFalse(run_worker.validate_against_schema(bad_max, schema))

        # choice=5 matches both oneOf branches -> invalid
        bad_oneof = {**valid, "choice": 5}
        self.assertFalse(run_worker.validate_against_schema(bad_oneof, schema))

        bad_anyof = {**valid, "meta": {"k": "not-int"}}
        self.assertFalse(run_worker.validate_against_schema(bad_anyof, schema))

    def test_tuple_items_validation(self):
        schema = {
            "type": "array",
            "items": [{"type": "string"}, {"type": "integer"}],
            "additionalItems": False,
        }
        self.assertTrue(run_worker.validate_against_schema(["a", 1], schema))
        self.assertFalse(run_worker.validate_against_schema(["a", 1, 2], schema))
        self.assertFalse(run_worker.validate_against_schema(["a", True], schema))


class TestAntiSycophancyLoader(unittest.TestCase):
    def test_builtin_fallback_ignores_gemini_home_files_when_env_unset(self):
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td)
            for rel in (".gemini/config/GEMINI.md", ".gemini/GEMINI.md"):
                target = fake_home / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    "# Anti-Sycophancy & Objective Reasoning\n\n"
                    "1. Custom host rule should not be auto-loaded.\n",
                    encoding="utf-8",
                )
            with mock.patch("pathlib.Path.home", return_value=fake_home), mock.patch.dict(
                os.environ, {}, clear=False
            ):
                os.environ.pop("QUEEN_ANTI_SYCOPHANCY_FILE", None)
                rules, source = run_worker.load_anti_sycophancy_rules_with_source()
            self.assertEqual(source, "builtin-fallback")
            self.assertEqual(rules, run_worker.DEFAULT_ANTI_SYCOPHANCY_RULES)

    def test_loads_from_env_file_and_strips_diagram_rule(self):
        with tempfile.TemporaryDirectory() as td:
            rules_file = Path(td) / "anti_sycophancy.md"
            rules_file.write_text(
                "# Anti-Sycophancy & Objective Reasoning\n\n"
                "1. Challenge Flawed Premises First: Cite evidence.\n"
                "2. Diagram-First by Default: Output an ASCII diagram first.\n"
                "3. State Uncertainty Plainly: Never guess.\n"
                "\n# Unrelated Section\n"
                "4. Should not be included.\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ, {"QUEEN_ANTI_SYCOPHANCY_FILE": str(rules_file)}, clear=False
            ):
                rules, source = run_worker.load_anti_sycophancy_rules_with_source()
            self.assertEqual(source, str(rules_file))
            self.assertIn("1. Challenge Flawed Premises First: Cite evidence.", rules)
            self.assertIn("3. State Uncertainty Plainly: Never guess.", rules)
            self.assertNotIn("Diagram-First", rules)
            self.assertNotIn("Should not be included", rules)

    def test_missing_or_empty_env_file_falls_back_to_builtin(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "missing.md"
            empty_section = Path(td) / "no_section.md"
            empty_section.write_text("# Other Heading\n1. Ignored.\n", encoding="utf-8")
            for candidate in (missing, empty_section):
                with mock.patch.dict(
                    os.environ, {"QUEEN_ANTI_SYCOPHANCY_FILE": str(candidate)}, clear=False
                ):
                    rules, source = run_worker.load_anti_sycophancy_rules_with_source()
                self.assertEqual(source, "builtin-fallback")
                self.assertEqual(rules, run_worker.DEFAULT_ANTI_SYCOPHANCY_RULES)


class TestWorkerRequestAndPrompt(unittest.TestCase):
    def test_raw_prompt_and_parse_response_custom_schema(self):
        with tempfile.TemporaryDirectory() as td:
            req = _make_request(
                Path(td),
                prompt_text="RAW PROMPT\r\nLINE2",
                raw_prompt=True,
                custom_schema={"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}},
            )
            self.assertEqual(req.prompt(include_schema_hint=True), "RAW PROMPT\r\nLINE2")
            self.assertEqual(req.parse_response('{"ok": true}'), {"ok": True})
            self.assertIs(req.parse_response('```json\n{"ok": true}\n```'), run_worker.INVALID_JSON)
            self.assertIs(req.parse_response('{"ok": NaN}'), run_worker.INVALID_JSON)

    def test_custom_schema_rejects_nan_number_and_accepts_false_literal(self):
        with tempfile.TemporaryDirectory() as td:
            req = _make_request(Path(td), custom_schema={"type": "boolean"})
            self.assertIs(req.parse_response("false"), False)
            req_num = _make_request(Path(td), custom_schema={"type": "number"})
            self.assertIs(req_num.parse_response("NaN"), run_worker.INVALID_JSON)
            self.assertIs(req_num.parse_response("Infinity"), run_worker.INVALID_JSON)


class TestContextPacker(unittest.TestCase):
    def test_packs_scope_and_context_skips_excluded_and_binary(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("print('a')\n", encoding="utf-8")
            (root / "b.py").write_text("print('b')\n", encoding="utf-8")
            (root / "bin.dat").write_bytes(b"\x00\x01\xff\xfe")
            for excluded in (".git", "node_modules", "dist", "__pycache__", ".venv"):
                d = root / excluded
                d.mkdir()
                (d / "ignored.txt").write_text("skip me", encoding="utf-8")

            req = _make_request(
                root,
                task_spec=json.dumps({"scope_files": ["a.py", ".git/ignored.txt", "node_modules/ignored.txt"]}),
                context_files=["a.py", "b.py", "bin.dat", "dist/ignored.txt", "__pycache__/ignored.txt", ".venv/ignored.txt"],
            )
            packed = run_worker.pack_context(req, 60000)
            self.assertIn('--- FILE "a.py" ---', packed)
            self.assertEqual(packed.count('--- FILE "a.py" ---'), 1)
            self.assertIn('--- FILE "b.py" ---', packed)
            self.assertNotIn("bin.dat", packed)
            self.assertNotIn("skip me", packed)

    def test_rejects_path_traversal_and_outside_absolute_path(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "repo"
            root.mkdir()
            outside = Path(td) / "outside.txt"
            outside.write_text("nope", encoding="utf-8")

            for bad in ("../outside.txt", str(outside)):
                req = _make_request(root, context_files=[bad])
                with self.assertRaises(ValueError) as ctx:
                    run_worker.pack_context(req, 60000)
                self.assertTrue(str(ctx.exception).startswith("context_path_outside_work_dir:"), str(ctx.exception))

    def test_blocks_all_sensitive_file_patterns(self):
        sensitive_names = [
            ".env",
            ".env.local",
            "server.pem",
            "private.key",
            "cert.p12",
            "cert.pfx",
            "id_rsa",
            "id_rsa.pub",
            "id_ed25519",
            "my_secret.txt",
            "aws_credential.json",
            "app.sqlite3",
            "local.db",
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name in sensitive_names:
                (root / name).write_text("sensitive", encoding="utf-8")
                req = _make_request(root, context_files=[name])
                with self.assertRaises(ValueError) as ctx:
                    run_worker.pack_context(req, 60000)
                self.assertEqual(str(ctx.exception), f"sensitive_context_blocked:{name}")

    def test_budget_exceeded_instead_of_truncation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "big.txt").write_text("x" * 200, encoding="utf-8")
            req = _make_request(root, context_files=["big.txt"])
            with self.assertRaises(ValueError) as ctx:
                run_worker.pack_context(req, 50)
            self.assertEqual(str(ctx.exception), "context_budget_exceeded")

    def test_include_diff_packs_text_diff_and_skips_binary_and_excluded(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            req = _make_request(root, include_diff=True)
            numstat = b"1\t0\tsrc.py\0-\t-\timg.png\02\t1\tdist/bundle.js\0"
            patch = b"diff --git a/src.py b/src.py\n+print(1)\n"
            with mock.patch.object(run_worker, "_git_diff", side_effect=[numstat, patch]) as gd:
                packed = run_worker.pack_context(req, 60000)
            self.assertIn("--- GIT DIFF ---", packed)
            self.assertIn("+print(1)", packed)
            self.assertEqual(gd.call_count, 2)


class TestRoutingAndProviders(unittest.TestCase):
    def test_routing_precedence(self):
        routing = {
            "read-only-json:heavy": ["p-ro-heavy"],
            "read-only-json": ["p-ro"],
            "analyst:heavy": ["p-an-heavy"],
            "analyst": ["p-an"],
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertEqual(
                run_worker.select_route(routing, _make_request(root, mode="read-only-json", tier="heavy"), "forced"),
                ["forced"],
            )
            self.assertEqual(
                run_worker.select_route(routing, _make_request(root, mode="read-only-json", tier="heavy"), ""),
                ["p-ro-heavy"],
            )
            self.assertEqual(
                run_worker.select_route(routing, _make_request(root, mode="read-only-json", tier="lite"), ""),
                ["p-ro"],
            )
            self.assertEqual(
                run_worker.select_route(routing, _make_request(root, mode="direct-edit", role="analyst", tier="heavy"), ""),
                ["p-an-heavy"],
            )
            self.assertEqual(
                run_worker.select_route(routing, _make_request(root, mode="direct-edit", role="analyst", tier="lite"), ""),
                ["p-an"],
            )
            self.assertEqual(
                run_worker.select_route(routing, _make_request(root, mode="direct-edit", role="reviewer", tier="lite"), ""),
                ["host-subagent"],
            )

    def test_opencode_read_only_gate_and_tier_models(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            req = _make_request(root, sandbox="read-only", tier="heavy")
            res, err, _ = run_worker.run_opencode_cli("opencode-cli", {"supports_read_only": False}, req)
            self.assertIs(res, run_worker.INVALID_JSON)
            self.assertEqual(err, "read_only_sandbox_unsupported")

            payload = _make_worker_payload()
            with mock.patch("shutil.which", return_value="/usr/bin/opencode"), mock.patch(
                "run_worker.run_subprocess_tree",
                return_value=subprocess.CompletedProcess(["opencode"], 0, stdout=json.dumps(payload), stderr=""),
            ) as srun, contextlib.redirect_stderr(io.StringIO()):
                res, err, meta = run_worker.run_opencode_cli(
                    "opencode-cli",
                    {
                        "supports_read_only": True,
                        "read_only_args": ["--readonly"],
                        "tier_models": {"heavy": "oc-heavy-model"},
                    },
                    req,
                )
            self.assertEqual(err, "")
            self.assertEqual(meta, {"model": "oc-heavy-model"})
            cmd = srun.call_args[0][0]
            self.assertIn("--model", cmd)
            self.assertIn("oc-heavy-model", cmd)
            self.assertIn("--readonly", cmd)

    def test_read_only_json_passes_disable_hooks_to_codex_cli_and_oss(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            custom_schema = {"type": "object", "required": ["answer"], "properties": {"answer": {"type": "string"}}}
            req = _make_request(root, mode="read-only-json", sandbox="read-only", custom_schema=custom_schema)

            def fake_codex_run(cmd, **kwargs):
                out_idx = cmd.index("-o") + 1
                Path(cmd[out_idx]).write_text('{"answer": "ok"}', encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch("shutil.which", return_value="/usr/bin/codex"), mock.patch.object(
                run_worker,
                "resolve_codex_tier",
                return_value={
                    "model": "tier-override-model",
                    "effort": "high",
                    "update_available": True,
                    "cli_version": "0.1.0",
                    "latest_version": "0.2.0",
                    "needs_review": True,
                },
            ), mock.patch.object(run_worker, "run_subprocess_tree", side_effect=fake_codex_run) as srun:
                stderr_buf = io.StringIO()
                with contextlib.redirect_stderr(stderr_buf):
                    res, err, meta = run_worker.run_codex_cli("openai-codex", {}, req)
            self.assertEqual(err, "")
            self.assertEqual(res, {"answer": "ok"})
            self.assertEqual(meta, {"model": "tier-override-model", "effort": "high"})
            cmd = srun.call_args[0][0]
            self.assertEqual(cmd[cmd.index("--disable") + 1], "hooks")
            self.assertIn("Codex CLI Update Available", stderr_buf.getvalue())

            with mock.patch("shutil.which", return_value="/usr/bin/codex"), mock.patch.object(
                run_worker, "probe_health", return_value=(True, None)
            ), mock.patch.object(run_worker, "run_subprocess_tree", side_effect=fake_codex_run) as srun_oss:
                res2, err2, meta2 = run_worker.run_codex_oss(
                    "codex-oss-ollama",
                    {"tier_models": {"standard": "qwen-coder"}},
                    req,
                )
            self.assertEqual(err2, "")
            self.assertEqual(res2, {"answer": "ok"})
            self.assertEqual(meta2, {"model": "qwen-coder"})
            cmd_oss = srun_oss.call_args[0][0]
            self.assertEqual(cmd_oss[cmd_oss.index("--disable") + 1], "hooks")


class TestMainCLI(unittest.TestCase):
    def _write_providers(self, cfg_dir: Path, cfg: dict) -> None:
        (cfg_dir / "providers.json").write_text(json.dumps(cfg), encoding="utf-8")

    def _run_main(self, argv: list[str], cfg_dir: Path) -> tuple[int, str, str]:
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        env = {"QUEEN_ORCHESTRATOR_CONFIG_DIR": str(cfg_dir)}
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(
            sys, "argv", ["run_worker.py", *argv]
        ), mock.patch("sys.stdin.isatty", return_value=True), contextlib.redirect_stdout(
            stdout_buf
        ), contextlib.redirect_stderr(stderr_buf):
            rc = run_worker.main()
        return rc, stdout_buf.getvalue(), stderr_buf.getvalue()

    def test_cli_timeout_defaults_and_precedence(self):
        codex_tier = {
            "model": "test-model", "effort": "high", "update_available": False, "needs_review": False,
        }

        def fake_run(cmd, **kwargs):
            payload = json.dumps(_make_worker_payload())
            if "-o" in cmd:
                Path(cmd[cmd.index("-o") + 1]).write_text(payload, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout=payload, stderr="")

        with tempfile.TemporaryDirectory() as td, mock.patch("shutil.which", return_value="worker"), mock.patch.object(
            run_worker, "resolve_codex_tier", return_value=codex_tier
        ), mock.patch.object(run_worker, "probe_health", return_value=(True, None)), mock.patch.object(
            run_worker, "run_subprocess_tree", side_effect=fake_run
        ) as runner:
            cfg_dir = Path(td)
            for provider_type, read_only_default in (("codex-cli", 240), ("codex-oss", 240), ("opencode-cli", 180)):
                cases = (
                    ("implementer", [], None, 480),
                    ("implementer", ["--sandbox", "read-only"], None, read_only_default),
                    ("implementer", ["--mode", "read-only-json"], None, read_only_default),
                    ("analyst", [], None, read_only_default),
                    ("reviewer", [], None, read_only_default),
                    ("implementer", ["--timeout", "0"], 91, 91),
                    ("implementer", ["--allow-host-env"], 91, 600),
                    ("implementer", ["--allow-host-env", "--timeout", "36"], 91, 36),
                )
                for role, flags, configured, expected in cases:
                    with self.subTest(provider=provider_type, role=role, flags=flags):
                        provider = {
                            "type": provider_type, "enabled": True, "model": "test-model",
                            "supports_read_only": True, "capabilities": ["implementer", "analyst", "reviewer"],
                        }
                        if configured is not None:
                            provider["timeout_sec"] = configured
                        self._write_providers(cfg_dir, {"providers": {"test-provider": provider}})
                        runner.reset_mock()
                        rc, out, _ = self._run_main(
                            ["--provider", "test-provider", "--role", role, "--task-spec", "test", *flags],
                            cfg_dir,
                        )
                        self.assertEqual(rc, 0)
                        self.assertEqual(json.loads(out)["status"], "OK")
                        self.assertEqual(runner.call_count, 1)
                        self.assertEqual(runner.call_args.kwargs["timeout"], expected)

    def test_default_direct_edit_backwards_compat_success_and_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_dir = root / "cfg"
            cfg_dir.mkdir()
            self._write_providers(
                cfg_dir,
                {
                    "schema_version": 1,
                    "sync_ttl_days": 7,
                    "routing": {"analyst": ["mock-http", "host-subagent"]},
                    "providers": {
                        "mock-http": {
                            "type": "openai-compat-http",
                            "enabled": True,
                            "base_url": "http://127.0.0.1:9999/v1",
                            "model": "m1",
                            "capabilities": ["analyst"],
                        },
                        "host-subagent": {
                            "type": "host-subagent",
                            "enabled": True,
                            "capabilities": ["analyst", "implementer", "reviewer"],
                        },
                    },
                },
            )
            worker_out = _make_worker_payload("analyst")
            http_resp = _FakeHTTPResponse({"choices": [{"message": {"content": json.dumps(worker_out)}}]})
            with mock.patch("urllib.request.urlopen", return_value=http_resp):
                rc, out, err = self._run_main(["--role", "analyst", "--task-spec", "check", "--work-dir", str(root)], cfg_dir)
            self.assertEqual(rc, 0)
            parsed = json.loads(out)
            self.assertEqual(parsed["_dispatch"]["provider"], "mock-http")
            self.assertIn("[queen-orchestrator] provider=mock-http", err)

            # All providers failed -> default mode returns exit 0 with FALLBACK_HOST_SUBAGENT on stdout
            rc2, out2, err2 = self._run_main(
                ["--role", "analyst", "--task-spec", "check", "--exclude-provider", "mock-http", "--work-dir", str(root)],
                cfg_dir,
            )
            self.assertEqual(rc2, 0)
            parsed2 = json.loads(out2)
            self.assertEqual(parsed2["status"], "FALLBACK_HOST_SUBAGENT")
            self.assertEqual(parsed2["_dispatch"]["skipped"], ["mock-http:excluded"])
            self.assertIn("mock-http:excluded", parsed2["open_issues"][0])
            self.assertIn("provider=host-subagent", err2)

    def test_custom_schema_pure_stdout_stderr_dispatch_and_exit3_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_dir = root / "cfg"
            cfg_dir.mkdir()
            schema_file = root / "custom.schema.json"
            schema_file.write_text(
                json.dumps(
                    {
                        "type": "object",
                        "required": ["verdict"],
                        "additionalProperties": False,
                        "properties": {"verdict": {"type": "string"}},
                    }
                ),
                encoding="utf-8",
            )
            self._write_providers(
                cfg_dir,
                {
                    "schema_version": 1,
                    "sync_ttl_days": 7,
                    "routing": {"read-only-json": ["mock-http", "host-subagent"]},
                    "providers": {
                        "mock-http": {
                            "type": "openai-compat-http",
                            "enabled": True,
                            "base_url": "http://127.0.0.1:9999/v1",
                            "tier_models": {"heavy": "m-heavy"},
                            "capabilities": ["analyst"],
                        },
                        "host-subagent": {
                            "type": "host-subagent",
                            "enabled": True,
                            "capabilities": ["analyst", "implementer", "reviewer"],
                        },
                    },
                },
            )
            # Even with --role implementer and --sandbox workspace-write, read-only-json forces read-only & allows HTTP
            http_resp = _FakeHTTPResponse({"choices": [{"message": {"content": '{"verdict": "PASS"}'}}]})
            with mock.patch("urllib.request.urlopen", return_value=http_resp):
                rc, out, err = self._run_main(
                    [
                        "--role", "implementer",
                        "--tier", "heavy",
                        "--mode", "read-only-json",
                        "--sandbox", "workspace-write",
                        "--output-schema", str(schema_file),
                        "--task-spec", "audit",
                        "--work-dir", str(root),
                    ],
                    cfg_dir,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out), {"verdict": "PASS"})
            self.assertNotIn("_dispatch", out)
            self.assertTrue(err.strip().startswith("[queen-orchestrator] dispatch="), err)
            dispatch = json.loads(err.strip().split("dispatch=", 1)[1])
            self.assertEqual(dispatch["provider"], "mock-http")
            self.assertEqual(dispatch["model"], "m-heavy")
            self.assertEqual(dispatch["sandbox"], "read-only")

            # Fallback under custom schema: empty stdout, exit 3, stderr dispatch JSON with status=FALLBACK_HOST_SUBAGENT
            rc_fb, out_fb, err_fb = self._run_main(
                [
                    "--role", "implementer",
                    "--mode", "read-only-json",
                    "--output-schema", str(schema_file),
                    "--exclude-provider", "mock-http",
                    "--task-spec", "audit",
                    "--work-dir", str(root),
                ],
                cfg_dir,
            )
            self.assertEqual(rc_fb, 3)
            self.assertEqual(out_fb, "")
            fb_dispatch = json.loads(err_fb.strip().split("dispatch=", 1)[1])
            self.assertEqual(fb_dispatch["status"], "FALLBACK_HOST_SUBAGENT")
            self.assertEqual(fb_dispatch["skipped"], ["mock-http:excluded"])

    def test_max_context_chars_override_and_prompt_file_and_direct_edit_role_gate(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_dir = root / "cfg"
            cfg_dir.mkdir()
            (root / "notes.txt").write_text("hello world " * 20, encoding="utf-8")
            prompt_file = root / "prompt.txt"
            prompt_file.write_bytes(b"RAW\r\nPROMPT")
            self._write_providers(
                cfg_dir,
                {
                    "schema_version": 1,
                    "sync_ttl_days": 7,
                    "routing": {"analyst": ["mock-http"], "implementer": ["mock-http"]},
                    "providers": {
                        "mock-http": {
                            "type": "openai-compat-http",
                            "enabled": True,
                            "base_url": "http://127.0.0.1:9999/v1",
                            "model": "m1",
                            "max_context_chars": 60000,
                            "capabilities": ["analyst"],
                        }
                    },
                },
            )
            rc, out, _ = self._run_main(
                [
                    "--role", "analyst",
                    "--prompt-file", str(prompt_file),
                    "--context-file", "notes.txt",
                    "--max-context-chars", "50",
                    "--work-dir", str(root),
                ],
                cfg_dir,
            )
            self.assertEqual(rc, 0)
            parsed = json.loads(out)
            self.assertEqual(parsed["status"], "FALLBACK_HOST_SUBAGENT")
            self.assertEqual(parsed["_dispatch"]["skipped"], ["mock-http:context_budget_exceeded"])

            # direct-edit + role=implementer skips HTTP provider with unsupported_role(implementer)
            rc_impl, out_impl, _ = self._run_main(
                ["--role", "implementer", "--task-spec", "edit", "--work-dir", str(root)],
                cfg_dir,
            )
            self.assertEqual(rc_impl, 0)
            self.assertEqual(
                json.loads(out_impl)["_dispatch"]["skipped"],
                ["mock-http:unsupported_role(implementer)"],
            )

            # Negative --max-context-chars fails with exit 2
            rc_neg, _, err_neg = self._run_main(
                ["--role", "analyst", "--task-spec", "x", "--max-context-chars", "-5", "--work-dir", str(root)],
                cfg_dir,
            )
            self.assertEqual(rc_neg, 2)
            self.assertIn("--max-context-chars", err_neg)

    def test_set_route_and_status(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_dir = root / "cfg"
            cfg_dir.mkdir()
            self._write_providers(
                cfg_dir,
                json.loads(DEFAULT_PROVIDERS_PATH.read_text(encoding="utf-8")),
            )
            rc1, out1, _ = self._run_main(["--set-route", "analyst:heavy", "local-ollama,host-subagent"], cfg_dir)
            self.assertEqual(rc1, 0)
            self.assertEqual(json.loads(out1)["routing"]["analyst:heavy"], ["local-ollama", "host-subagent"])

            rc2, out2, _ = self._run_main(["--set-route", "read-only-json", "openrouter-free,host-subagent"], cfg_dir)
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(out2)["routing"]["read-only-json"], ["openrouter-free", "host-subagent"])

            rc_bad, _, _ = self._run_main(["--set-route", "invalid-role:heavy", "host-subagent"], cfg_dir)
            self.assertEqual(rc_bad, 2)

            rc_status, out_status, _ = self._run_main(["--status"], cfg_dir)
            self.assertEqual(rc_status, 0)
            status_data = json.loads(out_status)
            self.assertIn("providers", status_data)
            self.assertIn("routing", status_data)


if __name__ == "__main__":
    unittest.main()
