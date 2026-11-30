from dynamic_backend.comparison import chipset_curves
from dynamic_backend.socpk_efficiency import chart_variants, chip_key
from dynamic_backend.sources import parse_html


def test_apple_specs_extract_only_the_main_chip():
    raw = "<title>iPhone 17 Pro - 技术规格</title><h3>A19 Pro 芯片</h3><p>Apple N1 无线网络芯片</p>".encode()
    model = parse_html("https://support.apple.com/zh-cn/125090", raw)
    assert [f.value["value"] for f in model.facts if f.key == "chipset_name"] == ["A19 Pro"]
    assert chip_key("Apple A19 Pro") == chip_key("A19 Pro")
    assert chip_key("A19 Pro") != chip_key("A19")


def test_versions_and_subtests_cannot_be_joined_on_shared_axes():
    def rec(version, evidence_id):
        return {
            "evidence_id": evidence_id, "version": 1,
            "value": {"x_unit": "W", "y_unit": "分", "points": [{"x": 1, "y": 100}, {"x": 2, "y": 180}]},
            "conditions": [{"key": k, "value": {"value": v}} for k, v in [
                ("publisher", "极客湾 SOCPK"), ("test_protocol", "Geekbench 6 · 多核"), ("dataset_version", version),
            ]],
        }

    metric = "soc_efficiency_gb6"
    variants = [
        {"alternative_id": f"alternative_{name}", "label": name, "items": [{"product_id": f"product_{name}", "quantity": 1}]}
        for name in ("one", "two")
    ]
    values = {
        ("product_one", metric, "evidence_a"): rec("revision-a", "evidence_a"),
        ("product_two", metric, "evidence_b"): rec("revision-b", "evidence_b"),
    }
    result = chipset_curves(values, variants, {})
    assert len(result) == 2 and all(row["comparability"] == "unknown" for row in result)
    values[("product_two", metric, "evidence_b")] = rec("revision-a", "evidence_b")
    chart, = chipset_curves(values, variants, {})
    assert chart["comparability"] == "comparable" and len(chart["series"]) == 2
    assert chart_variants("mobile-soc-efficiency-gb7", {"suite": "GB6"}) != chart_variants("mobile-soc-efficiency-gb7", {"suite": "GB7"})
