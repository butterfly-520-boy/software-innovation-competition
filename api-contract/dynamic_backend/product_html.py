"""Convert a single public HTML document to structured evidence, with explicit SKU checks."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
from html.parser import HTMLParser
import json
import re
from urllib.parse import urlsplit

from .discovery import phone_spec_url
from .identification import identify
from .identification import CAPACITY, CAPACITY_FIELDS, RAM_LABEL, STORAGE_LABEL, capacity_gb, listing_identity
from .independent_labs import PUBLISHERS as LAB_PUBLISHERS, parse_independent_lab
from .media_data import soundguys_measurements
from .category_specs import official_metrics, sony_modern_body_spec
from .price_data import extract_quotes, price_configuration, price_scope, quote_conditions, validity
from .source_types import Fact, ParsedSource, clean
from .source_transport import external_id, policy, public_page_bytes


class HtmlDocument(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta={}; self.jsonld=[]; self.parts=[]; self.hidden=0; self.ld=None; self.h1=[]; self.title=[]; self.in_h1=0; self.in_title=0
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='meta':
            key=attrs.get('property') or attrs.get('name')
            if key: self.meta[key.lower()]=attrs.get('content','')
        if tag in ('script','style','noscript'):
            self.hidden+=1
            if tag=='script' and attrs.get('type','').lower()=='application/ld+json': self.ld=[]
        if tag=='h1': self.in_h1+=1
        if tag=='title': self.in_title+=1
        if tag in ('h1','h2','h3','p','li','dt','dd','tr','br','div'): self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style','noscript'):
            self.hidden=max(0,self.hidden-1)
            if tag=='script' and self.ld is not None:
                if len(self.jsonld)<12 and sum(map(len,self.ld))<300_000: self.jsonld.append(''.join(self.ld))
                self.ld=None
        if tag=='h1': self.in_h1=max(0,self.in_h1-1)
        if tag=='title': self.in_title=max(0,self.in_title-1)
        if tag in ('h1','h2','h3','p','li','dt','dd','tr','div'): self.parts.append('\n')
    def handle_data(self,text):
        if self.ld is not None: self.ld.append(text)
        if not self.hidden: self.parts.append(text)
        if self.in_h1: self.h1.append(text)
        if self.in_title: self.title.append(text)
    def text(self):
        return '\n'.join(re.sub(r'\s+',' ',s).strip() for s in ''.join(self.parts).splitlines() if s.strip())


def schema_products(obj,depth=0):
    if depth>8: return []
    if isinstance(obj,list): return [item for part in obj[:100] for item in schema_products(part,depth+1)]
    if not isinstance(obj,dict): return []
    types=obj.get('@type',[]); types=[types] if isinstance(types,str) else types
    found=[obj] if any(t in ('Product','https://schema.org/Product','http://schema.org/Product') for t in types if isinstance(t,str)) else []
    for key in ('@graph','mainEntity','hasVariant','itemListElement','item'):
        if key in obj: found.extend(schema_products(obj[key],depth+1))
    return found


def number(value):
    try:
        n=Decimal(str(value))
        return n if n.is_finite() and 0<=n<=Decimal('1000000000000') else None
    except (InvalidOperation,ValueError): return None


def metric_key(label):
    normalized=re.sub('[^a-z0-9_.]+','_',str(label).lower()).strip('_')[:85]
    return normalized if normalized and normalized[0].isalpha() else 'field_'+hashlib.sha256(str(label).encode()).hexdigest()[:12]


def _read_dimensions(parsed, node):
    for key,label in [('weight','设备重量'),('depth','设备深度'),('width','设备宽度'),('height','设备高度')]:
        value=node.get(key)
        if not isinstance(value,dict): continue
        n=number(value.get('value')); unit=str(value.get('unitCode') or value.get('unitText') or '')
        conversion={'GRM':('g',1),'KGM':('g',1000),'g':('g',1),'kg':('g',1000),'MMT':('mm',1),'CMT':('mm',10),'mm':('mm',1),'cm':('mm',10)}.get(unit)
        if n is not None and conversion:
            unit,scale=conversion
            parsed.facts.append(Fact('carry_weight' if key=='weight' else key,label,dict(kind='number',value=float(n*scale),unit=unit),clean(json.dumps(value,ensure_ascii=False))))


def _read_properties(parsed, node):
    kind = parsed.source_kind
    props=node.get('additionalProperty',[]); props=[props] if isinstance(props,dict) else props
    for prop in props[:50] if isinstance(props,list) else []:
        if not isinstance(prop,dict) or not prop.get('name') or 'value' not in prop: continue
        name=clean(prop['name']); n=number(prop['value']); unit=clean(prop.get('unitText') or prop.get('unitCode') or '')
        field = next((field for field, label_pattern in (('ram_gb', RAM_LABEL), ('storage_gb', STORAGE_LABEL))
                      if re.fullmatch(label_pattern, name, re.I)), None)
        if field:
            raw_value = str(prop['value']).strip()
            match = re.fullmatch(CAPACITY, raw_value if re.search(r"[A-Za-z]", raw_value) else raw_value + " " + unit, re.I)
            if match and 0 < (size := capacity_gb(*match.groups())) <= (64 if field == 'ram_gb' else 16384):
                parsed.facts.append(Fact(field, CAPACITY_FIELDS[field], dict(kind='text',value=str(size)),
                    clean(json.dumps(prop,ensure_ascii=False))))
            continue
        if kind == 'manufacturer' and name.lower() in ('chipset', 'processor', 'soc', '芯片', '处理器'):
            chip = prop['value']
            if isinstance(chip, str) and 2 <= len(clean(chip)) <= 65:
                parsed.facts.append(Fact('chipset_name','搭载芯片',dict(kind='text',value=clean(chip)),name+' '+clean(chip)))
        if n is not None and unit:
            parsed.facts.append(Fact(metric_key(name),name,dict(kind='number',value=float(n),unit=unit),clean(json.dumps(prop,ensure_ascii=False))))


def _read_offers(parsed, node):
    # A media site's catalogue offers are not a merchant's confirmed quote.
    if parsed.source_kind not in ("manufacturer", "retailer"):
        return
    platform, url = parsed.platform, parsed.url
    # The URL/pageConfig still identifies the selected JD SKU even when
    # the Product object omits it. A nested Offer cannot override it.
    if platform == 'jd' and parsed.external_id:
        node = {**node, 'sku': parsed.external_id}
    identity = listing_identity(parsed)
    parsed.price_quotes=extract_quotes(node,url,platform)
    for quote in parsed.price_quotes:
        quote['selection']=validity(quote,datetime.now(timezone.utc))
        quote['configuration'] = price_configuration(identity, '公开标价')
        if quote['selection'] == 'single_offer' and (
            identity.status == 'ambiguous' or 'ambiguous' in identity.attributes.values()
        ):
            quote['selection'] = 'ambiguous_offer'
    if len(parsed.price_quotes)==1 and parsed.price_quotes[0]['selection']=='single_offer':
        q=parsed.price_quotes[0]
        parsed.facts.append(Fact('purchase_cost','公开网页标价 · 非到手价',dict(kind='money',amount=q['amount'],currency=q['currency']),
            clean(json.dumps({k:q.get(k) for k in ('amount','currency','listing_sku','availability')},ensure_ascii=False)),quote_conditions(q)+price_scope(identity)))


def domestic_phone_specs(parsed, title, text):
    """Bounded extraction from the verified official spec layout, not index advertising."""
    brands = {"oppo": "OPPO", "honor": "Honor", "vivo": "vivo"}
    brand = brands.get(parsed.platform)
    if brand is None:
        return
    identity = identify(title, brand=brand, source_kind="manufacturer")
    if identity.status != "identified" or identity.category != "phone":
        return
    approved = phone_spec_url(brand, parsed.url, identity)
    if approved is None or urlsplit(approved).path.rstrip("/").casefold() != urlsplit(parsed.url).path.rstrip("/").casefold():
        return
    parsed.title = identity.model
    parsed.brand = brand
    parsed.category = "phone"
    parsed.identity_status = "source_extracted"
    lines = text.splitlines()
    adjacent = []
    for i, line in enumerate(lines[:-1]):
        if line == "移动平台" and brand == "OPPO" and i > 0 and lines[i-1] == "芯片":
            adjacent.append(lines[i+1])
        elif line == "CPU型号" and brand in {"vivo", "Honor"} and i > 0 and lines[i-1] == "处理器":
            adjacent.append(lines[i+1])
    chips = set()
    for row in adjacent:
        name = re.split(r"[，,]", row, maxsplit=1)[0].strip()
        if re.fullmatch(r"(?:(?:MediaTek|联发科)\s*)?天玑\s*\d{3,4}(?:\s*(?:s|Pro|Ultra|Max|Elite|Plus|\+))?|"
                        r"(?:(?:Qualcomm|高通)\s*)?骁龙\s*\d{3,4}(?:\s*[GT]\+?)?|"
                        r"(?:第[一二三四五六]代)?\s*(?:高通\s*)?骁龙\s*[678](?:\s*\+)?\s*(?:至尊版|至尊领先版|领先版|Gen\s*\d)?",
                        name, re.I):
            chips.add(name)
    if len(chips) == 1:
        chip = chips.pop()
        parsed.facts.append(Fact("chipset_name", "搭载芯片", dict(kind="text", value=chip),
                                 ("移动平台" if brand == "OPPO" else "CPU型号") + "：" + chip))
    weights = set()
    for i, line in enumerate(lines[:-1]):
        if line == "重量":
            value = re.fullmatch(r"(?:约\s*)?(\d{2,3}(?:\.\d+)?)\s*(?:g|克)", lines[i+1], re.I)
            if value:
                weights.add((float(value[1]), lines[i+1]))
    if len(weights) == 1:
        grams, snippet = weights.pop()
        parsed.facts.append(Fact("carry_weight", "设备重量", dict(kind="number", value=grams, unit="g"),
                                 "重量：" + snippet))


def _manufacturer_specs(parsed, title, text):
    platform, url = parsed.platform, parsed.url
    # Page-level manufacturer adapter: any model, no known-ID lookup.
    if platform=='apple' and ('技术规格' in title or 'Technical Specifications' in title):
        parsed.title=re.split(r'\s*[-–|]\s*(?:技术规格|Technical Specifications)',title,maxsplit=1)[0]
        parsed.brand='Apple'; parsed.identity_status='source_extracted'
        if (urlsplit(url).hostname or '') == 'support.apple.com':
            chips = set(re.findall(r'^\s*(A[0-9]{1,2}(?:\s+Pro)?)\s*(?:芯片|chip)\s*$', text, re.M))
            if len(chips) == 1:
                chip, = chips
                parsed.facts.append(Fact('chipset_name','搭载芯片',dict(kind='text',value=chip),chip+' 芯片'))
        patterns=[('carry_weight','设备重量',r'重量[：:]\s*([\d.]+)\s*(千克|克)\b'),
                  ('thickness','设备厚度',r'厚度[：:]\s*([\d.]+)\s*(毫米|厘米)'),
                  ('screen_size','屏幕标称对角线',r'([\d.]+)\s*英寸\s*\(对角线\)')]
        # Ignore product-page recommendations/footnotes as identity evidence.
        for key,label,pattern in patterns:
            hits=list(re.finditer(pattern,text)); values={m.group(1)+(m.group(2) if m.lastindex==2 else '') for m in hits}
            if len(values)!=1: continue
            hit=hits[0]; val=Decimal(hit.group(1)); original=hit.group(2) if hit.lastindex==2 else '英寸'
            unit,scale={'千克':('g',1000),'克':('g',1),'毫米':('mm',1),'厘米':('mm',10),'英寸':('inch',1)}[original]
            parsed.facts.append(Fact(key,label,dict(kind='number',value=float(val*scale),unit=unit),clean(hit.group(0))))
    elif platform in ('oppo','honor','vivo'):
        domestic_phone_specs(parsed,title,text)
    elif platform=='sony' and 'specification' in text.lower():
        path_model=re.search(r'/((?:ilce|wh|wf|ilme|dsc)-[a-z0-9-]+)(?:/|$)',urlsplit(url).path,re.I)
        wanted=path_model.group(1).upper() if path_model else None
        match=re.search(re.escape(wanted),text,re.I) if wanted else re.search(r'\b(?:ILCE|WH|WF|ILME|DSC)-[A-Z0-9-]+\b',text)
        if match:
            parsed.title=wanted or match.group(0); parsed.brand='Sony'; parsed.identity_status='source_extracted'
            for pattern,scope in [(r'WEIGHT \(WITH BATTERY AND MEMORY CARD INCLUDED\)\s*[^\n]*?([\d.]+)\s*g\b','机身含电池和存储卡、不含镜头'),(r'WEIGHT\s*Approx\.\s*([\d.]+)\s*g\b','设备本体标称重量')]:
                hit=re.search(pattern,text,re.I)
                if hit:
                    parsed.facts.append(Fact('carry_weight','设备重量',dict(kind='number',value=float(hit.group(1)),unit='g'),clean(hit.group(0)),[dict(key='configuration_scope',label='适用范围',value=dict(kind='text',value=scope))])); break


def parse_html(url,raw,shared_title=None):
    platform,kind=policy(urlsplit(url).hostname or '') or (None,'unknown')
    parsed=ParsedSource(url,platform,kind,'missing_data','来源中尚未提取到可靠商品字段。',external_id=external_id(url),raw=raw)
    try:
        html=public_page_bytes(raw).decode('utf-8',errors='replace')
    except (ValueError, OSError, EOFError):
        parsed.message='未能在读取上限内解码来源页面。'
        return parsed
    if re.search(r'cf-chl-|challenges.cloudflare.com/turnstile|<title>\s*(?:Just a moment|Access Denied|人机验证|安全验证)',html,re.I):
        parsed.status='requires_verification'; parsed.message='来源要求人工验证；未尝试绕过。'; return parsed
    doc=HtmlDocument(); doc.feed(html)
    text=doc.text()
    title=clean(doc.meta.get('og:title') or ''.join(doc.h1) or ''.join(doc.title))
    if re.search(r'^(?:登录|京东登录|淘宝登录|用户登录|Sign in|Login)(?:[\s|_-]|$)',title,re.I):
        parsed.status='requires_authorization'; parsed.message='来源正文为登录页面。'; return parsed
    if platform == 'sony' and kind == 'manufacturer' and sony_modern_body_spec(parsed,html,text):
        return parsed
    if platform in LAB_PUBLISHERS:
        parse_independent_lab(parsed, html, doc)
        return parsed
    if platform=='jd' and (title in ('京东','京东商城','京东网上商城') or ('正品低价' in title and '轻松购物' in title and len(title)<100)):
        parsed.status='missing_data'; parsed.message='商品链接已接收，但来源返回京东通用页面，尚未取得有效商品标题、配置或价格。'; return parsed
    if platform=='jd':
        # Public pageConfig identifies the main SKU; unrelated recommendation IDs
        # elsewhere in HTML must not be mistaken for the selected product.
        config=re.search(r'\b(?:var|let|const)\s+pageConfig\s*=\s*\{[\s\S]{0,1000}?\bproduct\s*:\s*\{([\s\S]{0,6000}?)\n\s*\}',html)
        if config:
            sku=re.search(r'^\s*skuid\s*:\s*[\'"]?(\d{5,20})\b',config.group(1),re.M)
            if sku:
                if parsed.external_id and parsed.external_id!=sku.group(1):
                    parsed.title=title or None; parsed.status='metadata_only'; parsed.message='页面主SKU与输入链接不一致，未引用数值。'; return parsed
                parsed.external_id=sku.group(1)
            cat=re.search(r'\bcat\s*:\s*\[\s*([\d,\s]+)\]',config.group(1))
            if cat:
                ids=re.findall(r'\d+',cat.group(1))
                if ids: parsed.category='jd_category_'+ids[-1]
    nodes=[]
    for block in doc.jsonld:
        try: nodes.extend(schema_products(json.loads(block)))
        except (ValueError,TypeError,RecursionError): continue
    # A page that advertises several models/variants cannot silently choose the first one.
    unique={json.dumps(n,sort_keys=True,ensure_ascii=False) for n in nodes}
    if len(unique)>1:
        parsed.title=title or None; parsed.status='metadata_only'; parsed.message='页面包含多个商品或配置，需明确所选SKU后才能引用数值。'
        if platform == 'sony' and kind == 'manufacturer' and parsed.title:
            ident = listing_identity(parsed)
            if ident.status == 'identified' and ident.brand == 'Sony' and all(
                    isinstance(n.get('name'), str) and identify(n['name'], brand='Sony').model_key == ident.model_key for n in nodes):
                # Same model in several colours/kits: never select a product/offer/SKU.
                # The source-specific parser independently checks the document's model/standalone body column.
                parsed.facts.extend(official_metrics(parsed, ident, text))
                if parsed.facts:
                    parsed.status='parsed'; parsed.identity_status='source_extracted'
                    parsed.message='同型号多配置页，仅引用明确的型号或单机身规格，不代表任一 SKU，未采用价格。'
        return parsed
    if nodes:
        node=nodes[0]; parsed.title=clean(node.get('name') or title) or None
        if platform=='jd' and parsed.external_id and node.get('sku') is not None and str(node['sku'])!=parsed.external_id:
            parsed.status='metadata_only';parsed.message='结构化商品SKU与当前商品链接不一致，未采用其价格或规格。';return parsed
        hint=node.get('model') or node.get('mpn')
        parsed.model_hint=clean(hint.get('name')) if isinstance(hint,dict) and hint.get('name') else clean(hint) if isinstance(hint,str) else None
        brand=node.get('brand'); parsed.brand=clean(brand.get('name')) if isinstance(brand,dict) and brand.get('name') else clean(brand) if isinstance(brand,str) else None
        category=node.get('category')
        if isinstance(category,str) and category.strip(): parsed.category=metric_key(category)
        parsed.identity_status='source_extracted'
        _read_dimensions(parsed, node)
        _read_properties(parsed, node)
        _read_offers(parsed, node)
    elif kind == "manufacturer":
        _manufacturer_specs(parsed, title, text)
    if kind == "manufacturer" and parsed.title:
        ident=listing_identity(parsed)
        parsed.facts.extend(official_metrics(parsed,ident,text))
    if platform=='soundguys':
        # Generic Product/compare-spec figures must never be relabelled as lab tests.
        parsed.facts=[];parsed.price_quotes=[]
        soundguys_measurements(parsed,html,doc)
    product_path=platform=='jd' and re.fullmatch(r'/(?:product/)?[^/]+\.html',urlsplit(url).path)
    if not parsed.title and title and title not in ('京东','淘宝','Apple','Sony','Specifications') and (parsed.external_id or product_path or kind=='media'):
        parsed.title=title; parsed.identity_status='metadata_only'
    if parsed.facts:
        parsed.status='parsed'; parsed.message='已提取公开来源字段；配置与测试口径仍需核查。'
    elif parsed.title:
        parsed.status='metadata_only'; parsed.message='仅取得页面商品/内容元数据，没有生成测评指标。'
    if shared_title and not parsed.title:
        parsed.message+=' 分享标题仅作为用户输入保留，未充当已验证页面内容。'
    return parsed
