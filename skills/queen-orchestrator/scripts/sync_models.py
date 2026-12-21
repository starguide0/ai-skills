#!/usr/bin/env python3
"""0-token model catalog & CLI update checker for queen-orchestrator."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request


def get_config_dir() -> Path:
    base = os.environ.get("QUEEN_ORCHESTRATOR_CONFIG_DIR")
    if base:
        return Path(base)
    return Path.home() / ".config" / "queen-orchestrator"


def get_codex_home() -> Path:
    env_home = os.environ.get("CODEX_HOME")
    return Path(env_home) if env_home else Path.home() / ".codex"


def parse_semver(text: str) -> str | None:
    m = re.search(r"(\d+\.\d+\.\d+)", text or "")
    return m.group(1) if m else None


def semver_tuple(ver: str) -> tuple[int, ...]:
    return tuple(int(p) for p in ver.split("."))


def get_local_codex_version() -> str | None:
    codex_bin = shutil.which("codex")
    if not codex_bin:
        return None
    try:
        proc = subprocess.run(
            [codex_bin, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return parse_semver(proc.stdout + " " + proc.stderr) or "unknown"
    except Exception:
        return None


def get_latest_github_version(timeout_sec: int = 3) -> str | None:
    req = urllib.request.Request(
        "https://api.github.com/repos/openai/codex/releases/latest",
        headers={"User-Agent": "queen-orchestrator-sync"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return parse_semver(data.get("tag_name", ""))
    except Exception:
        return None


def pick_effort(model_obj: dict, preferred: list[str]) -> str:
    levels = model_obj.get("supported_reasoning_levels") or []
    supported = {lvl.get("effort") for lvl in levels if isinstance(lvl, dict)}
    for p in preferred:
        if p in supported:
            return p
    return model_obj.get("default_reasoning_level") or "medium"


def sync_models(ttl_days: int = 7, force: bool = False, skip_update_check: bool = False) -> dict:
    cfg_dir = get_config_dir()
    try:
        cfg_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    registry_path = cfg_dir / "model-registry.json"
    cache_path = get_codex_home() / "models_cache.json"

    cli_version = get_local_codex_version()
    if cli_version is None:
        return {"synced": False, "reason": "codex_not_installed", "codex_installed": False}

    cache = None
    if cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cache = None

    cache_etag = str(cache.get("etag", "")) if isinstance(cache, dict) else ""
    cache_fetched_at = str(cache.get("fetched_at", "")) if isinstance(cache, dict) else ""

    existing = None
    if registry_path.is_file():
        try:
            existing = json.loads(registry_path.read_text(encoding="utf-8"))
        except Exception:
            existing = None

    reasons: list[str] = []
    if force:
        reasons.append("force")
    if existing is None:
        reasons.append("missing_registry")
    else:
        try:
            synced_dt = datetime.fromisoformat(existing["synced_at"].replace("Z", "+00:00"))
            age_days = (datetime.now(timezone.utc) - synced_dt).total_seconds() / 86400.0
            if age_days >= ttl_days:
                reasons.append("ttl_expired")
        except Exception:
            reasons.append("invalid_timestamp")
        if existing.get("cli_version") != cli_version:
            reasons.append("cli_version_changed")
        if cache is not None and (
            existing.get("cache_etag") != cache_etag
            or existing.get("cache_fetched_at") != cache_fetched_at
        ):
            reasons.append("models_cache_changed")

    if not reasons:
        return {
            "synced": False,
            "reason": "up_to_date",
            "codex_installed": True,
            "cli_version": existing.get("cli_version"),
            "synced_at": existing.get("synced_at"),
            "update_available": bool(existing.get("update_available")),
            "needs_review": bool(existing.get("needs_review")),
        }

    models = (cache or {}).get("models") or []
    if not models:
        return {
            "synced": False,
            "reason": "models_cache_missing_or_empty",
            "codex_installed": True,
            "cli_version": cli_version,
        }

    visible = [m for m in models if m.get("visibility") == "list"] or list(models)
    sorted_models = sorted(
        visible,
        key=lambda m: int(m["priority"]) if m.get("priority") is not None else 9999,
    )

    def find_first(slug_pat: str, desc_pat: str) -> dict | None:
        for m in sorted_models:
            slug = str(m.get("slug", ""))
            desc = str(m.get("description", ""))
            if re.search(slug_pat, slug, re.I) or re.search(desc_pat, desc, re.I):
                return m
        return None

    std_m = find_first(r"sol", r"go-to model for coding")
    hvy_m = find_first(r"astra", r"most capable")
    lit_m = find_first(r"luna|mini|nano", r"affordable|easier tasks|simpler tasks")
    vis_m = find_first(r"terra", r"visual understanding")

    needs_review = False
    if std_m is None:
        std_m = sorted_models[0]
        needs_review = True
    if hvy_m is None:
        hvy_m = std_m
        needs_review = True
    if lit_m is None:
        lit_m = std_m
        needs_review = True
    if vis_m is None:
        vis_m = std_m

    latest_remote = None
    update_available = False
    if not skip_update_check:
        latest_remote = get_latest_github_version()
        if latest_remote and parse_semver(cli_version):
            try:
                update_available = semver_tuple(latest_remote) > semver_tuple(cli_version)
            except Exception:
                update_available = False
    elif existing is not None:
        latest_remote = existing.get("latest_cli_version")
        update_available = bool(existing.get("update_available"))

    registry = {
        "synced_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ttl_days": ttl_days,
        "sync_triggers": reasons,
        "cli_version": cli_version,
        "latest_cli_version": latest_remote or cli_version,
        "update_available": update_available,
        "cache_etag": cache_etag,
        "cache_fetched_at": cache_fetched_at,
        "needs_review": needs_review,
        "tiers": {
            "lite": {"model": lit_m["slug"], "effort": pick_effort(lit_m, ["low", "medium"])},
            "standard": {"model": std_m["slug"], "effort": pick_effort(std_m, ["medium", "low"])},
            "heavy": {"model": hvy_m["slug"], "effort": pick_effort(hvy_m, ["high", "xhigh", "medium"])},
            "vision": {"model": vis_m["slug"], "effort": pick_effort(vis_m, ["medium", "low"])},
        },
    }
    try:
        registry_path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    return {
        "synced": True,
        "reason": ",".join(reasons),
        "codex_installed": True,
        "cli_version": registry["cli_version"],
        "latest_cli_version": registry["latest_cli_version"],
        "update_available": registry["update_available"],
        "needs_review": registry["needs_review"],
        "tiers": registry["tiers"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync local Codex model registry.")
    parser.add_argument("--ttl-days", type=int, default=7)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--skip-update-check", action="store_true")
    args = parser.parse_args()
    result = sync_models(args.ttl_days, args.force, args.skip_update_check)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
