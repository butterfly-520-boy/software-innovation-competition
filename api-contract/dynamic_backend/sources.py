"""Stable public collection API. URL policy, parsing and record types live in leaf modules."""
import http.client
import re
import ssl
from urllib.parse import urlsplit

from .bilibili_data import metadata_url, parse_video, video_id
from .product_html import HtmlDocument, metric_key, number, parse_html, public_page_bytes, schema_products
from .source_transport import POLICIES, PublicTransport, external_id, normalize_url, policy
from .source_types import Fact, ParsedSource, SourceFailure, clean

PARSER_VERSION = 'dynamic-web-1.4.0'


def parse_source(url,raw,shared_title=None):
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
