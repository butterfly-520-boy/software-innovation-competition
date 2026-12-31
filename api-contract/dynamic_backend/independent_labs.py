"""Source-specific, specimen-bound extractions from public independent review articles.

No product lookup table and no general scraping of quoted figures. Catalogue JSON-LD,
sidebar comparisons, advertisements and user comments are not measurements.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from html.parser import HTMLParser
import json
import re
from urllib.parse import urlsplit

from .identification import identify
from .price_data import condition
from .source_types import Fact, clean

PUBLISHERS = {"notebookcheck": ("www.notebookcheck.net", "Notebookcheck"),
              "cined": ("www.cined.com", "CineD"), "chargerlab": ("www.chargerlab.com", "ChargerLAB")}
LAB_FIELDS = {
    "notebookcheck_wifi_runtime": ("Wi-Fi 浏览续航（150 cd/m²）", "min", frozenset({"laptop", "tablet"}), "该测评样机；屏幕亮度、浏览器和配置须同时核对"),
    "notebookcheck_wifi_runtime_unstated": ("Wi-Fi 浏览续航（亮度未披露）", "min", frozenset({"laptop", "tablet"}), "文章未明确 Wi-Fi 测试亮度；仅供该样机参考"),
    "notebookcheck_wifi_runtime_max": ("Wi-Fi 浏览续航（最高亮度）", "min", frozenset({"laptop", "tablet"}), "各样机最高亮度不同，不能当成相同亮度"),
    "cined_rolling_shutter_4k25": ("4K 25p 传感器滚动读出", "ms", frozenset({"camera"}), "频闪测试；不代表自动对焦或快门延迟"),
    "cined_rolling_shutter_full_frame": ("4K 全画幅读出（帧率未披露）", "ms", frozenset({"camera"}), "仅该受测机身及读出模式；不能与特定帧率或裁切模式同排"),
    "cined_rolling_shutter_4k120": ("4K 120p 传感器滚动读出", "ms", frozenset({"camera"}), "高帧率机内读出、裁切模式不能混比"),
    "chargerlab_charge_50": ("原线充电至 50%（受测样机）", "min", frozenset({"watch"}), "仅对应测试机尺寸、地区、充电器及环境"),
    "chargerlab_charge_80": ("原线充电至 80%（受测样机）", "min", frozenset({"watch"}), "仅对应测试机尺寸、地区、充电器及环境"),
    "chargerlab_charge_full": ("原线充电至 100%（受测样机）", "min", frozenset({"watch"}), "仅对应测试机尺寸、地区、充电器及环境"),
}
UNKNOWN = "未披露"
LABELS = dict(publisher="发布者", test_protocol="测试方法", tested_model="受测机型",
              tested_model_key="受测机型键", test_configuration="受测配置", sample_status="样机范围",
              measurement_scope="测量范围", configuration_scope="适用范围", dataset_version="文章版本",
              test_description="测试条件", system_version="系统版本", firmware_version="固件",
              screen_brightness="显示亮度", workload="测试负载", tested_ram_gb="样机 RAM / GB",
              tested_storage_gb="样机存储 / GB", tested_case_mm="表壳尺寸 / mm", tested_sales_region="销售区域",
              ambient_temperature="环境温度", charger_power_w="充电器额定功率 / W", energy_scope="计量边界")
VOID = set("area base br col embed hr img input link meta param source track wbr".split())


@dataclass
class Node:
    tag: str
    classes: frozenset
    seq: int
    role: str = ""
    text: list = field(default_factory=list)


class ReviewSections(HTMLParser):
    """Only record marked article elements; table cells retain their physical row's identity."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.events = []
        self.seq = 0
        self.last_bold = None
        self.bad = False

    def handle_starttag(self, tag, attrs):
        if self.bad or tag in VOID:
            return
        if len(self.stack) > 128:
            self.bad = True
            return
        self.seq += 1
        cls = frozenset((dict(attrs).get("class") or "").split())
        node = Node(tag, cls, self.seq)
        self.stack.append(node)
        if any(x.tag in ("script", "style", "noscript", "template", "aside", "nav", "footer") or
               x.classes & {"comments", "comment-list", "related-posts"} for x in self.stack):
            return
        def has(token):
            return any(token in x.classes for x in self.stack)
        if tag == "h1":
            node.role = "mainheading" if cls & {"post-title", "content-title"} else "heading"
        elif has("specs_whole") and cls & {"specs_header", "specs", "specs_details"}:
            node.role = next(x for x in ("specs_header", "specs", "specs_details") if x in cls)
        elif tag == "b" and has("tx-nbc2fe-pi1"):
            node.role = "bold"
        elif tag == "table" and "barcharts" in cls and len(self.stack) > 1 and self.last_bold == ("Battery Runtime", self.stack[-2].seq):
            node.role = "runtime_table"
            self.last_bold = None
        elif tag == "td" and cls & {"caption", "runtime"} and any(x.role == "runtime_table" for x in self.stack):
            node.role = "runtime" if "runtime" in cls else "caption"
        elif tag == "p" and ("bodytext" in cls or has("post-single-contents") or has("post-content")):
            node.role = "paragraph"
        elif tag == "figcaption" and has("post-single-contents") and "wp-element-caption" in cls:
            node.role = "figcaption"
        elif tag in ("h2", "h3") and (has("post-single-contents") or has("post-content")):
            node.role = "section"
        if tag == "h1" and has("post-content"):
            node.role = "section"
        if tag == "div" and "text-xs" in cls and "text-muted" in cls and has("post-meta"):
            node.role = "byline_date"

    def handle_startendtag(self, tag, attrs):
        if tag not in VOID:
            self.handle_starttag(tag, attrs)
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.bad or tag in VOID:
            return
        index = next((i for i in range(len(self.stack)-1, -1, -1) if self.stack[i].tag == tag), None)
        if index is None:
            return
        while len(self.stack) > index:
            node = self.stack.pop()
            if node.role in ("", "runtime_table"):
                continue
            value = " ".join("".join(node.text).split())
            if node.role == "bold":
                self.last_bold = (value, self.stack[-1].seq) if self.stack else None
                continue
            if node.role in ("specs", "specs_details"):
                group = next((x.seq for x in reversed(self.stack) if "specs_element" in x.classes), None)
            elif node.role in ("runtime", "caption"):
                group = next((x.seq for x in reversed(self.stack) if x.tag == "tr"), None)
            else:
                group = None
            self.events.append((node.role, value, group))

    def handle_data(self, data):
        if self.bad or any(x.tag in ("script", "style", "noscript", "template", "aside", "nav", "footer") or
                           x.classes & {"comments", "comment-list", "related-posts"} for x in self.stack):
            return
        for node in reversed(self.stack):
            if node.role not in ("", "runtime_table"):
                # An excessively long captured field cannot be an exact, supported measurement.
                if len(node.text) < 256:
                    node.text.append(data[:4000])
                break


def single(items):
    values = set(items)
    return values.pop() if len(values) == 1 else None


def attribute_pairs(events, name_role, value_role):
    rows = defaultdict(dict)
    for role, val, group in events:
        if role in (name_role, value_role) and group is not None:
            rows[group].setdefault(role, []).append(val)
    return [(r[name_role][0], r[value_role][0]) for r in rows.values()
            if len(r.get(name_role, [])) == len(r.get(value_role, [])) == 1]


def version(doc, events, heading):
    has_date = lambda s: isinstance(s, str) and re.fullmatch(r"\d{4}-\d\d-\d\d(?:T[\d:T+Z.-]+)?", s) is not None
    date = doc.meta.get("article:modified_time") or doc.meta.get("article:published_time")
    if not has_date(date):
        for block in doc.jsonld:
            try:
                data = json.loads(block)
            except (TypeError, ValueError, RecursionError):
                continue
            if not isinstance(data, dict) or clean(data.get("headline", "")) != heading:
                continue
            date = data.get("dateModified") or data.get("datePublished")
            if has_date(date):
                break
    if has_date(date):
        return date
    return single(v for k,v,_ in events if k == "byline_date" and re.fullmatch(r"[A-Z][a-z]{2,9} \d{1,2}, \d{4}", v)) or UNKNOWN


def add(result, identity, field_id, value, excerpt, date, **terms):
    name, unit, categories, scope = LAB_FIELDS[field_id]
    if identity.status != "identified" or identity.category not in categories:
        return
    terms = dict(publisher=PUBLISHERS[result.platform][1], tested_model=identity.model, tested_model_key=identity.model_key,
                 sample_status="发布者的单台/单组测试样机，结果未作独立复测", measurement_scope="whole_device",
                 configuration_scope=scope, dataset_version=date, **terms)
    result.facts.append(Fact(field_id, name, {"kind": "number", "value": value, "unit": unit},
                            clean(excerpt), [condition(k, LABELS[k], v) for k,v in terms.items()]))


def nb_identity(head, header, cpu):
    # Never infer the iPad chip from the publication year. Read the tested unit's processor field.
    match = re.fullmatch(r"(?:Apple )?(iPad (?:Pro|Air)) (\d{1,2}(?:\.\d)?) \(?(20\d\d)\)?(?: \(iPad (?:Air|Pro) Series\))?", header, re.I)
    if match:
        subj = re.escape(f"{match[1]} {match[2]}") + r"\s+\(?" + match[3] + r"\)?"
        if not re.search(subj+r"\s+review\b", head, re.I):
            return None, None
        chip = re.match(r"Apple (M\d+(?:\s+(?:Pro|Max|Ultra))?)\b", cpu, re.I)
        if not chip:
            return None, None
        normalized = f"{match[1]} {match[2]} 英寸 {chip[1]}"
        return normalized, identify(normalized, brand="Apple", source_kind="media")
    ident = identify(header, source_kind="media")
    compared = identify(head, source_kind="media")
    chip = re.match(r"Apple (M\d+(?:\s+(?:Pro|Max|Ultra))?)\b", cpu, re.I)
    if (ident.status != "identified" or compared.model_key != ident.model_key or ident.category != "laptop"
            or ident.brand != "Apple" or not chip or not ident.model.casefold().endswith(" " + chip[1].casefold())):
        return None, None
    return ident.model, ident


def notebook(result, events, doc):
    heading = single(v for k,v,_ in events if k == "heading")
    header = single(v for k,v,_ in events if k == "specs_header")
    if (not header or not heading or not re.search(r"\breview\b", heading, re.I)
            or re.search(r"\b(?:vs\.?|versus|head-to-head|compared to)\b", heading, re.I)):
        return
    specs = defaultdict(set)
    for k,v in attribute_pairs(events,"specs","specs_details"):
        specs[k].add(v)
    spec = lambda k: single(specs[k]) or ""
    source_title, identity = nb_identity(heading,header,spec("Processor"))
    if identity is None or identity.status != "identified":
        return
    result.title, result.brand, result.category = source_title, identity.brand, identity.category
    mem = re.match(r"(\d+) GB\b", spec("Memory"))
    disk = re.search(r"(?<!\d)(\d{2,5}) GB\b", spec("Storage"))
    # Reject configurable option lists rather than arbitrarily selecting the first capacity.
    storage_nonfree = re.sub(r"\d+(?:\.\d+)? GB free\b", "", spec("Storage"), flags=re.I)
    disk_values = set(re.findall(r"(?<![\d.])(\d{2,5}) GB\b", storage_nonfree, re.I))
    ram_values = set(re.findall(r"(?<![\d.])(\d+) GB\b", spec("Memory"), re.I))
    if not (mem and disk and ram_values == {mem[1]} and disk_values == {disk[1]}):
        return
    model_config = f"{header}; RAM {mem[1]} GB; SSD/flash {disk[1]} GB; {spec('Graphics adapter').split(',')[0][:60]}"
    row_data = defaultdict(set)
    for cap, val in attribute_pairs(events, "caption", "runtime"):
        label = re.fullmatch(r"WiFi Websurfing( max\. Brightness)?(?: \(([^()]{1,60})\))?", cap, re.I)
        m = re.fullmatch(r"(\d{1,3})h (\d{1,2})min",val)
        if label and m and int(m[2]) < 60 and 0 < int(m[1])*60+int(m[2]) < 10000:
            row_data[bool(label[1])].add((cap,val,int(m[1])*60+int(m[2]),label[2] or UNKNOWN))
    declared_150 = any(k == "paragraph" and re.search(
        r"(?:(?:our|the) (?:WLAN|Wi-Fi (?:web )?browsing) test.{0,55}?150 (?:cd/m²|nits))", v, re.I)
        for k,v,_ in events)
    for max_bright, states in row_data.items():
        if len(states) != 1:
            continue
        cap,val,minutes,browser = next(iter(states))
        suffix = "_max" if max_bright else "" if declared_150 else "_unstated"
        brightness = "该样机最高亮度（非统一亮度）" if max_bright else "150 cd/m²" if declared_150 else UNKNOWN
        protocol = "Notebookcheck WiFi Websurfing / " + brightness
        add(result, identity, "notebookcheck_wifi_runtime"+suffix, minutes, cap+": "+val,
            version(doc, events, heading), test_protocol=protocol, screen_brightness=brightness,
            workload="WiFi Websurfing", test_configuration=model_config, tested_ram_gb=mem[1], tested_storage_gb=disk[1],
            system_version=spec("Operating System")[:80] or UNKNOWN, test_description=cap+"; browser: "+browser)


def cined(result, events, doc):
    heading = single(v for k,v,_ in events if k == "mainheading")
    m = re.fullmatch(r"(Sony [aα](?:6\d{3}|\d+[rs]?\s+(?:IV|III|II|V))) Lab Test\s*[-–—]\s*Rolling Shutter, Dynamic Range and Latitude", heading or "", re.I)
    if not m:
        return
    sample = m[1]
    identity = identify(sample, source_kind="media")
    result.title, result.brand, result.category = sample, identity.brand, identity.category
    active = False
    strobe = False
    modes = defaultdict(set)
    for role, value, _ in events:
        if role == "section":
            active = bool(re.fullmatch(r"Rolling shutter of the "+re.escape(sample)+r"(?: in [\d p,and]+)?",value,re.I))
            strobe = False
        elif active and role == "paragraph" and "we use our strobe light" in value.lower():
            strobe = True
        elif active and role == "paragraph":
            primary = re.fullmatch(r"Using our standard strobe light reveals a rolling shutter value of (\d+(?:\.\d+)?)\s*ms running the "+re.escape(sample)+r" in 4K full-frame mode:", value, re.I)
            if primary and 0 < float(primary[1]) < 100:
                modes["full"].add((float(primary[1]),value))
        elif active and strobe and role == "figcaption":
            hit = re.fullmatch(r"Rolling shutter of the "+re.escape(sample)+r" for 4K (25|120)p:\s*(\d+(?:\.\d+)?)\s*ms", value,re.I)
            if hit and 0 < float(hit[2]) < 100:
                modes[hit[1]].add((float(hit[2]),value))
    for rate, entries in modes.items():
        if len(entries) != 1:
            continue
        val, excerpt = next(iter(entries))
        if rate == "full":
            add(result,identity,"cined_rolling_shutter_full_frame",val,excerpt,version(doc,events,heading),
                test_protocol="CineD strobe-light sensor readout", test_configuration=sample+"; 4K full frame",
                test_description="4K 全画幅读出，帧率未披露，不与裁切模式或不同帧率混排",firmware_version=UNKNOWN)
            continue
        add(result, identity, "cined_rolling_shutter_4k"+rate, val, excerpt, version(doc,events,heading),
            test_protocol="CineD strobe-light sensor readout", test_configuration=sample+"; 4K "+rate+"p",
            test_description="视频 4K "+rate+"p；原图注标识同一机身，非静态照片测量", firmware_version=UNKNOWN)


def chargerlab(result, events, doc):
    heading = single(v for k,v,_ in events if k == "mainheading")
    head = re.fullmatch(r"Charging Review of (Apple Watch Series \d{1,2})\s*\((Chinese Version)\)",heading or "",re.I)
    if not head:
        return
    subject = head[1]
    specimen, setups, readings = set(), set(), set()
    stage = None
    for role, value, _ in events:
        if role == "section":
            stage = value
        if role != "paragraph":
            continue
        if stage == "Product Appearance":
            hit = re.fullmatch(r"There is specs info printed on the bottom\. "+re.escape(subject)+r" (\d{2})mm\. Model: (A\d{4})\.",value,re.I)
            if hit:specimen.add(hit.groups())
        if stage != "Full Charging Test":
            continue
        hit = re.fullmatch(r"We use the Apple (\d{1,3})W charger and the original cable to fully charge the "+re.escape(subject)+r"\. And put them into a (\d{1,2})°C \([^)]{1,15}\) thermotank throughout the test\.",value,re.I)
        if hit: setups.add(hit.groups())
        if not value.startswith("It takes ") or not re.fullmatch(r"It takes (?:[\d ,a-z]+ to charge to (?:50|80|100)%(?:,? and |, |\.)){3}",value,re.I):
            continue
        arr = re.findall(r"(?:(\d{1,2}) hours? and )?(\d{1,3}) minutes? to charge to (50|80|100)%",value,re.I)
        if [row[2] for row in arr] != ["50","80","100"]:
            continue
        minutes = tuple((int(h or 0)*60+int(mi)) for h,mi,_ in arr)
        if all(not h or int(mi)<60 for h,mi,_ in arr) and 0 < minutes[0] < minutes[1] < minutes[2] < 720:
            readings.add(minutes)
    if not (len(specimen) == len(setups) == len(readings) == 1):
        return
    size,model = next(iter(specimen)); watts,temp = next(iter(setups))
    identity = identify(subject, source_kind="media")
    result.title, result.brand, result.category = f"{subject} {size}mm 国行",identity.brand,identity.category
    for percent, minutes in zip(("50","80","100"),next(iter(readings))):
        add(result,identity,"chargerlab_charge_"+("full" if percent=="100" else percent),minutes,
            f"Full Charging Test: {size}mm {model}; Apple {watts}W; {temp}°C; {minutes} min to {percent}%",
            version(doc,events,heading),test_protocol="ChargerLAB Full Charging Test",test_configuration=f"{size} mm / {model} / 国行 / 原装线",
            tested_case_mm=size,tested_sales_region="china",charger_power_w=watts,ambient_temperature=temp+" °C",
            energy_scope="至 "+percent+"%；起始电量未明确",test_description=f"恒温箱 {temp}°C，原装线，Apple {watts}W 电源；非所有地区通用",
            firmware_version=UNKNOWN)


def parse_independent_lab(result, html, doc):
    """Return only source-reported specimen facts, or explicit metadata/missing status."""
    if result.platform not in PUBLISHERS or result.source_kind != "media":
        return
    host, _ = PUBLISHERS[result.platform]
    result.facts.clear()
    result.price_quotes.clear()
    u = urlsplit(result.url)
    publication_path = {"notebookcheck": r"/[^/]*review[^/]*\.\d+\.0\.html", "cined": r"/[^/]*lab-test[^/]*/?",
                        "chargerlab": r"/charging-review-of-[\w-]+/?"}
    if u.hostname != host or not re.fullmatch(publication_path[result.platform], u.path, re.I):
        return
    sections = ReviewSections()
    sections.feed(html)
    sections.close()
    if sections.bad:
        return
    {"notebookcheck":notebook,"cined":cined,"chargerlab":chargerlab}[result.platform](result,sections.events,doc)
    if result.facts:
        result.status="parsed"
        result.identity_status="source_extracted"
        result.message="已取得独立媒体标明的同型号样机和其测试条件；不得外推到其他版本。"
    else:
        result.status="metadata_only" if result.title else "missing_data"
        result.message="没有找到可绑定唯一受测样机及测试条件的公开测量，不从规格、推荐区或评论补值。"
