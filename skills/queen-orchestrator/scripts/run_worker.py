#!/usr/bin/env python3
"""Host-agnostic, zero-file Queen-Worker dispatcher (pure Python 3 stdlib)."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
SCHEMA_PATH = SKILL_ROOT / "resources" / "worker-response.schema.json"
DEFAULT_PROVIDERS_PATH = SKILL_ROOT / "resources" / "providers.default.json"

sys.path.insert(0, str(SCRIPT_DIR))
import sync_models  # noqa: E402


REQUIRED_KEYS = {
    "status",
    "role",
    "summary",
    "verified_facts",
    "assumptions",
    "missing_facts",
    "changed_files",
    "checks",
    "open_issues",
}
WORKER_STATUSES = {"OK", "NEED_INFO", "BLOCKED", "FAILED"}
VALID_ROLES = {"analyst", "implementer", "reviewer"}


def load_providers_config() -> dict:
    default_cfg = json.loads(DEFAULT_PROVIDERS_PATH.read_text(encoding="utf-8"))
    cfg_dir = sync_models.get_config_dir()
    user_cfg = cfg_dir / "providers.json"
    try:
        cfg_dir.mkdir(parents=True, exist_ok=True)
        if not user_cfg.is_file():
            shutil.copyfile(DEFAULT_PROVIDERS_PATH, user_cfg)
        return json.loads(user_cfg.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_cfg


DEFAULT_ANTI_SYCOPHANCY_RULES = (
    "1. Challenge Flawed Premises First: If goal, questions[], or any premise contains a factual error, logical gap, or flawed assumption, do NOT agree with or silently work around it. Point out the flaw directly with concrete evidence in verified_facts[] and open_issues[], and stop without editing (status=\"NEED_INFO\" or \"BLOCKED\") if proceeding would implement a flawed premise.\n"
    "2. Accurate 5-Way Verdict: For evaluative, confirmation, or leading questions, state the exact verdict upfront in summary using one of: Yes | Partially true | No | Abstain (Cannot determine) | Out of scope — never use binary Y/N, \"Yes, but...\" hedging, or reflexive contrarianism.\n"
    "3. Skip Empty Praise and Habitual Agreement: Never include filler validation or automatic agreement.\n"
    "4. Hold Positions Unless Counter-Evidence Exists: Never flip an evidence-backed technical conclusion merely to appease; require new facts or counter-evidence.\n"
    "5. Surface Counter-Arguments and Trade-offs: Explicitly report downsides, failure modes, edge cases, and viable alternatives in open_issues[] or verified_facts[].\n"
    "6. State Uncertainty Plainly: Never fabricate confidence or guess; record unverified items in assumptions[] and missing_facts[] (or return status=\"NEED_INFO\")."
)


def _extract_anti_sycophancy_from_markdown(text: str) -> str:
    """Extract '# Anti-Sycophancy...' numbered rules while excluding Queen-only diagram rules."""
    lines = text.splitlines()
    in_section = False
    items: list[list[str]] = []
    current: list[str] = []

    for line in lines:
        stripped = line.strip()
        if re.match(r"^#{1,2}\s+.*anti[- ]?sycophancy", stripped, re.I):
            in_section = True
            continue
        if in_section and re.match(r"^#{1,2}\s+", stripped):
            break
        if not in_section:
            continue
        if re.match(r"^\d+\.\s+", stripped):
            if current:
                items.append(current)
            current = [line.rstrip()]
        elif current:
            current.append(line.rstrip())
    if current:
        items.append(current)

    kept: list[str] = []
    for item in items:
        block = "\n".join(item).strip()
        if re.search(r"diagram[- ]?first|ascii diagram|fenced code block", block, re.I):
            continue
        kept.append(block)
    return "\n".join(kept).strip()


def load_anti_sycophancy_rules_with_source() -> tuple[str, str]:
    """Load global Anti-Sycophancy rules (excluding Queen-only diagram rules), with host-agnostic fallback."""
    candidates: list[Path] = []
    env_path = os.environ.get("QUEEN_ANTI_SYCOPHANCY_FILE", "").strip()
    if env_path:
        candidates.append(Path(env_path).expanduser())
    home = Path.home()
    candidates.extend(
        [
            home / ".gemini" / "config" / "GEMINI.md",
            home / ".gemini" / "GEMINI.md",
        ]
    )
    for path in candidates:
        try:
            if path.is_file():
                extracted = _extract_anti_sycophancy_from_markdown(path.read_text(encoding="utf-8", errors="replace"))
                if extracted:
                    return extracted, str(path)
        except OSError:
            continue
    return DEFAULT_ANTI_SYCOPHANCY_RULES, "builtin-fallback"


def build_prompt(role: str, task_spec: str, include_schema_hint: bool = False) -> str:
    schema_block = ""
    if include_schema_hint:
        schema_block = (
            "\nRequired JSON keys (no extra keys): "
            "status (OK|NEED_INFO|BLOCKED|FAILED), role (analyst|implementer|reviewer), "
            "summary (string), verified_facts ([{claim,evidence}]), assumptions ([string]), "
            "missing_facts ([string]), changed_files ([string]), "
            "checks ({command,passed,note}), open_issues ([string]).\n"
        )
    anti_sycophancy_block, _ = load_anti_sycophancy_rules_with_source()
    return (
        "You are a headless worker executing a delegated task for a Queen orchestrator.\n"
        f"Assigned role: {role}\n"
        "Strict rules:\n"
        "1. Output ONLY valid JSON conforming to the response schema. No markdown fences, prose, apologies, or diagrams.\n"
        "2. NEVER guess or silently alter requirements. If any required file, symbol, or premise is missing or ambiguous, "
        'stop without editing and return status="NEED_INFO" (or "BLOCKED") with concrete items in missing_facts[]. '
        "If goal or any premise contains a factual error or logical gap, do NOT agree or force-fit it; report counter-evidence in verified_facts[] and open_issues[] and stop without editing if proceeding would implement a flawed premise.\n"
        "3. Separate verified_facts (exact file:line or executed command in evidence) from assumptions[].\n"
        '4. For role="implementer": edit only in-scope files, do NOT weaken existing tests, and run verification commands so checks reflects real execution.\n'
        "5. Keep summary <= 2 sentences and verified_facts <= 8 items.\n"
        "\nMandatory Anti-Sycophancy & Objective Reasoning (apply INSIDE the JSON fields only — never emit prose or diagrams outside JSON; "
        "put exact 5-way verdicts in summary for evaluative/leading questions, counter-evidence in verified_facts[], downsides/trade-offs in open_issues[], and unknowns in assumptions[]/missing_facts[]):\n"
        f"{anti_sycophancy_block}\n"
        f"{schema_block}\n"
        "--- TASK SPEC ---\n"
        f"{task_spec}\n"
    )


def validate_worker_payload(obj: object) -> dict | None:
    if not isinstance(obj, dict) or not REQUIRED_KEYS.issubset(obj.keys()):
        return None
    if obj.get("status") not in WORKER_STATUSES:
        return None
    if obj.get("role") not in VALID_ROLES:
        return None
    if not isinstance(obj.get("summary"), str):
        return None
    if not isinstance(obj.get("verified_facts"), list):
        return None
    checks = obj.get("checks")
    if not isinstance(checks, dict) or not isinstance(checks.get("passed"), bool):
        return None
    if not isinstance(obj.get("open_issues"), list):
        return None
    return obj


def extract_json_object(raw: str) -> dict | None:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        validated = validate_worker_payload(json.loads(text))
        if validated is not None:
            return validated
    except Exception:
        pass
    decoder = json.JSONDecoder()
    idx = 0
    while True:
        pos = text.find("{", idx)
        if pos == -1:
            break
        try:
            obj, end = decoder.raw_decode(text, pos)
            validated = validate_worker_payload(obj)
            if validated is not None:
                return validated
            idx = max(end, pos + 1)
        except Exception:
            idx = pos + 1
    return None


def probe_health(url: str, timeout_sec: float = 1.5) -> tuple[bool, dict | None]:
    if not url:
        return True, None
    req = urllib.request.Request(url, headers={"User-Agent": "queen-orchestrator"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                return True, json.loads(body)
            except Exception:
                return True, None
    except Exception:
        return False, None


def pick_auto_model(health_payload: dict | None) -> str | None:
    if not isinstance(health_payload, dict):
        return None
    if isinstance(health_payload.get("models"), list) and health_payload["models"]:
        first = health_payload["models"][0]
        if isinstance(first, dict) and first.get("name"):
            return str(first["name"])
    if isinstance(health_payload.get("data"), list) and health_payload["data"]:
        first = health_payload["data"][0]
        if isinstance(first, dict) and first.get("id"):
            return str(first["id"])
    return None


def resolve_codex_tier(provider_cfg: dict, tier: str, effort_override: str, ttl_days: int) -> dict:
    sync_models.sync_models(ttl_days=ttl_days, force=False, skip_update_check=False)
    reg_path = sync_models.get_config_dir() / "model-registry.json"
    reg = None
    if reg_path.is_file():
        try:
            reg = json.loads(reg_path.read_text(encoding="utf-8"))
        except Exception:
            reg = None

    fb = (provider_cfg.get("fallback_tiers") or {}).get(tier) or {"model": "gpt-6.2-sol", "effort": "medium"}
    tier_info = ((reg or {}).get("tiers") or {}).get(tier) or fb
    return {
        "model": str(tier_info.get("model", fb["model"])),
        "effort": effort_override or str(tier_info.get("effort", fb["effort"])),
        "update_available": bool((reg or {}).get("update_available")),
        "cli_version": str((reg or {}).get("cli_version", "")),
        "latest_version": str((reg or {}).get("latest_cli_version", "")),
        "needs_review": bool((reg or {}).get("needs_review")),
    }


def run_codex_cli(provider_cfg: dict, role: str, tier: str, effort: str, sandbox: str, work_dir: str, prompt: str, ttl_days: int) -> tuple[dict | None, str]:
    codex_bin = shutil.which("codex")
    if not codex_bin:
        return None, "codex binary not found on PATH"

    cfg = resolve_codex_tier(provider_cfg, tier, effort, ttl_days)
    use_user_cfg = bool(provider_cfg.get("use_user_config", False))
    timeout_sec = int(provider_cfg.get("timeout_sec", 240))

    def invoke(model_name: str, effort_lvl: str) -> tuple[int, str, str]:
        with tempfile.NamedTemporaryFile(prefix="qo-", suffix=".json", delete=False) as tf:
            temp_out = Path(tf.name)
        try:
            cmd = [
                codex_bin,
                "exec",
                "--ephemeral",
                "--color",
                "never",
                "-m",
                model_name,
                "-c",
                f"model_reasoning_effort={effort_lvl}",
                "-s",
                sandbox,
                "-C",
                work_dir,
                "--skip-git-repo-check",
                "--output-schema",
                str(SCHEMA_PATH),
                "-o",
                str(temp_out),
            ]
            if os.name == "nt" and not use_user_cfg:
                cmd.extend(["-c", 'windows.sandbox="elevated"'])
            if not use_user_cfg:
                cmd.append("--ignore-user-config")
            cmd.append("-")
            proc = subprocess.run(
                cmd,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
            )
            out_text = temp_out.read_text(encoding="utf-8", errors="replace") if temp_out.is_file() else ""
            return proc.returncode, out_text, proc.stderr or ""
        except (OSError, subprocess.SubprocessError) as exc:
            return -1, "", str(exc)
        finally:
            temp_out.unlink(missing_ok=True)

    rc, out_text, stderr_text = invoke(cfg["model"], cfg["effort"])
    if rc != 0 and re.search(r"model.*(not found|deprecated|unsupported|does not exist)|invalid_model", stderr_text, re.I):
        sync_models.sync_models(ttl_days=ttl_days, force=True, skip_update_check=True)
        new_cfg = resolve_codex_tier(provider_cfg, tier, effort, ttl_days)
        if new_cfg["model"] != cfg["model"]:
            cfg = new_cfg
            rc, out_text, stderr_text = invoke(cfg["model"], cfg["effort"])

    if rc != 0:
        snippet = stderr_text.strip()[-400:]
        return None, f"codex exited {rc}: {snippet}"

    parsed = extract_json_object(out_text)
    if parsed is None:
        return None, "codex returned non-schema JSON"

    if cfg["update_available"]:
        parsed["open_issues"].append(f"[Codex CLI Update Available] {cfg['cli_version']} -> {cfg['latest_version']}")
    if cfg["needs_review"]:
        parsed["open_issues"].append("[Model Registry] Model naming changed; review ~/.config/queen-orchestrator/model-registry.json.")
    return parsed, ""


def run_codex_oss(provider_cfg: dict, sandbox: str, work_dir: str, prompt: str) -> tuple[dict | None, str]:
    codex_bin = shutil.which("codex")
    if not codex_bin:
        return None, "codex binary not found"
    ok, payload = probe_health(str(provider_cfg.get("health_url", "")))
    if not ok:
        return None, "local OSS server unreachable"
    model_name = str(provider_cfg.get("model", "auto"))
    if model_name == "auto":
        model_name = pick_auto_model(payload) or ""
        if not model_name:
            return None, "no local OSS model detected"

    timeout_sec = int(provider_cfg.get("timeout_sec", 240))
    with tempfile.NamedTemporaryFile(prefix="qo-oss-", suffix=".json", delete=False) as tf:
        temp_out = Path(tf.name)
    try:
        cmd = [
            codex_bin,
            "exec",
            "--ephemeral",
            "--oss",
            "--local-provider",
            str(provider_cfg.get("local_provider", "ollama")),
            "--color",
            "never",
            "-m",
            model_name,
            "-s",
            sandbox,
            "-C",
            work_dir,
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--output-schema",
            str(SCHEMA_PATH),
            "-o",
            str(temp_out),
            "-",
        ]
        proc = subprocess.run(
            cmd,
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
        if proc.returncode != 0:
            return None, f"codex-oss exited {proc.returncode}"
        out_text = temp_out.read_text(encoding="utf-8", errors="replace") if temp_out.is_file() else ""
        parsed = extract_json_object(out_text)
        return (parsed, "") if parsed else (None, "codex-oss returned invalid JSON")
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"codex-oss error: {exc}"
    finally:
        temp_out.unlink(missing_ok=True)


def run_opencode_cli(provider_cfg: dict, work_dir: str, prompt: str) -> tuple[dict | None, str]:
    cmd_bin = shutil.which(str(provider_cfg.get("command", "opencode")))
    if not cmd_bin:
        return None, "opencode binary not found on PATH"
    timeout_sec = int(provider_cfg.get("timeout_sec", 180))
    try:
        proc = subprocess.run(
            [cmd_bin, "run"],
            input=prompt,
            cwd=work_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
        if proc.returncode != 0:
            return None, f"opencode exited {proc.returncode}"
        parsed = extract_json_object(proc.stdout)
        return (parsed, "") if parsed else (None, "opencode returned non-schema JSON")
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"opencode error: {exc}"


def run_openai_compat_http(provider_cfg: dict, prompt: str) -> tuple[dict | None, str]:
    api_key_env = str(provider_cfg.get("api_key_env", "")).strip()
    api_key = ""
    if api_key_env:
        api_key = os.environ.get(api_key_env, "").strip()
        if not api_key:
            return None, f"env {api_key_env} not set"

    health_url = str(provider_cfg.get("health_url", "")).strip()
    health_payload = None
    if health_url:
        ok, health_payload = probe_health(health_url)
        if not ok:
            return None, f"health check failed ({health_url})"

    model_name = str(provider_cfg.get("model", "auto")).strip()
    if model_name == "auto":
        model_name = pick_auto_model(health_payload) or ""
        if not model_name:
            return None, "no model available for auto selection"

    base_url = str(provider_cfg.get("base_url", "")).rstrip("/")
    url = f"{base_url}/chat/completions"
    headers = {"Content-Type": "application/json", "User-Agent": "queen-orchestrator"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    body = {
        "model": model_name,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Return ONLY a single strict JSON object matching the requested schema."},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    timeout_sec = int(provider_cfg.get("timeout_sec", 60))
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        content = data["choices"][0]["message"]["content"]
        parsed = extract_json_object(content)
        return (parsed, "") if parsed else (None, "HTTP provider returned non-schema JSON")
    except urllib.error.HTTPError as exc:
        return None, f"HTTP {exc.code}"
    except Exception as exc:
        return None, f"HTTP error: {exc}"


def save_providers_config(config: dict) -> Path:
    cfg_dir = sync_models.get_config_dir()
    cfg_dir.mkdir(parents=True, exist_ok=True)
    user_cfg = cfg_dir / "providers.json"
    user_cfg.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return user_cfg


def check_provider_status(pid: str, pcfg: dict) -> dict:
    enabled = bool(pcfg.get("enabled", False))
    ptype = str(pcfg.get("type", ""))
    caps = list(pcfg.get("capabilities") or [])
    if not enabled:
        return {"id": pid, "type": ptype, "state": "DISABLED", "detail": "enabled=false", "capabilities": caps}
    if ptype == "host-subagent":
        return {"id": pid, "type": ptype, "state": "READY", "detail": "native host fallback", "capabilities": caps}
    if ptype == "codex-cli":
        codex_bin = shutil.which("codex")
        if not codex_bin:
            return {"id": pid, "type": ptype, "state": "MISSING_BIN", "detail": "codex not on PATH", "capabilities": caps}
        ver = sync_models.get_local_codex_version() or "unknown"
        return {"id": pid, "type": ptype, "state": "READY", "detail": f"codex {ver}", "capabilities": caps}
    if ptype == "opencode-cli":
        cmd_name = str(pcfg.get("command", "opencode"))
        if not shutil.which(cmd_name):
            return {"id": pid, "type": ptype, "state": "MISSING_BIN", "detail": f"{cmd_name} not on PATH", "capabilities": caps}
        return {"id": pid, "type": ptype, "state": "READY", "detail": cmd_name, "capabilities": caps}
    if ptype == "codex-oss":
        if not shutil.which("codex"):
            return {"id": pid, "type": ptype, "state": "MISSING_BIN", "detail": "codex not on PATH", "capabilities": caps}
        ok, payload = probe_health(str(pcfg.get("health_url", "")))
        if not ok:
            return {"id": pid, "type": ptype, "state": "OFFLINE", "detail": str(pcfg.get("health_url", "")), "capabilities": caps}
        model = str(pcfg.get("model", "auto"))
        if model == "auto":
            model = pick_auto_model(payload) or "none"
        return {"id": pid, "type": ptype, "state": "READY", "detail": f"model={model}", "capabilities": caps}
    if ptype == "openai-compat-http":
        key_env = str(pcfg.get("api_key_env", "")).strip()
        if key_env and not os.environ.get(key_env, "").strip():
            return {"id": pid, "type": ptype, "state": "MISSING_KEY", "detail": f"env {key_env} unset", "capabilities": caps}
        health_url = str(pcfg.get("health_url", "")).strip()
        if health_url:
            ok, payload = probe_health(health_url)
            if not ok:
                return {"id": pid, "type": ptype, "state": "OFFLINE", "detail": health_url, "capabilities": caps}
            model = str(pcfg.get("model", "auto"))
            if model == "auto":
                model = pick_auto_model(payload) or "none"
            return {"id": pid, "type": ptype, "state": "READY", "detail": f"model={model}", "capabilities": caps}
        return {"id": pid, "type": ptype, "state": "READY", "detail": f"model={pcfg.get('model')}", "capabilities": caps}
    return {"id": pid, "type": ptype, "state": "UNKNOWN", "detail": "unrecognized type", "capabilities": caps}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Queen-Worker zero-file dispatcher.")
    parser.add_argument("--role", choices=["analyst", "implementer", "reviewer"], default="analyst")
    parser.add_argument("--tier", choices=["lite", "standard", "heavy", "vision"], default="standard")
    parser.add_argument("--sandbox", choices=["read-only", "workspace-write"], default="")
    parser.add_argument("--effort", choices=["", "low", "medium", "high", "xhigh"], default="")
    parser.add_argument("--provider", default="", help="Optional single provider ID override.")
    parser.add_argument("--work-dir", default=os.getcwd())
    parser.add_argument("--task-spec", default="")
    parser.add_argument("--task-spec-b64", default="")
    parser.add_argument("--status", action="store_true", help="Inspect provider readiness and active routing.")
    parser.add_argument("--enable", metavar="PROVIDER", default="", help="Enable a provider in user providers.json.")
    parser.add_argument("--disable", metavar="PROVIDER", default="", help="Disable a provider in user providers.json.")
    parser.add_argument("--set-route", nargs=2, metavar=("ROLE", "PROVIDERS_CSV"), help="Set comma-separated provider order for a role.")
    args = parser.parse_args()

    config = load_providers_config()

    if args.enable or args.disable or args.set_route:
        providers = config.setdefault("providers", {})
        if args.enable:
            if args.enable not in providers:
                print(f"Error: unknown provider '{args.enable}'", file=sys.stderr)
                return 2
            providers[args.enable]["enabled"] = True
        if args.disable:
            if args.disable not in providers:
                print(f"Error: unknown provider '{args.disable}'", file=sys.stderr)
                return 2
            providers[args.disable]["enabled"] = False
        if args.set_route:
            r_role, r_csv = args.set_route
            if r_role not in VALID_ROLES:
                print(f"Error: role must be one of {sorted(VALID_ROLES)}", file=sys.stderr)
                return 2
            items = [p.strip() for p in r_csv.split(",") if p.strip()]
            unknown = [p for p in items if p not in providers]
            if unknown:
                print(f"Error: unknown providers {unknown}", file=sys.stderr)
                return 2
            config.setdefault("routing", {})[r_role] = items
        saved = save_providers_config(config)
        print(json.dumps({"updated": str(saved), "routing": config.get("routing")}, ensure_ascii=False, indent=2))
        return 0

    if args.status:
        providers = config.get("providers") or {}
        _, anti_sycophancy_src = load_anti_sycophancy_rules_with_source()
        report = {
            "config_file": str(sync_models.get_config_dir() / "providers.json"),
            "anti_sycophancy_source": anti_sycophancy_src,
            "routing": config.get("routing") or {},
            "providers": [check_provider_status(pid, pcfg) for pid, pcfg in providers.items()],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    task_spec = args.task_spec
    if not task_spec and args.task_spec_b64:
        try:
            task_spec = base64.b64decode(args.task_spec_b64).decode("utf-8")
        except Exception as exc:
            print(f"Error: invalid --task-spec-b64 payload: {exc}", file=sys.stderr)
            return 2
    if not task_spec and not sys.stdin.isatty():
        task_spec = sys.stdin.read()
    if not task_spec.strip():
        print("Error: provide --task-spec, --task-spec-b64, or stdin.", file=sys.stderr)
        return 2

    sandbox = args.sandbox or ("workspace-write" if args.role == "implementer" else "read-only")
    ttl_days = int(config.get("sync_ttl_days", 7))
    providers = config.get("providers") or {}
    route = [args.provider] if args.provider else list((config.get("routing") or {}).get(args.role, ["host-subagent"]))

    skip_log: list[str] = []
    for pid in route:
        pcfg = providers.get(pid)
        if not pcfg or not pcfg.get("enabled", False):
            skip_log.append(f"{pid}:disabled_or_missing")
            continue
        if args.role not in (pcfg.get("capabilities") or []):
            skip_log.append(f"{pid}:unsupported_role({args.role})")
            continue

        ptype = pcfg.get("type")
        if ptype == "host-subagent":
            break

        if ptype == "codex-cli":
            prompt = build_prompt(args.role, task_spec, include_schema_hint=False)
            res, err = run_codex_cli(pcfg, args.role, args.tier, args.effort, sandbox, args.work_dir, prompt, ttl_days)
        elif ptype == "codex-oss":
            prompt = build_prompt(args.role, task_spec, include_schema_hint=False)
            res, err = run_codex_oss(pcfg, sandbox, args.work_dir, prompt)
        elif ptype == "opencode-cli":
            prompt = build_prompt(args.role, task_spec, include_schema_hint=True)
            res, err = run_opencode_cli(pcfg, args.work_dir, prompt)
        elif ptype == "openai-compat-http":
            prompt = build_prompt(args.role, task_spec, include_schema_hint=True)
            res, err = run_openai_compat_http(pcfg, prompt)
        else:
            res, err = None, f"unknown type {ptype}"

        if res is not None:
            print(json.dumps(res, ensure_ascii=False))
            return 0
        skip_log.append(f"{pid}:{err}")

    fallback_resp = {
        "status": "FALLBACK_HOST_SUBAGENT",
        "role": args.role,
        "summary": "No configured external worker succeeded; delegate this TaskSpec to the host native lightweight subagent (or handle directly in Queen if host has no subagent tool).",
        "verified_facts": [],
        "assumptions": [],
        "missing_facts": [],
        "changed_files": [],
        "checks": {"command": "run_worker.py", "passed": False, "note": "Fallback to host-subagent triggered."},
        "open_issues": [f"[Provider Fallback Trace] {'; '.join(skip_log)}"],
    }
    print(json.dumps(fallback_resp, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
