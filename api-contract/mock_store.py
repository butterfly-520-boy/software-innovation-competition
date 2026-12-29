"""In-memory demonstration sessions, revision history and idempotency. No database access."""
from __future__ import annotations

import hashlib
import json
import threading
import time
from copy import deepcopy
from datetime import datetime, timezone
from typing import Callable
from uuid import uuid4

import fixtures as f
import models as m


class MockError(Exception):
    def __init__(self, status, code, message, **details):
        self.status, self.code, self.message, self.details = status, code, message, details


def token(prefix):
    return f"{prefix}_{uuid4().hex}"


def stamp():
    return datetime.now(timezone.utc).isoformat()


def wrap(data):
    return {"data": data, "meta": {"data_mode": "mock", "request_id": token("request")}}


class MockStore:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.lock = threading.RLock()
        self.sessions = {}

    def session(self, session):
        return self.sessions.setdefault(session, {"tasks": {}, "runs": {}, "results": {}, "assets": {}, "memo": {}})

    @staticmethod
    def revision_token(task):
        return str(task["revision"])

    def task(self, s, task_id):
        if task_id not in s["tasks"]:
            raise MockError(404, "NOT_FOUND", "任务不存在或不属于当前Mock分区。")
        return s["tasks"][task_id]

    def validate_refs(self, s, inputs, alternatives, constraints):
        catalog = f.products()

        def product(pid, variant=None):
            if pid not in catalog:
                raise MockError(404, "PRODUCT_NOT_FOUND", "Mock目录中没有该产品。")
            if variant is not None and variant not in {v["variant_id"] for v in catalog[pid]["variants"]}:
                raise MockError(422, "VARIANT_MISMATCH", "配置不属于指定产品。")

        for obj in inputs:
            p = obj["payload"]
            if obj["kind"] == "product_ref":
                product(p["product_id"], p.get("variant_id"))
            if obj["kind"] == "asset_ref" and p["asset_id"] not in s["assets"]:
                raise MockError(404, "ASSET_NOT_FOUND", "素材不存在或不属于当前Mock分区。")
        ids = [a["alternative_id"] for a in alternatives]
        if len(ids) != len(set(ids)):
            raise MockError(422, "DUPLICATE_ALTERNATIVE", "方案ID不得重复。")
        for item in [i for a in alternatives for i in a["items"]] + constraints.get("owned_items", []):
            product(item["product_id"], item.get("variant_id"))

    def check_match(self, task, match):
        if match is None:
            raise MockError(428, "PRECONDITION_REQUIRED", "请提供当前任务的If-Task-Revision。")
        if match != self.revision_token(task):
            raise MockError(412, "REVISION_CONFLICT", "任务条件已更新，请重新获取任务。", current_revision=task["revision"])

    def write(self, session, key, scope, body, response, action):
        """Atomically check replay before preconditions, then mutate and cache result."""
        with self.lock:
            s = self.session(session)
            fingerprint = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            memo_key = (scope, key)
            memo = s["memo"].get(memo_key)
            if memo and memo["expires"] > self.clock():
                if memo["fingerprint"] != fingerprint:
                    raise MockError(409, "IDEMPOTENCY_CONFLICT", "同一幂等键对应了不同请求。")
                response.headers.update(memo["headers"])
                response.headers["Idempotency-Replayed"] = "true"
                return deepcopy(memo["body"])
            working = deepcopy(s)
            data, headers = action(working)
            payload = wrap(deepcopy(data))
            response.headers.update(headers)
            working["memo"][memo_key] = {"fingerprint": fingerprint, "expires": self.clock() + 86400,
                                   "headers": dict(headers), "body": deepcopy(payload)}
            self.sessions[session] = working
            return payload

    def start_run(self, s, record, reason):
        task = record["task"]
        for run_record in s["runs"].values():
            old = run_record["run"]
            if old["task_id"] == task["task_id"] and old["state"] in ("queued", "running", "needs_confirmation"):
                old["state"] = "superseded"
        rid, result_id = token("run"), token("result")
        scenario = record["scenario"]
        blocked = not task["alternatives"]
        run = {"run_id": rid, "task_id": task["task_id"], "task_revision": task["revision"],
               "state": "queued", "stage": "resolve", "reason": reason, "result_id": None,
               "issues": [], "confirmations": [], "created_at": stamp(), "updated_at": stamp(), "poll_after_ms": 300}
        evidence = {eid: deepcopy(versions[max(versions)]) for eid, versions in record["evidence"].items()}
        result = None if blocked or scenario == "failed_run" else f.make_result(task, rid, result_id, evidence, scenario)
        if result:
            m.Result.model_validate(result)
        duration = 2.0 if scenario == "stale_result" and task["revision"] == 1 else 0.3
        s["runs"][rid] = {"run": run, "start": self.clock(), "duration": duration,
                           "result": result, "scenario": scenario, "blocked": blocked}
        task["active_run"] = run
        task["result_is_current"] = False
        return run

    def refresh_run(self, s, rr):
        run = rr["run"]
        elapsed = self.clock() - rr["start"]
        superseded = run["state"] == "superseded"
        if rr["blocked"]:
            if not superseded:
                run.update(state="needs_confirmation", confirmations=[{
                    "code": "ambiguous_variant", "message": "模拟：请选择明确产品与配置后继续。",
                    "candidate_product_ids": ["phone_a", "phone_b"], "resolve_via": "patch_task"}], poll_after_ms=0)
            return
        if elapsed < rr["duration"]:
            if not superseded:
                run["state"] = "queued" if elapsed < 0.05 else "running"
                run["stage"] = "resolve" if elapsed < 0.05 else "acquire"
            return
        run.update(stage="complete", poll_after_ms=0)
        if rr["scenario"] == "failed_run":
            if not superseded:
                run["state"] = "failed"
                run["issues"] = [{"code": "mock_failure", "message": "模拟执行失败，无分析结果。",
                                  "source_id": "mock_lab", "evidence_refs": [], "retryable": True}]
            return
        result = rr["result"]
        s["results"][result["result_id"]] = deepcopy(result)
        run["result_id"] = result["result_id"]
        if not superseded:
            run["state"] = "succeeded"
        if rr["scenario"] == "partial_source_failure":
            run["issues"] = deepcopy(result["blocks"][-1]["issues"])
        task = s["tasks"][run["task_id"]]["task"]
        if not superseded and task["revision"] == run["task_revision"] and task["active_run"]["run_id"] == run["run_id"]:
            task["latest_result_id"] = result["result_id"]
            task["result_is_current"] = True

    def view_task(self, s, record):
        # Time-based state simulation only; no GET triggers collection or model work.
        tid = record["task"]["task_id"]
        for rr in s["runs"].values():
            if rr["run"]["task_id"] == tid:
                self.refresh_run(s, rr)
        return deepcopy(record["task"])

    def bump(self, s, record, reason):
        task = record["task"]
        task["revision"] += 1
        task["updated_at"] = stamp()
        self.start_run(s, record, reason)
        return self.view_task(s, record)
