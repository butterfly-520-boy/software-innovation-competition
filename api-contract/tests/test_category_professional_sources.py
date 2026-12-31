"""Category-level source assumptions and negative controls. Bodies are authored fixtures."""
import hashlib
from copy import deepcopy
import pytest
from dynamic_backend.category_specs import FIELDS,official_metrics
from dynamic_backend.discovery import OfficialDiscovery
from dynamic_backend.identification import identify,listing_identity,match_identity
from dynamic_backend.product_html import parse_html
from dynamic_backend.source_types import ParsedSource

def page(head,*lines):
    return ("<html><title>"+head+"</title><h1>"+head+"</h1>"+"".join("<p>"+x+"</p>" for x in lines)+"</html>").encode()

@pytest.mark.parametrize(("query","modelkey"),[
    ("13 英寸 iPad Pro (M4) - 技术规格","apple:ipadpro13m4"),
    ("11 英寸 iPad Pro (M4)","apple:ipadpro11m4"),("iPad Pro 11 英寸 M4","apple:ipadpro11m4"),
    ("MacBook Air（13 英寸，M4，2025 年） - 技术规格","apple:macbookair13m4"),
    ("MacBook Air（15 英寸，M4，2025 年）","apple:macbookair15m4"),
    ("Apple Watch Series 10","apple:applewatchseries10"),("Apple Watch Series 9","apple:applewatchseries9"),
    ("Sony α6700","sony:ilce6700"),("Sony Alpha 6400","sony:ilce6400")])
def test_model_identity(query,modelkey):
    assert identify(query).model_key==modelkey

@pytest.mark.parametrize("query",["iPad Pro 11/13 英寸 M4","Apple Watch Series 10 42/46mm",
    "Apple Watch Series 10 替换表带","Apple Watch Series 10 专用充电底座",
    "Apple Watch Series 10 插画保护膜","Sony A6700 Pro"])
def test_mixed_size_accessory_and_suffix_not_single_base(query):
    assert identify(query).model_key is None

@pytest.mark.parametrize("target,reference",[
    ("Apple Watch Series 10 42mm GPS","Apple Watch Series 10 46mm GPS"),
    ("Apple Watch Series 10 42mm 蜂窝版","Apple Watch Series 10 42mm GPS"),
    ("Apple Watch Series 10 国行","Apple Watch Series 9 国行"),
    ("iPad Pro 13 英寸 M4","iPad Pro 11 英寸 M4")])
def test_conflicting_tests_cannot_be_bound(target,reference):
    assert match_identity(identify(target),identify(reference))[0]=="rejected"

def spec(url,title,*lines):
    return parse_html(url,page(title,*lines))

def fields(s):return {f.key:f for f in s.facts if f.key in FIELDS}

def test_refresh_rate_is_not_touch_sampling_and_typical_is_not_rated():
    s=spec("https://www.oppo.com/cn/smartphones/series-find-x/find-x9/specs/",
           "OPPO Find X9 产品参数 | OPPO 官方网站","AMOLED 柔性屏","最高支持 120Hz 刷新率","最高支持 240Hz 触控采样率",
           "电池容量3","7025 mAh/26.35 Wh（典型值）","6840 mAh/25.65 Wh（额定值）")
    rows=fields(s); assert {k:v.value["value"] for k,v in rows.items()}==dict(display_refresh_ceiling=120,
        phone_touch_sample_ceiling=240,phone_typical_capacity=7025,phone_typical_energy=26.35,phone_rated_capacity=6840,phone_rated_energy=25.65)
    assert all(r.excerpt and r.conditions for r in rows.values())

def test_vivo_rejects_voltage_and_wrong_dimensional_unit():
    s=spec("https://www.vivo.com.cn/vivo/param/x300","vivo X300 - vivo官方网站","电池容量","典型容量：6040mAh（3.77V）。",
           "额定容量：5925Wh","典型能量：22.78Wh","刷新率","1-120Hz")
    assert fields(s)["phone_typical_capacity"].value["value"]==6040
    assert fields(s)["phone_typical_energy"].value["unit"]=="Wh"
    assert "phone_rated_capacity" not in fields(s)
    assert fields(s)["display_refresh_ceiling"].value["value"]==120

@pytest.mark.parametrize("url",["https://www.oppo.com/cn/smartphones/series-find-x/find-x9-pro/specs/",
                                "https://www.oppo.com/cn/smartphones/series-find-x/find-x9/"])
def test_domestic_phone_requires_same_model_spec_path(url):
    s=spec(url,"OPPO Find X9 产品参数","电池容量","7025 mAh/26.35 Wh（典型值）")
    assert not fields(s)

def test_official_laptop_capacity_is_not_battery_life():
    s=spec("https://support.apple.com/zh-cn/100000","MacBook Air（13 英寸，M4，2025 年） - 技术规格",
        "120GB/s 内存带宽","内置 53.8 瓦时锂聚合物电池","最长可达 18 小时的流媒体视频播放",
        "最长可达 15 小时的无线上网","宣传文案：更多机型可长达 30 小时","Apple Footer","最长可达 99 小时的无线上网")
    rows=fields(s);assert {k:v.value["value"] for k,v in rows.items()}==dict(unified_memory_bandwidth=120,
        battery_design_energy=53.8,notebook_stream_runtime_max=18,notebook_wifi_runtime_max=15)
    assert all("不是" in f.conditions[-1]["value"]["value"] for f in rows.values())

def test_two_different_spec_values_never_collapsed_to_one():
    s=spec("https://support.apple.com/zh-cn/100001","13 英寸 iPad Pro (M4) - 技术规格","120GB/s 内存带宽",
        "128GB/s 内存带宽","使用无线局域网浏览网页或观看视频，最长可达 10 小时","SDR 亮度：最大 1000 尼特")
    assert "unified_memory_bandwidth" not in fields(s)
    assert fields(s)["tablet_wifi_web_video_max"].value["value"]==10

def test_watch_official_scenarios_and_related_items_excluded():
    s=spec("https://support.apple.com/zh-cn/100002","Apple Watch Series 10 - 技术规格",
        "低电量模式下最长可达 36 小时5","从早用到晚的电池续航，正常使用下最长可达 18 小时5",
        "相关产品","亮度最高达 9999 尼特")
    rows=fields(s);assert rows["watch_normal_runtime"].value["value"]==18
    assert rows["watch_low_power_runtime"].value["value"]==36
    assert "watch_display_max" not in rows

def test_watch_option_labels_separate_case_and_radio():
    from dynamic_backend.identification import display_label
    probes=["Apple Watch Series 10 42mm GPS 国行","Apple Watch Series 10 46mm GPS 国行",
            "Apple Watch Series 10 42mm GPS + 蜂窝网络 国行"]
    labels=[display_label(identify(q),q) for q in probes]
    assert len(set(labels))==3 and all("国行" in l for l in labels)
    assert "42mm" in labels[0] and "46mm" in labels[1] and "蜂窝" in labels[2]

def test_camera_movie_still_evflcd_not_merged():
    s=spec("https://www.sony.com/electronics/support/e-mount-body/ilce-6700/specifications","ILCE-6700 Specifications | Sony USA",
        "Specifications","NUMBER OF PIXELS (EFFECTIVE)","Still images: Approx. 26 megapixels max. 1, Movies: Approx. 19.9 megapixels max. 1",
        "Battery Life (Still Images)","Approx. 550 shots (Viewfinder)/Approx. 570 shots (LCD monitor) (CIPA standard) 10",
        "Continuous Drive Speed (approx. max.)","Hi+: 11 fps 5")
    assert {k:v.value["value"] for k,v in fields(s).items()}==dict(camera_still_effective_pixels=26,
        camera_movie_effective_pixels=19.9,camera_cipa_evf_shots=550,camera_cipa_lcd_shots=570,camera_drive_hi_plus_max=11)

def test_earphone_playback_does_not_use_phone_call_hours_or_reviews():
    s=spec("https://www.sony.co.in/electronics/headband-headphones/wh-1000xm5/specifications","WH-1000XM5 Specifications | Sony",
           "Specifications","Battery Life (Continuous Music Playback Time)","Max. 30 hrs (NC ON), Max. 40 hrs (NC OFF)",
           "BATTERY LIFE(CONTINUOUS COMMUNICATION TIME)","Max. 24 hrs (NC ON), Max. 32 hrs (NC OFF)")
    assert {k:v.value["value"] for k,v in fields(s).items()}==dict(headphone_nc_on_playback=30,headphone_nc_off_playback=40)

def test_wrong_heading_cannot_make_recommended_sony_model_a_measurement():
    s=spec("https://www.sony.com/electronics/support/e-mount-body/ilce-6700/specifications","ILCE-6400 Specifications | Sony",
        "Specifications","Related products","ILCE-6700","Continuous Drive Speed (approx. max.)","Hi+: 99 fps")
    assert "camera_drive_hi_plus_max" not in fields(s)

@pytest.mark.parametrize("url",["https://support.apple.com.evil.invalid/zh-cn/12345","https://shop.apple.com/zh-cn/12345",
    "https://support.apple.com/zh-cn/news/12345","https://www.oppo.com.fake.invalid/cn/smartphones/series-find-x/find-x9/specs/"])
def test_third_party_and_editorial_fields_not_relabelled(url):
    item=ParsedSource(url,"apple","manufacturer","parsed","",title="Apple Watch Series 10")
    assert not official_metrics(item,identify(item.title),item.title+" - 技术规格\n亮度最高达 2000 尼特")

def test_directory_exact_size_only_and_no_creds_or_misleading_link():
    doc=b"""<a href="/119893">13 inch iPad Pro M4</a>"""+(
        '<a href="/zh-cn/111111">11 英寸 iPad Pro (M4) 的技术规格</a>'
        '<a href="/222222">13 英寸 iPad Pro (M4) 的技术规格</a>'
        '<a href="https://user@support.apple.com/33333">13 英寸 iPad Pro (M4) 的技术规格</a>'
        '<a href="https://support.apple.com/44444?other=1">13 英寸 iPad Pro (M4) 的技术规格</a>').encode()
    provider=OfficialDiscovery(lambda url,**kw:(doc,hashlib.sha256(doc).hexdigest(),"index"))
    actual=provider.discover(identify("iPad Pro 13 英寸 M4"))
    assert actual.candidates==["https://support.apple.com/zh-cn/222222"]

def test_ambiguous_apple_directory_not_arbitrarily_selected():
    page=('<a href="/101">MacBook Air（13 英寸，M4，2025 年）的技术规格</a>'
          '<a href="/102">MacBook Air（13 英寸，M4，2025 年）的技术规格</a>').encode()
    provider=OfficialDiscovery(lambda url,**kw:(page,"digest","snapshot"))
    result=provider.discover(identify("MacBook Air 13 M4"))
    assert result.status=="ambiguous" and not result.candidates

@pytest.mark.parametrize("query,category,product,path",[
    ("Sony a6600","gwx-aps-c-e-mount-mirrorless","ilce-6600","interchangeable-lens-cameras"),
    ("Sony WH-1000XM4","gwx-headband","wh-1000xm4","headband-headphones")])
def test_sony_gallery_requires_the_official_category_and_exact_ordered_product(query,category,product,path):
    from html import escape
    import json
    def page(code, products):
        data=escape(json.dumps(dict(category3=code,galleryOrderedProducts=products)),quote=True)
        return ("<ec-product-gallery category='"+code+"' aem-labels='"+data+"'></ec-product-gallery>").encode()
    def resolve(doc):
        return OfficialDiscovery(lambda root:(doc,"hash","file")).discover(identify(query))
    assert resolve(page(category,[product,product+"c"])).candidates==[
        "https://www.sony.co.in/electronics/"+path+"/"+product+"/specifications"]
    assert resolve(page(category,[product+"c","../"+product,"https://example.org/"+product])).candidates==[]
    assert resolve(page("gwx-imaginary",[product])).candidates==[]
    assert resolve(("<script>var galleryOrderedProducts=['"+product+"']</script>").encode()).candidates==[]

def test_modern_sony_table_selects_exact_body_column_and_rejects_duplicates():
    base="https://www.sony.co.in/interchangeable-lens-cameras/products/ilce-6700/spec"
    heading="ILCE-6700/ILCE-6700K Specifications| Interchangeable-lens Cameras | Sony India"
    def cell(model,count):
        return '<td class="SpecificationsTable__TableValue" data-product-id="'+model+'"><div>Approx. '+str(count)+' shots (Viewfinder)/Approx. 570 shots (LCD monitor) (CIPA standard)</div></td>'
    prefix='<html><title>'+heading+'</title><table><tr class="SpecificationsTable__TableRow"><th scope="row" class="SpecificationsTable__TableSubhead"><div>Battery Life (Still Images)::aAlphaPowerBattLifeCsi</div></th>'
    def doc(cells):return (prefix+cells+"</tr></table></html>").encode()
    body=cell("ILCE-6700",550);kit=cell("ILCE-6700K",13)
    assert fields(parse_html(base,doc(kit+body)))["camera_cipa_evf_shots"].value["value"]==550
    assert not fields(parse_html(base,doc(kit)))
    assert not fields(parse_html(base,doc(body+body+kit)))
    assert not fields(parse_html(base.replace("ilce-6700/","ilce-6400/"),doc(body+kit)))

def test_modern_sony_navigation_rejects_another_model_full_specification_link():
    import json
    gallery=('<ec-product-gallery category="gwx-aps-c-e-mount-mirrorless" aem-labels=\''+
       json.dumps(dict(category3="gwx-aps-c-e-mount-mirrorless",galleryOrderedProducts=["ilce-6700"]))+
       "'></ec-product-gallery>").encode()
    old="https://www.sony.co.in/electronics/interchangeable-lens-cameras/ilce-6700/specifications"
    official="https://www.sony.co.in/interchangeable-lens-cameras/products/ilce-6700/spec"
    for link,answer in [(official,official),(official.replace("6700","6700k"),old),("https://www.sony.co.in.evil.invalid/x",old)]:
        def fetch(url,**kw):
            return ((('<a href="'+link+'">Full specifications</a>').encode() if url==old else gallery),"digest","file")
        result=OfficialDiscovery(fetch).discover(identify("Sony A6700"))
        assert result.candidates==[answer]
        assert bool(result.steps) is (answer==official)

def test_actual_sony_layout_can_have_jsonld_product_and_visible_technical_fields():
    import json
    url="https://www.sony.co.in/electronics/headband-headphones/wh-1000xm4/specifications"
    doc=page("WH-1000XM4 Specifications | Headband | Sony India","Full Specifications and Features",
        "DRIVER UNIT","40 mm, dome type (CCAW Voice coil)",
        "BATTERY LIFE (WAITING TIME)","Max. 30 hours (NC ON), Max. 200 hours (NC OFF)")
    node=json.dumps({"@type":"Product","name":"Sony WH-1000XM4 Wireless Noise Cancelling Headphones","brand":"Sony"})
    parsed=parse_html(url,doc.replace(b"</html>",('<script type="application/ld+json">'+node+'</script></html>').encode()))
    assert {k:v.value["value"] for k,v in fields(parsed).items()}=={"headphone_driver_diameter":40}

def test_body_only_values_cannot_be_borrowed_from_sony_lens_kit():
    s=spec("https://www.sony.co.in/electronics/interchangeable-lens-cameras/ilce-6600/specifications",
       "ILCE-6600 / ILCE-6600M Specifications | Cameras | Sony India",
       "ILCE-6600","Body Only","ILCE-6600","Battery Life (Still Images)",
       "Approx. 720 shots (Viewfinder)/Approx. 810 shots (LCD monitor) (CIPA standard)",
       "Continuous Drive Speed (approx. max.)","Continuous shooting: Hi+: 11fps, Hi: 8fps, Mid: 6fps, Lo: 3fps",
       "ILCE-6600M","Body + 18–135 mm Zoom Lens","ILCE-6600M","Battery Life (Still Images)",
       "Approx. 8 shots (Viewfinder)/Approx. 9 shots (LCD monitor) (CIPA standard)")
    assert {k:v.value["value"] for k,v in fields(s).items()}==dict(camera_cipa_evf_shots=720,camera_cipa_lcd_shots=810,camera_drive_hi_plus_max=11)


@pytest.mark.parametrize("other,expected",[
    ("WH-1000XM4 Wireless Noise Cancelling Headphones | Blue",True),
    ("WH-1000XM5 Wireless Noise Cancelling Headphones | Blue",False)])
def test_sony_multiple_colours_only_use_verified_model_reference_not_any_offer(other,expected):
    import json
    url="https://www.sony.co.in/electronics/headband-headphones/wh-1000xm4/specifications"
    doc=page("WH-1000XM4 Specifications | Headband | Sony India","Full Specifications and Features",
             "DRIVER UNIT","40 mm, dome type (CCAW Voice coil)")
    nodes=[{"@type":"Product","name":n,"sku":str(i),"offers":{"@type":"Offer","price":"999","priceCurrency":"INR"}}
           for i,n in enumerate(["WH-1000XM4 Wireless Noise Cancelling Headphones | Black",other])]
    scripts="".join('<script type="application/ld+json">'+json.dumps(n)+'</script>' for n in nodes)
    for where in ("<html>","</html>"):
        # Existing metadata may identify the model, never an individual colour SKU.
        candidate=doc.replace(where.encode(),(where+scripts).encode())
        if where=="<html>":
            candidate=candidate.replace(b"<h1>",b'<meta property="og:title" content="Sony WH-1000XM4 Wireless Noise Cancelling Headphones"><h1>')
        result=parse_html(url,candidate)
        assert bool(fields(result)) is expected and not result.price_quotes

@pytest.mark.parametrize("url",["http://support.apple.com/zh-cn/12345","https://user@support.apple.com/zh-cn/12345",
    "https://support.apple.com:8000/zh-cn/12345","https://support.apple.com/zh-cn/12345?choice=other"])
def test_unverified_source_url_form_does_not_produce_official_fields(url):
    item=ParsedSource(url,"apple","manufacturer","parsed","",title="Apple Watch Series 10")
    assert not official_metrics(item,identify(item.title),item.title+" - 技术规格\n亮度最高达 2000 尼特")
