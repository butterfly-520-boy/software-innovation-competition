"""Website adapters selected by domain, never by a list of product URLs or models."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import gzip
from html.parser import HTMLParser
import hashlib
import http.client
import ipaddress
from io import BytesIO
import json
import re
import socket
import ssl
import time
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, urljoin
from .identification import CAPACITY, CAPACITY_FIELDS, RAM_LABEL, STORAGE_LABEL, capacity_gb, listing_identity

PARSER_VERSION = 'dynamic-web-1.4.0'


@dataclass
class Fact:
    key: str
    label: str
    value: dict
    excerpt: str
    conditions: list[dict] = field(default_factory=list)


@dataclass
class ParsedSource:
    url: str
    platform: str | None
    source_kind: str
    status: str
    message: str
    title: str | None = None
    brand: str | None = None
    category: str | None = None
    external_id: str | None = None
    identity_status: str = 'unresolved'
    facts: list[Fact] = field(default_factory=list)
    raw: bytes | None = field(default=None, repr=False)
    collected_at: str | None = None
    model_hint: str | None = None
    origin: str = 'user_input'
    for_records: list[int] = field(default_factory=list)
    price_quotes: list[dict] = field(default_factory=list)
    related_videos: list[str] = field(default_factory=list)
    video_metadata: dict | None = None


# These are source policies, not product registration. Unknown product paths are accepted.
POLICIES = {
    'electronics.sony.com': ('sony_store','retailer'),
    'store.dji.com': ('dji_store','manufacturer'),
    'www.ifixit.com': ('ifixit','media'),
    'jd.com': ('jd','retailer'), '3.cn': ('jd','retailer'), 'tmall.com': ('tmall','retailer'), 'taobao.com': ('taobao','retailer'),
    'tb.cn': ('taobao','retailer'), 'mi.com': ('xiaomi','manufacturer'),
    'support.apple.com': ('apple','manufacturer'), 'apple.com': ('apple','manufacturer'),
    'www.apple.com.cn': ('apple','manufacturer'),
    'sony.com': ('sony','manufacturer'), 'sony.co.in': ('sony','manufacturer'),
    'helpguide.sony.net': ('sony','manufacturer'), 'bilibili.com': ('bilibili','media'),
    'b23.tv': ('bilibili','media'), 'socpk.com': ('socpk','media'), 'gsmarena.com': ('gsmarena','media'),
    'soundguys.com': ('soundguys','media'), 'ysjf.com': ('mediastorm','media'),
}


def policy(host):
    host = host.lower().rstrip('.')
    for domain in sorted(POLICIES, key=len, reverse=True):
        if host == domain or host.endswith('.'+domain):
            return POLICIES[domain]
    return None


def normalize_url(url):
    parts = urlsplit(str(url).strip())
    if parts.scheme not in ('https','http') or not parts.hostname or parts.username or parts.password or parts.port not in (None,80,443):
        raise ValueError('需要不携带登录信息的HTTP/HTTPS商品链接。')
    host = parts.hostname.encode('idna').decode().lower().rstrip('.')
    if len(url) > 2048 or re.search(r'[\x00-\x20\\]', str(url)):
        raise ValueError('链接包含无效字符或过长。')
    # Link tracking is not product identity; retain all configuration/SKU query fields.
    query = [(k,v) for k,v in parse_qsl(parts.query,keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in ('fbclid','gclid')]
    return urlunsplit(('https', host, parts.path or '/', urlencode(sorted(query)), ''))


def external_id(url):
    parts=urlsplit(url); p=policy(parts.hostname or '')
    if p is None: return None
    if p[0]=='jd':
        match=re.search(r'/(?:product/)?(\d+)\.html(?:/|$)',parts.path)
        return match.group(1) if match else None
    if p[0] in ('tmall','taobao'):
        return dict(parse_qsl(parts.query)).get('id')
    return None


class SourceFailure(Exception):
    def __init__(self,status,message):
        self.status,self.message=status,message
        super().__init__(message)


class PublicTransport:
    """Public DNS is checked and pinned for TLS; every redirect is revalidated.

    No cookies, credentials, browser profile, insecure TLS or proxy bypass tricks.
    Domain-level adapters bound the initial surface. No arbitrary/private URL fetch.
    """
    def __call__(self,url):
        deadline=time.monotonic()+25
        for redirect in range(4):
            url=normalize_url(url); parts=urlsplit(url)
            if policy(parts.hostname) is None:
                raise SourceFailure('unsupported_source','链接跳转到了尚未接入的网站。')
            addresses=socket.getaddrinfo(parts.hostname,443,type=socket.SOCK_STREAM)
            ips=list(dict.fromkeys(row[4][0] for row in addresses))
            if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
                raise SourceFailure('invalid_url','来源地址不能指向本机、内网或保留网络。')
            remaining=deadline-time.monotonic()
            if remaining <= 0: raise SourceFailure('unavailable','读取来源超时。')
            connection=http.client.HTTPSConnection(parts.hostname,timeout=min(remaining,8)); response=None
            sock=socket.create_connection((ips[0],443),timeout=min(remaining,8))
            try:
                connection.sock=ssl.create_default_context().wrap_socket(sock,server_hostname=parts.hostname)
                connection.request('GET', urlunsplit(('', '', parts.path, parts.query, '')),
                    headers={'User-Agent':'DigitalSelection/0.7 PublicSourceCheck','Accept':'application/json,text/html,application/xhtml+xml','Accept-Language':'zh-CN,zh;q=0.9,en;q=0.7','Accept-Encoding':'identity'})
                response=connection.getresponse()
                if response.status in (301,302,303,307,308):
                    destination=response.getheader('Location')
                    if not destination: raise SourceFailure('unavailable','来源重定向缺少目标。')
                    url=urljoin(url,destination)
                    if re.search(r'(?:passport|login|signin|auth)\.',urlsplit(url).hostname or '',re.I):
                        raise SourceFailure('requires_authorization','来源跳转到登录或授权页面。')
                    continue
                if response.status in (401,407): raise SourceFailure('requires_authorization','来源要求登录或授权；未尝试绕过。')
                if response.status in (403,412,429): raise SourceFailure('requires_verification','来源拒绝自动读取或要求人工验证；未尝试绕过。')
                if response.status!=200: raise SourceFailure('unavailable',f'来源返回HTTP {response.status}。')
                content_type=response.getheader('Content-Type','').lower()
                if not any(t in content_type for t in ('html','application/xml','text/xml','application/json')): raise SourceFailure('missing_data','当前适配器仅支持公开HTML、JSON及XML目录。')
                chunks=[]; size=0
                while True:
                    remaining=deadline-time.monotonic()
                    if remaining<=0: raise SourceFailure('unavailable','读取来源超时。')
                    if connection.sock: connection.sock.settimeout(min(remaining,8))
                    chunk=response.read(65536)
                    if not chunk: break
                    chunks.append(chunk); size+=len(chunk)
                    if size>3_000_000: raise SourceFailure('missing_data','网页超出3MB单页读取限制。')
                return b''.join(chunks),url
            finally:
                if response is not None: response.close()
                connection.close(); sock.close()
        raise SourceFailure('unavailable','来源跳转次数超过限制。')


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


def clean(text):
    return re.sub(r'\s+',' ',str(text)).strip()[:300]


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


def public_page_bytes(raw):
    limit = 3_000_000
    if raw.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=BytesIO(raw)) as stream:
            raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Public page exceeds the decoded size limit")
    return raw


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
        parsed.title=title or None; parsed.status='metadata_only'; parsed.message='页面包含多个商品或配置，需明确所选SKU后才能引用数值。'; return parsed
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
        for key,label in [('weight','设备重量'),('depth','设备深度'),('width','设备宽度'),('height','设备高度')]:
            value=node.get(key)
            if not isinstance(value,dict): continue
            n=number(value.get('value')); unit=str(value.get('unitCode') or value.get('unitText') or '')
            conversion={'GRM':('g',1),'KGM':('g',1000),'g':('g',1),'kg':('g',1000),'MMT':('mm',1),'CMT':('mm',10),'mm':('mm',1),'cm':('mm',10)}.get(unit)
            if n is not None and conversion:
                unit,scale=conversion
                parsed.facts.append(Fact('carry_weight' if key=='weight' else key,label,dict(kind='number',value=float(n*scale),unit=unit),clean(json.dumps(value,ensure_ascii=False))))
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
        # A media site's catalogue offers are not a merchant's confirmed quote.
        if kind in ('manufacturer','retailer'):
            from .price_data import extract_quotes,quote_conditions,validity,price_scope,price_configuration
            from datetime import datetime,timezone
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
    elif kind=='manufacturer':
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
    if platform=='soundguys':
        # Generic Product/compare-spec figures must never be relabelled as lab tests.
        parsed.facts=[];parsed.price_quotes=[]
        from .media_data import soundguys_measurements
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


def metric_key(label):
    normalized=re.sub('[^a-z0-9_.]+','_',str(label).lower()).strip('_')[:85]
    return normalized if normalized and normalized[0].isalpha() else 'field_'+hashlib.sha256(str(label).encode()).hexdigest()[:12]


def parse_source(url,raw,shared_title=None):
    from .bilibili_data import video_id,parse_video
    if video_id(url) or (urlsplit(url).hostname=='api.bilibili.com' and urlsplit(url).path=='/x/web-interface/view'):
        return parse_video(url,raw)
    return parse_html(url,raw,shared_title)


def text_urls(text):
    return [match.group(0).rstrip('.,;!?)]}，。；！？）】》') for match in re.finditer(r'https?://[^\s<>"，。；、【】]+',text,re.I)][:6]


class SourceCollector:
    def __init__(self,transport=None): self.transport=transport or PublicTransport()
    def collect(self,url,shared_title=None):
        try:
            url=normalize_url(url); selected=policy(urlsplit(url).hostname or '')
            if selected is None: return ParsedSource(url,None,'unknown','unsupported_source','此网站尚未接入；可补充文字或截图，不会套用预置商品。')
            from .bilibili_data import metadata_url
            request_url=metadata_url(url) or url
            for attempt in range(2):
                try:
                    raw,final=self.transport(request_url);break
                except (OSError,http.client.HTTPException) as exc:
                    if isinstance(exc,ssl.SSLCertVerificationError) or attempt==1:raise
            parsed=parse_source(url if request_url!=url else final,raw,shared_title)
            if not parsed.external_id: parsed.external_id=external_id(url)
            return parsed
        except SourceFailure as exc:
            selected=policy(urlsplit(url).hostname or '')
            return ParsedSource(url,selected[0] if selected else None,selected[1] if selected else 'unknown',exc.status,exc.message,external_id=external_id(url))
        except ValueError:
            return ParsedSource(str(url),None,'unknown','invalid_url','链接格式无效或含登录信息。')
        except (OSError,http.client.HTTPException):
            selected=policy(urlsplit(url).hostname or '')
            return ParsedSource(url,selected[0] if selected else None,selected[1] if selected else 'unknown','unavailable','公开来源暂时无法读取，可稍后刷新或补充材料。',external_id=external_id(url))
