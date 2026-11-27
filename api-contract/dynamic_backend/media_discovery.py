"""Bounded public sitemap -> exact product page -> matching review discovery."""
import re
from urllib.parse import urljoin,urlsplit
from xml.etree import ElementTree as ET
from .discovery import Discovery,Links
from .identification import identify,key

CATALOG='https://www.soundguys.com/sitemap-catalog.xml'


class MediaDiscovery:
    def __init__(self,fetch_index):self.fetch_index=fetch_index
    def discover(self,identity,force=False):
        if identity.status!='identified' or identity.category!='headphones':
            return Discovery('unsupported_family','该品类尚未启用媒体自动发现；可直接补充测评链接。',identity.model_key)
        steps=[]
        def fetch(url):
            raw,sha,storage=self.fetch_index(url,force=force)
            steps.append(dict(url=url,snapshot_sha256=sha,storage_key=storage))
            return raw,sha,storage
        try:
            raw,sha,storage=fetch(CATALOG)
            # Use the publisher's advertised sitemap; no private search endpoint or IDs.
            indexes=ET.fromstring(raw)
            maps=[n.text for n in indexes.findall('{*}sitemap/{*}loc') if n.text and urlsplit(n.text).hostname=='www.soundguys.com' and urlsplit(n.text).path=='/sitemap-products.xml'][:2]
            products=[]
            for url in maps:
                page,_,_=fetch(url)
                for node in ET.fromstring(page).findall('{*}url/{*}loc'):
                    candidate=node.text or '';parts=urlsplit(candidate)
                    if parts.hostname!='www.soundguys.com' or not re.fullmatch(r'/product/[a-z0-9-]+/',parts.path):continue
                    # Require the entire brand/model slug; a case "for WH-..." is not the device.
                    if key(parts.path.split('/')[-2])==key(identity.brand+' '+identity.model):products.append(candidate)
            if len(set(products))!=1:return Discovery('not_found','公开目录中未找到唯一型号产品页；不按相似型号猜选。',identity.model_key,CATALOG,[],sha,storage,provider='soundguys',steps=steps)
            page,_,_=fetch(products[0]);links=Links();links.feed(page.decode('utf-8',errors='replace'));found=[]
            for href,label in links.links:
                url=urljoin(products[0],href);parts=urlsplit(url)
                if parts.hostname!='www.soundguys.com' or not re.fullmatch(r'/[a-z0-9-]+-review-\d+/?',parts.path):continue
                slug=re.sub(r'-review-\d+/?$','',parts.path.strip('/'))
                if key(slug)!=key(identity.brand+' '+identity.model):continue
                if url not in found:found.append(url)
            return Discovery('found' if len(found)==1 else 'not_found','已由公开目录找到对应测评，仍需正文核对。' if len(found)==1 else '没有唯一对应测评文章。',identity.model_key,CATALOG,found if len(found)==1 else [],sha,storage,provider='soundguys',steps=steps)
        except Exception:
            return Discovery('unavailable','公开测评目录暂时不可用，已有结果不受影响。',identity.model_key,CATALOG,provider='soundguys',steps=steps)
