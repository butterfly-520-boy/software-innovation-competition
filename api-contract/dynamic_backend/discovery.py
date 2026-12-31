"""Discover specification URLs from live official directories, not product URL seeds."""
from dataclasses import dataclass,field
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit,urlunsplit
import re
import json

from .identification import identify
from .source_transport import public_page_bytes

INDEXES={
    ('Apple','laptop'):'https://support.apple.com/zh-cn/102869',
    ('Apple','tablet'):'https://support.apple.com/zh-cn/108043',
    ('Apple','phone'):'https://support.apple.com/zh-cn/108044',
    ('Sony','camera'):'https://www.sony.com/electronics/support/digital-cameras-interchangeable-lens-cameras',
    ('Sony','headphones'):'https://www.sony.com/electronics/support/wireless-headphones-bluetooth-headphones',
}


# Only these official public navigation structures are accepted. Product
# slugs come from the fetched index, never from a stock model list.
PHONE_INDEXES = {
    "OPPO": ("https://www.oppo.com/cn/smartphones/", r"/cn/smartphones/series-[a-z0-9-]+/([a-z0-9-]+)/?(?:specs/?)?", "/specs/"),
    "Honor": ("https://www.honor.com/cn/phones/", r"/cn/phones/(honor-[a-z0-9-]+)/?(?:spec/?)?", "/spec/"),
    "vivo": ("https://www.vivo.com.cn/", r"/vivo/(?:param/)?([a-z0-9-]+)/?", ""),
}
INDEXES.update({(brand, "phone"): entry[0] for brand, entry in PHONE_INDEXES.items()})


def _slug(x):
    return re.sub(r"[^a-z0-9]", "", x.casefold())


def phone_spec_url(brand, url, identity):
    root, pattern, suffix = PHONE_INDEXES[brand]
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != urlsplit(root).netloc:
        return None
    match = re.fullmatch(pattern, parts.path, re.I)
    if not match:
        return None
    product = match[1]
    model = _slug(identity.model)
    if model.startswith(brand.casefold()):
        model = model[len(brand):]
    candidate = _slug(product)
    if candidate.startswith(brand.casefold()):
        candidate = candidate[len(brand):]
    if not candidate or candidate != model:
        return None  # A recognized prefix is not the exact model.
    if brand == "vivo":
        path = "/vivo/param/" + product
    else:
        path = parts.path.rstrip("/")
        if not path.endswith(suffix.rstrip("/")):
            path += suffix
        else:
            path += "/"
    return urlunsplit(("https", parts.hostname, path, "", ""))


# Product identifiers come only from the manufacturer's visible product-gallery component.
# A model name guessed by a client is never used to synthesize a specification URL.
SONY_GALLERIES = {
    "camera": ("https://www.sony.co.in/interchangeable-lens-cameras/aps-c-e-mount-mirrorless",
               "gwx-aps-c-e-mount-mirrorless","interchangeable-lens-cameras"),
    "headphones": ("https://www.sony.co.in/headphones/headband","gwx-headband","headband-headphones"),
}

class Links(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.links=[];self.href=None;self.label=[];self.galleries={}
    def handle_starttag(self,tag,attrs):
        if tag=="ec-product-gallery":
            attrs=dict(attrs); category=attrs.get("category")
            source=attrs.get("aem-labels") or ""
            if category not in {v[1] for v in SONY_GALLERIES.values()} or len(source)>250000:return
            try: content=json.loads(source)
            except (ValueError,RecursionError):return
            if not isinstance(content,dict) or content.get("category3")!=category:return
            names=content.get("galleryOrderedProducts")
            if isinstance(names,list) and len(names)<=1000:
                self.galleries.setdefault(category,set()).update(x for x in names if isinstance(x,str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,48}",x))
        if tag=='a':self.href=dict(attrs).get('href');self.label=[]
    def handle_data(self,text):
        if self.href is not None:self.label.append(text)
    def handle_endtag(self,tag):
        if tag=='a' and self.href is not None:
            self.links.append((self.href,''.join(self.label)));self.href=None


@dataclass
class Discovery:
    status: str
    message: str
    model_key: str|None
    index_url: str|None=None
    candidates: list[str]=field(default_factory=list)
    index_sha256: str|None=None
    index_storage_key: str|None=None
    provider: str='official'
    steps: list[dict]=field(default_factory=list)


class OfficialDiscovery:
    def __init__(self,fetch_index):self.fetch_index=fetch_index
    def discover(self,identity,force=False):
        if identity.status!='identified':return Discovery('identity_unresolved','型号尚未唯一识别，未发起官网查找。',identity.model_key)
        root=INDEXES.get((identity.brand,identity.category))
        if identity.brand=="Apple" and identity.category=="laptop" and (identity.model or "").lower().startswith("macbook pro"):
            root="https://support.apple.com/zh-cn/108052"
        sony_gallery=None
        if identity.brand=="Sony" and (
            identity.category=="camera" and re.fullmatch(r"ILCE-6\d{3}",identity.model or "",re.I) or
            identity.category=="headphones" and re.fullmatch(r"WH-\d+XM\d+",identity.model or "",re.I)):
            sony_gallery=SONY_GALLERIES[identity.category]
            root=sony_gallery[0]
        if root is None:return Discovery('unsupported_family','该品牌/品类暂无自动官网发现规则；仍可直接提交官方资料。',identity.model_key)
        try:
            raw,sha,storage=self.fetch_index(root,force=True) if force else self.fetch_index(root)
        except Exception as exc:
            # Do not surface URLs containing keys or private error details.
            return Discovery('unavailable','官方目录暂时无法读取，保留已有商品信息。',identity.model_key,root)
        try:
            parser=Links();parser.feed(public_page_bytes(raw).decode('utf-8',errors='replace'));found=[]
        except (OSError, ValueError, EOFError):
            return Discovery('unavailable','官方目录解码失败。',identity.model_key,root)
        if sony_gallery:
            _,category,section=sony_gallery
            matching=[slug for slug in parser.galleries.get(category,set()) if slug==identity.model.lower()]
            urls=["https://www.sony.co.in/electronics/"+section+"/"+slug+"/specifications" for slug in matching]
            steps=[]
            if urls and identity.category=="camera":
                # Some legacy spec routes now lead to a product overview. Take only the explicit
                # full-spec link for the same SKU on the same official host. Never use another kit.
                try:
                    body,body_sha,body_key=self.fetch_index(urls[0],force=True) if force else self.fetch_index(urls[0])
                    links=Links();links.feed(public_page_bytes(body).decode("utf8",errors="replace"))
                    expected="https://www.sony.co.in/interchangeable-lens-cameras/products/"+matching[0]+"/spec"
                    precise={urljoin(urls[0],h) for h,t in links.links if t.strip().casefold()=="full specifications" and urljoin(urls[0],h)==expected}
                    if precise:
                        steps.append(dict(url=urls[0],sha256=body_sha,storage_key=body_key,status="explicit_full_specification_link"))
                        urls=[expected]
                except Exception:
                    pass  # Remaining candidate is still untrusted until the normal product parser verifies it.
            return Discovery("found" if urls else "not_found","从 Sony 官网品类目录取得精确型号，规格仍需核对。" if urls else "当前 Sony 品类目录未列出该精确型号。",identity.model_key,root,urls,sha,storage,steps=steps)
        for href,label in parser.links:
            url=urljoin(root,href);parts=urlsplit(url)
            if identity.brand=='Apple':
                if identity.category in ('laptop','tablet') and not re.search(r'技术规格|technical specifications',label,re.I):continue
                if parts.scheme!='https' or parts.netloc!='support.apple.com' or parts.query or parts.fragment or not re.fullmatch(r'/(?:zh-cn/)?\d+',parts.path):continue
                candidate=identify(label,brand='Apple',source_kind='manufacturer')
                if candidate.model_key!=identity.model_key:continue
                if not parts.path.startswith('/zh-cn/'):url=urlunsplit(('https',parts.hostname,'/zh-cn'+parts.path,'',''))
            elif identity.brand in PHONE_INDEXES:
                url=phone_spec_url(identity.brand,url,identity)
                if not url:continue
            else:
                if parts.hostname!='www.sony.com' or not re.search(r'/(?:ilce|wh|wf)-[a-z0-9-]+$',parts.path,re.I):continue
                candidate=identify(parts.path.rsplit('/',1)[-1],brand='Sony',source_kind='manufacturer')
                if candidate.model_key!=identity.model_key:continue
                url=urlunsplit(('https',parts.hostname,parts.path.rstrip('/')+'/specifications','',''))
            if url not in found:found.append(url)
        if len(found)>1 and identity.brand=="Apple" and identity.category in {"laptop","tablet","watch","headphones"}:
            return Discovery("ambiguous","官方目录返回多个同名规格页，未任意挑选。",identity.model_key,root,[],sha,storage)
        return Discovery('found' if found else 'not_found','已从官方目录发现待核对的规格页。' if found else '官方目录中未发现唯一匹配型号。',identity.model_key,root,found[:2],sha,storage)
