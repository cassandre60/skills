#!/usr/bin/env python3
"""PR risk classification and the safe-auto merge lane (issue #180).

`classify_risk` is a pure function of a PR's file diff. `auto_merge` is the
deterministic lane behind `fleet.py auto-merge`: it merges only PRs in the
configured merge classes (default SAFE = test/docs/ledger-only diffs) whose
checks are green for the current head SHA, and only under
`fleet.merge_policy: safe-auto`. On strict-protection repos a BEHIND PR gets
its branch updated and merges on a later pass (the stateless wake cadence
outruns CI); `--wait-seconds` opts into polling within one run. Every
decision is audited to `.autonomous/merges.jsonl`.
"""

from __future__ import annotations

import argparse
import datetime
import fnmatch
import json
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from common import EXIT_OK, eprint, load_config, main_repo_root

AUTO_MERGE_SCHEMA = "auto-merge/1"
DEFAULT_MERGE_CLASSES = ("SAFE",)
MERGEABLE_CLASSES = ("SAFE", "LOW")
MERGE_MAX_PER_RUN_DEFAULT = 5


class GhError(Exception):
    """A gh invocation failed; the lane records it and moves on."""


def _is_protected(path: str, protected_patterns: Sequence[str]) -> bool:
    for pat in protected_patterns:
        pat = str(pat).strip()
        if not pat or pat.startswith("#"):
            continue
        if path == pat or fnmatch.fnmatch(path, pat):
            return True
        if pat.endswith("/") and path.startswith(pat):
            return True
    return False


def _is_safe_path(path: str) -> bool:
    """Test-only, docs-only, or ledger paths. Generic filename shapes only —
    project globs belong in config (R-12), these are stack conventions."""
    p = path.replace("\\", "/").lstrip("./")
    parts = [seg for seg in p.split("/") if seg]
    if not parts:
        return False
    base = parts[-1]
    if base.endswith(".md") or parts[0] == "docs":
        return True
    if "test" in parts or "tests" in parts:
        return True
    if base.startswith("test_") or "_test." in base:
        return True
    if base.startswith("test.") or base == "test.py":
        return True
    return False


def classify_risk(
    files: Sequence[Any],
    additions: int,
    deletions: int,
    protected_patterns: Sequence[str] = (),
) -> str:
    """SAFE (test/docs/ledger-only) < LOW (pure additions <50) < MEDIUM <
    HIGH (protected paths, big diffs, or no files at all)."""
    paths: List[str] = []
    for f in files or []:
        p = f.get("path") if isinstance(f, dict) else f
        if p:
            paths.append(str(p))
    if not paths:
        return "HIGH"
    if any(_is_protected(p, protected_patterns) for p in paths):
        return "HIGH"
    if all(_is_safe_path(p) for p in paths):
        return "SAFE"
    if deletions == 0 and 0 < additions < 50:
        return "LOW"
    if additions >= 200:
        return "HIGH"
    return "MEDIUM"


def load_protected_patterns(root: Path, cfg: Dict[str, Any]) -> List[str]:
    """Protected-path patterns for the classifier: the repo's
    `.gates/protected-paths.txt` convention plus config overrides."""
    patterns: List[str] = []
    gates_file = root / ".gates" / "protected-paths.txt"
    if gates_file.is_file():
        for line in gates_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                patterns.append(line)
    configured = (cfg.get("fleet") or {}).get("protected_paths") or []
    if isinstance(configured, (list, tuple)):
        patterns.extend(str(p) for p in configured)
    seen: set = set()
    unique: List[str] = []
    for pat in patterns:
        if pat not in seen:
            seen.add(pat)
            unique.append(pat)
    return unique


def checks_green(pr: Dict[str, Any]) -> bool:
    """True when every status-check rollup entry for the head SHA concluded
    successfully. An empty rollup is never green."""
    rollup = pr.get("statusCheckRollup") or []
    if not rollup:
        return False
    head = str(pr.get("headRefOid") or "")
    for item in rollup:
        if not isinstance(item, dict):
            return False
        oid = item.get("oid") or item.get("headSha") or item.get("commit_sha")
        if oid and head and str(oid) != head:
            return False
        status = str(item.get("status") or "").upper()
        conclusion = str(item.get("conclusion") or "").upper()
        state = str(item.get("state") or "").lower()
        if state == "success" or conclusion in ("SUCCESS", "SKIPPED", "NEUTRAL"):
            continue
        if status == "COMPLETED" and not conclusion:
            continue
        return False
    return True


def _gh(root: Path, argv: List[str], timeout: int = 60) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(
            ["gh"] + argv, cwd=str(root), capture_output=True, text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GhError(f"gh {' '.join(argv[:2])} failed: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise GhError(detail[0] if detail else f"exit {proc.returncode}")
    return proc


def _fetch_open_prs(root: Path) -> List[Dict[str, Any]]:
    fields = (
        "number,title,isDraft,headRefOid,mergeable,mergeStateStatus,"
        "additions,deletions,files,statusCheckRollup,url"
    )
    try:
        proc = _gh(
            root,
            ["pr", "list", "--state", "open", "--json", fields, "--limit", "200"],
        )
    except GhError:
        proc = _gh(
            root,
            ["pr", "list", "--state", "open", "--json",
             "number,title,headRefOid,statusCheckRollup", "--limit", "200"],
        )
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise GhError(f"gh pr list returned invalid JSON: {exc}") from exc
    return data if isinstance(data, list) else []


def _repo_slug(root: Path) -> Optional[str]:
    try:
        proc = _gh(root, ["repo", "view", "--json", "nameWithOwner"])
        slug = str(json.loads(proc.stdout).get("nameWithOwner") or "").strip()
    except (GhError, json.JSONDecodeError, AttributeError):
        return None
    return slug or None


def _update_branch(root: Path, slug: str, number: int) -> None:
    _gh(root, ["api", f"repos/{slug}/pulls/{number}/update-branch", "-X", "PUT"])


def _merge_pr(root: Path, number: int) -> None:
    _gh(root, ["pr", "merge", str(number), "--squash"])


def _fetch_pr(root: Path, number: int) -> Dict[str, Any]:
    proc = _gh(
        root,
        ["pr", "view", str(number), "--json",
         "number,isDraft,headRefOid,mergeable,mergeStateStatus,"
         "additions,deletions,files,statusCheckRollup"],
    )
    data = json.loads(proc.stdout)
    return data if isinstance(data, dict) else {}


def _audit(root: Path, actions: List[Dict[str, Any]]) -> None:
    if not actions:
        return
    try:
        audit_dir = root / ".autonomous"
        audit_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with open(audit_dir / "merges.jsonl", "a", encoding="utf-8") as fh:
            for a in actions:
                fh.write(json.dumps({"ts": ts, **a}) + "\n")
    except OSError:
        pass  # the audit log never blocks the lane


def auto_merge(
    root: Path,
    cfg: Dict[str, Any],
    *,
    dry_run: bool = False,
    max_merges: Optional[int] = None,
    wait_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    """Run one merge pass. Returns the auto-merge/1 payload.

    Real runs are gated on `fleet.merge_policy == "safe-auto"`; dry runs
    classify and report without mutating anything.
    """
    fleet_cfg = cfg.get("fleet") or {}
    policy = str(fleet_cfg.get("merge_policy") or "never")
    payload: Dict[str, Any] = {
        "schema": AUTO_MERGE_SCHEMA,
        "policy": policy,
        "dry_run": dry_run,
        "actions": [],
        "merged": [],
        "updated": [],
    }
    if not dry_run and policy != "safe-auto":
        eprint(
            f"[warn] auto-merge: fleet.merge_policy={policy!r}; "
            "refusing to merge (set safe-auto to enable)"
        )
        return payload

    configured = fleet_cfg.get("merge_classes") or list(DEFAULT_MERGE_CLASSES)
    if not isinstance(configured, (list, tuple)):
        configured = list(DEFAULT_MERGE_CLASSES)
    allowed = {str(c).upper() for c in configured} & set(MERGEABLE_CLASSES)
    for c in configured:
        if str(c).upper() not in MERGEABLE_CLASSES:
            eprint(
                f"[warn] auto-merge: merge class {c!r} can never auto-merge; ignored"
            )
    if max_merges is None:
        try:
            max_merges = int(
                fleet_cfg.get("merge_max_per_run") or MERGE_MAX_PER_RUN_DEFAULT
            )
        except (TypeError, ValueError):
            max_merges = MERGE_MAX_PER_RUN_DEFAULT
    if wait_seconds is None:
        try:
            wait_seconds = int(fleet_cfg.get("merge_wait_seconds") or 0)
        except (TypeError, ValueError):
            wait_seconds = 0

    stopped = (root / ".autonomous" / "STOP").is_file()
    protected = load_protected_patterns(root, cfg)
    try:
        prs = _fetch_open_prs(root)
    except GhError as exc:
        payload["actions"] = [
            {"pr": None, "risk": None, "head": None, "action": "skip",
             "reason": f"gh unavailable: {exc}"}
        ]
        return payload

    slug: Optional[str] = None
    budget_used = 0
    for pr in prs:
        number = pr.get("number")
        head = str(pr.get("headRefOid") or "")
        risk = classify_risk(
            pr.get("files") or [],
            int(pr.get("additions") or 0),
            int(pr.get("deletions") or 0),
            protected,
        )
        record: Dict[str, Any] = {
            "pr": number, "risk": risk, "head": head[:9] or None,
            "action": "skip", "reason": "",
        }

        def skip(reason: str) -> None:
            record["reason"] = reason
            payload["actions"].append(record)

        if stopped:
            skip("kill switch: .autonomous/STOP present")
            continue
        if number is None:
            skip("PR without a number")
            continue
        if pr.get("isDraft"):
            skip("draft PR")
            continue
        mergeable = str(pr.get("mergeable") or "")
        if mergeable == "CONFLICTING":
            skip("merge conflict")
            continue
        if mergeable and mergeable != "MERGEABLE":
            skip(f"mergeability {mergeable}")
            continue
        if risk not in allowed:
            skip(f"risk {risk} not in merge classes {sorted(allowed)}")
            continue
        if budget_used >= max_merges:
            skip("merge budget for this pass exhausted")
            continue

        state_status = str(pr.get("mergeStateStatus") or "")
        if state_status == "BEHIND":
            if dry_run:
                record["action"] = "update-branch"
                record["reason"] = "behind base (dry-run: would update branch)"
                payload["actions"].append(record)
                payload["updated"].append(number)
                continue
            if slug is None:
                slug = _repo_slug(root)
            if not slug:
                skip("cannot resolve owner/repo for update-branch")
                continue
            try:
                _update_branch(root, slug, int(number))
            except GhError as exc:
                skip(f"update-branch failed: {exc}")
                continue
            budget_used += 1
            payload["updated"].append(number)
            if wait_seconds and wait_seconds > 0:
                merged_now = _wait_and_merge(
                    root, number, risk, protected, wait_seconds, record
                )
                if merged_now:
                    payload["merged"].append(number)
                payload["actions"].append(record)
                continue
            record["action"] = "update-branch"
            record["reason"] = "behind base; branch updated, merges next pass"
            payload["actions"].append(record)
            continue

        if not checks_green(pr):
            skip(f"checks not green for head {head[:9] or 'unknown'}")
            continue

        if dry_run:
            record["action"] = "merge"
            record["reason"] = f"{risk} PR, checks green for head (dry-run)"
            payload["actions"].append(record)
            continue
        try:
            _merge_pr(root, int(number))
        except GhError as exc:
            skip(f"merge failed: {exc}")
            continue
        budget_used += 1
        record["action"] = "merge"
        record["reason"] = f"{risk} PR, checks green for head"
        payload["actions"].append(record)
        payload["merged"].append(number)

    payload["actions"].sort(key=lambda a: (a["pr"] is None, a["pr"] or 0))
    _audit(root, payload["actions"])
    return payload


def _wait_and_merge(
    root: Path,
    number: Any,
    risk: str,
    protected: List[str],
    wait_seconds: int,
    record: Dict[str, Any],
) -> bool:
    """Opt-in polling after an update-branch: merge once the new head is
    green, or give up at the deadline (a later pass retries)."""
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        time.sleep(20)
        try:
            fresh = _fetch_pr(root, int(number))
        except GhError:
            continue
        fresh_risk = classify_risk(
            fresh.get("files") or [],
            int(fresh.get("additions") or 0),
            int(fresh.get("deletions") or 0),
            protected,
        )
        if fresh_risk != risk:
            record["action"] = "skip"
            record["reason"] = f"risk changed after update ({fresh_risk})"
            return False
        if str(fresh.get("mergeStateStatus") or "") == "BEHIND":
            continue
        if not checks_green(fresh):
            continue
        try:
            _merge_pr(root, int(number))
        except GhError as exc:
            record["action"] = "skip"
            record["reason"] = f"merge failed: {exc}"
            return False
        record["action"] = "merge"
        record["reason"] = f"{risk} PR, green after branch update"
        record["head"] = str(fresh.get("headRefOid") or "")[:9] or None
        return True
    record["action"] = "update-branch"
    record["reason"] = "branch updated; still waiting on checks"
    return False


def append_risk_footer(root: Path, cfg: Dict[str, Any], number: Any, body: str) -> str:
    """Stamp a `Risk: <CLASS>` footer on a PR body (issue #180). Looks the
    diff up via gh; any failure leaves the body unchanged — publish is
    never blocked by the footer."""
    try:
        proc = _gh(
            root,
            ["pr", "view", str(number), "--json", "files,additions,deletions"],
        )
        data = json.loads(proc.stdout)
        risk = classify_risk(
            data.get("files") or [],
            int(data.get("additions") or 0),
            int(data.get("deletions") or 0),
            load_protected_patterns(root, cfg),
        )
        return body.rstrip("\n") + f"\n\nRisk: {risk}\n"
    except Exception:
        return body


def wake_merge_pass(root: Path, cfg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The wake-time merge pass: run the lane, return its payload only when
    it merged or updated something. Never raises — a lane failure must not
    block a wake."""
    try:
        lane = auto_merge(root, cfg)
    except Exception:
        return None
    if lane.get("merged") or lane.get("updated"):
        return lane
    return None


def cmd_auto_merge(args: argparse.Namespace) -> int:
    """CLI wrapper for `fleet.py auto-merge`."""
    root = main_repo_root()
    cfg = load_config(root, args.config)
    payload = auto_merge(
        root,
        cfg,
        dry_run=bool(getattr(args, "dry_run", False)),
        max_merges=getattr(args, "max_merges", None),
        wait_seconds=getattr(args, "wait_seconds", None),
    )
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2))
    else:
        for a in payload["actions"]:
            print(
                f"PR #{a['pr']} risk={a['risk']} action={a['action']}: {a['reason']}"
            )
        print(
            f"[*] auto-merge: policy={payload['policy']} "
            f"merged={payload['merged']} updated={payload['updated']}"
        )
    return EXIT_OK
