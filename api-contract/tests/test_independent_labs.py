"""Structural fixtures only. Live source snapshots are replayed separately via the experiment."""
import pytest

from dynamic_backend.identification import listing_identity
from dynamic_backend.sources import SourceCollector
from dynamic_backend.independent_labs import LAB_FIELDS

NBC="https://www.notebookcheck.net/Subject-review.1234.0.html"
CINE="https://www.cined.com/camera-lab-test-readout/"
WATCH="https://www.chargerlab.com/charging-review-of-watch/"

def parse(url, html):
    raw=html.encode("utf-8")
    return SourceCollector(lambda _: (raw,url)).collect(url)

def conditions(fact):
    return {c["key"]:c["value"]["value"] for c in fact.conditions}

def xrow(label,value):
    return f'<tr><td class="caption">{label}</td><td class="runtime"><span>{value}</span></td></tr>'

def nbc(title="Apple MacBook Air 13 M4 review", header="Apple MacBook Air 13 M4", cpu="Apple M4 10-Core",
        memory="16 GB", disk="SSD, 256 GB", rows=None, anchor="Battery Runtime", illumination="In our WLAN test at 150 cd/m²."):
    items={"Processor":cpu, "Memory":memory, "Storage":disk,"Operating System":"Test OS","Graphics adapter":"Test GPU"}
    specs="".join(f'<div class="specs_element"><div class="specs">{k}</div><div class="specs_details">{v}</div></div>' for k,v in items.items())
    return (f'<h1>{title}</h1><div class="specs_whole"><div class="specs_header">{header}</div>{specs}</div>'
            f'<p class="bodytext">{illumination}</p><div class="tx-nbc2fe-pi1"><div><b>{anchor}</b><br>'
            f'<table class="barcharts">{rows if rows is not None else xrow("WiFi Websurfing","10h 03min")+xrow("WiFi Websurfing max. Brightness","7h 02min")}</table></div></div>')

@pytest.mark.parametrize("url", [NBC,CINE,WATCH])
def test_unrelated_schema_does_not_publish_measurements(url):
    html='<h1>Other</h1><script type="application/ld+json">{"@type":"Product","name":"sample","weight":{"value":123,"unitText":"g"}}</script>'
    assert not parse(url,html).facts

def test_runtime_anchor_local_row_and_brightness():
    p=parse(NBC,nbc());facts={f.key:f for f in p.facts}
    assert [f.value["value"] for f in p.facts]==[603,422]
    assert conditions(facts["notebookcheck_wifi_runtime"])["screen_brightness"]=="150 cd/m²"
    assert all(conditions(f)["tested_model_key"]==listing_identity(p).model_key and f.key in LAB_FIELDS for f in p.facts)
    assert conditions(p.facts[0])["tested_ram_gb"]=="16"
    assert conditions(p.facts[0])["tested_storage_gb"]=="256"

def test_brightness_not_guessed_from_idle_test():
    f=parse(NBC,nbc(illumination="The idle power test used 150 cd/m².")).facts[0]
    assert f.key=="notebookcheck_wifi_runtime_unstated"
    assert conditions(f)["screen_brightness"]=="未披露"

@pytest.mark.parametrize("change",[
    {"title":"Apple MacBook Air 15 M4 review"},
    {"title":"Apple MacBook Air 13 M4 review vs other laptop"},
    {"header":"Unrelated laptop"},{"memory":"not reported"},{"disk":"not reported"},{"anchor":"Relative comparison"},
    {"rows":xrow("WiFi Websurfing","14h 80min")},
    {"rows":xrow("WiFi Websurfing","11h 01min")+xrow("WiFi Websurfing","10h 02min")},
    {"rows":'<tr><td class="caption">WiFi Websurfing</td></tr><tr><td class="runtime">12h 05min</td></tr>'},
])
def test_reject_wrong_target_or_broken_measurement(change):
    assert not parse(NBC,nbc(**change)).facts

def test_different_table_or_comments_not_article_measurements():
    assert not parse(NBC,nbc().replace('<br><table','</div><div><table')).facts
    assert not parse(NBC,'<aside>'+nbc()+'</aside>').facts

def test_tablet_chip_is_from_same_specimen_not_title_year():
    args=dict(title="Apple iPad Pro 13 (2024) review",header="iPad Pro 13 (2024)")
    p=parse(NBC,nbc(**args));assert listing_identity(p).model_key=="apple:ipadpro13m4"
    assert conditions(p.facts[0])["tested_model_key"]=="apple:ipadpro13m4"
    assert not parse(NBC,nbc(**args,cpu="not specified")).facts
    assert not parse(NBC,nbc(**{**args,"header":"iPad Pro 11 (2024)"})).facts

def cine(caption="Rolling shutter of the Sony a6700 for 4K 25p: 15.9ms", sample="Sony a6700", body=None):
    return (f'<h1 class="content-title">{sample} Lab Test – Rolling Shutter, Dynamic Range and Latitude</h1>'
            f'<div class="post-single-contents"><h2>Rolling shutter of the {sample}</h2>'
            f'<p>In this test we use our strobe light.</p>'
            f'{body if body is not None else "<figure><figcaption class=wp-element-caption>"+caption+"</figcaption></figure>"}</div>')

def test_camera_mode_and_condition_boundaries():
    p=parse(CINE,cine());f,=p.facts
    assert listing_identity(p).model_key=="sony:ilce6700"
    assert (f.key,f.value["value"])==("cined_rolling_shutter_4k25",15.9)
    assert parse(CINE,cine(caption="Rolling shutter of the Sony a6700 for 4K 120p: 8.1ms")).facts[0].key.endswith("4k120")

@pytest.mark.parametrize("html",[
    cine(caption="Rolling shutter of the Sony a6600 for 4K 25p: 12ms"),
    cine(caption="Rolling shutter of the Sony a6700 for 4K 60p: 12ms"),
    cine().replace("we use our strobe light","a commenter used another method"),
    cine().replace('<figure>','<h2>Readers</h2><figure>'),
    cine().replace('post-single-contents','comments'),
    cine(sample="Sony a6700 / a6600"),
])
def test_no_competitor_comment_or_unsupported_camera_mode(html):
    assert not parse(CINE,html).facts

def test_full_frame_with_undisclosed_frame_rate_is_a_separate_metric():
    body='<p>Using our standard strobe light reveals a rolling shutter value of 26.8ms running the Sony a7 IV in 4K full-frame mode:</p>'
    f,=parse(CINE,cine(sample="Sony a7 IV",body=body)).facts
    assert f.key=="cined_rolling_shutter_full_frame" and conditions(f)["tested_model_key"]=="sony:ilce7m4"

def watch():
    return ('<h1 class="post-title">Charging Review of Apple Watch Series 10 (Chinese Version)</h1><div class="post-content">'
            '<h1>Product Appearance</h1><p>There is specs info printed on the bottom. Apple Watch Series 10 42mm. Model: A2998.</p>'
            '<h1>Full Charging Test</h1><p>We use the Apple 20W charger and the original cable to fully charge the Apple Watch Series 10. '
            'And put them into a 25°C (77℉) thermotank throughout the test.</p>'
            '<p>It takes 25 minutes to charge to 50%, 48 minutes to charge to 80%, and 1 hour and 20 minutes to charge to 100%.</p></div>')

def test_watch_config_and_target_not_independent_of_market():
    p=parse(WATCH,watch());assert [f.value["value"] for f in p.facts]==[25,48,80]
    assert listing_identity(p).attributes["sales_region"]=="china"
    assert conditions(p.facts[0])["tested_case_mm"]=="42"
    assert conditions(p.facts[-1])["charger_power_w"]=="20"
    assert conditions(p.facts[-1])["ambient_temperature"]=="25 °C"

@pytest.mark.parametrize("old,new",[
    ("Chinese Version","US Version"),("42mm. Model: A2998","42mm or 46mm"),("We use the Apple 20W","Apple says the 20W"),
    ("Full Charging Test</h1>","Recommendations</h1>"),("1 hour and 20 minutes","30 minutes"),
    ("fully charge the Apple Watch Series 10","fully charge the Apple Watch Series 9"),
])
def test_no_watch_cross_sample_or_spec_substitution(old,new):
    assert not parse(WATCH,watch().replace(old,new)).facts

@pytest.mark.parametrize("url",["https://www.cined.com/buy/","https://ads.www.cined.com/camera-lab-test/"])
def test_review_adapters_do_not_run_on_arbitrary_subdomains_or_paths(url):
    assert not parse(url,cine()).facts


@pytest.mark.parametrize("change", [
    {"cpu":"Apple M3 8-Core"}, {"memory":"16 GB / 24 GB"},
    {"disk":"256 GB or 512 GB"}, {"cpu":"Apple M4 Pro 12-Core"},
])
def test_notebook_specimen_processor_and_unambiguous_installed_capacity(change):
    assert not parse(NBC, nbc(**change)).facts
