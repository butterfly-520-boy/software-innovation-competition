"""Official device directory adapters: controlled HTML, dynamic model slugs."""
import gzip

import pytest

from dynamic_backend.discovery import OfficialDiscovery, PHONE_INDEXES, phone_spec_url
from dynamic_backend.identification import identify, listing_identity
from dynamic_backend.product_html import parse_html


@pytest.mark.parametrize("brand,target,href,expected", [
    ("OPPO", "OPPO Find X90", "/cn/smartphones/series-find-x/find-x90/",
     "https://www.oppo.com/cn/smartphones/series-find-x/find-x90/specs/"),
    ("Honor", "荣耀Magic90", "/cn/phones/honor-magic90/",
     "https://www.honor.com/cn/phones/honor-magic90/spec/"),
    ("vivo", "vivo X390", "/vivo/x390/", "https://www.vivo.com.cn/vivo/param/x390"),
])
def test_index_uses_exact_observed_slug_even_when_gzipped(brand,target,href,expected):
    fake = f'<a href="{href}">更多</a><a href="{href.rstrip("/")}-pro/">Pro</a>'
    folder = OfficialDiscovery(lambda url,**kwargs: (gzip.compress(fake.encode()),"hash","file"))
    identity = identify(target)
    result = folder.discover(identity)
    assert result.status == "found" and result.candidates == [expected]
    assert not phone_spec_url(brand, "https://not-official.example" + href, identity)
    assert not phone_spec_url(brand, PHONE_INDEXES[brand][0].split("/",3)[0]+"//" +
                              PHONE_INDEXES[brand][0].split("/")[2] + href.rstrip("/") + "-pro/", identity)


@pytest.mark.parametrize("url,title,html,chip", [
    ("https://www.oppo.com/cn/smartphones/series-find-x/find-x90/specs/","OPPO Find X90",
     "<h2>芯片</h2><h3>移动平台</h3><p>MediaTek 天玑9900，8 核心</p>", "MediaTek 天玑9900"),
    ("https://www.vivo.com.cn/vivo/param/x390","vivo X390",
     "<h2>处理器</h2><p>CPU型号</p><p>天玑 9900</p>", "天玑 9900"),
    ("https://www.honor.com/cn/phones/honor-magic90/spec/","荣耀Magic90",
     "<h2>处理器</h2><p>CPU型号</p><p>天玑9900</p>", "天玑9900"),
])
def test_only_explicit_labeled_fields_become_official_facts(url,title,html,chip):
    def parse(payload,heading=title):
        return parse_html(url,f"<title>{heading}</title>{payload}".encode())
    result = parse(html + "<h3>重量</h3><p>约 195 克</p>")
    assert result.status == "parsed" and listing_identity(result).status == "identified"
    assert {f.key: f.value['value'] for f in result.facts} == {"chipset_name": chip, "carry_weight":195.0}
    assert not parse(html,title+" Pro").facts
    assert not parse("<div>推荐其他商品，天玑9900</div>").facts
    assert not parse(html+html.replace("9900","9901")).facts
    assert not parse(html.replace("9900","9900/9901")).facts


def test_blocked_or_invalid_catalogue_stays_unavailable():
    model = identify("OPPO Find X90")
    d=OfficialDiscovery(lambda *_: (b'\x1f\x8bgarbage',"hash","file"))
    assert d.discover(model).status == "unavailable"