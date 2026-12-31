"""Real project database, Redis, router and worker; retailer content and prices are controlled."""
from datetime import datetime, timezone
import os
from unittest.mock import patch

import pytest

from dynamic_backend.agent_model import AgentModel
from dynamic_backend.agent_worker import run_once
from dynamic_backend.sources import SourceCollector
from test_agent import MODEL, ScriptedModel, latest
from test_dynamic_backend import call, system
from test_price_media import listing
from test_price_media_backend import NoOfficial, run

pytestmark = pytest.mark.skipif(os.getenv("RUN_SERVICE_TESTS") != "1",
                                reason="Requires isolated project MySQL/Redis")


@pytest.mark.parametrize("kind, job_state, verdict, step", [
    ("页面标价", "completed", "recommend", None),
    ("会员价", "needs_input", "insufficient", "ask"),
])
def test_job_scoped_device_price_through_api_and_worker(system, kind, job_state, verdict, step):
    client, backend, _ = system
    reads = []
    def retailer(url):
        reads.append(url)
        return listing({"price": "2399.00", "priceCurrency": "CNY"}, name="小米 17 12GB+256GB",
                       category="phone", sku="100001", brand="小米"), url
    backend.collector = SourceCollector(retailer)
    backend.discovery = NoOfficial()
    task, result = run(client, backend, ["https://item.jd.com/100001.html"])
    alt, = result["alternatives"]
    item, = alt["items"]
    quote = dict(alternative_id=alt["alternative_id"], product_id=item["product_id"],
                 variant_id=item.get("variant_id"), amount="1999.00", kind=kind, storage_gb=256,
                 ram_gb=12, observed_at=datetime.now(timezone.utc).isoformat(), confirmed=True)
    path = f'/tasks/{task["task_id"]}'
    body = dict(mode="purchase", result_id=result["result_id"], goal="预算2000元", jd_quotes=[quote])
    before = call(client, "GET", path + "/prices").json()["data"]
    count = len(reads)
    with patch.object(AgentModel, "status", return_value={**MODEL, "ready": False}):
        response = call(client, "POST", path + "/agents", body, "test-confirmed-price")
        assert response.status_code == 201, response.text
        job = response.json()["data"]
        assert "jd_quotes" not in job and job["state"] == "queued"
        repeat = call(client, "POST", path + "/agents", body, "test-confirmed-price")
        assert repeat.json()["data"]["job_id"] == job["job_id"]
    assert run_once(backend, ScriptedModel([]))
    report = latest(system, task)
    decision = report["shopping"]
    assert report["state"] == job_state and decision["status"] == verdict
    assert report["usage"]["model_calls"] == 0 and len(reads) == count
    row, = decision["rows"]
    assert row["jd_quote"]["amount"] == "1999.00" and row["jd_quote"]["kind"] == kind
    assert row["jd_quote"]["status"] == ("conditional" if step else "usable")
    assert [gap["action"] for gap in decision["gaps"]] == ([step] if step else [])
    after = call(client, "GET", path + "/prices").json()["data"]
    assert [q["amount"] for q in before["quotes"]] == [q["amount"] for q in after["quotes"]]
    assert "1999.00" not in [q["amount"] for q in after["quotes"]]