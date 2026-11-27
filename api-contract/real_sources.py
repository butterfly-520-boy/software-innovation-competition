"""EXPERIMENTAL fixed-sample source pilot, not the production ingestion catalogue.

The dynamic-input/MySQL+Redis design supersedes this fixed runtime catalogue.
Keep only as an extraction/regression checkpoint; do not extend CATALOG for
ordinary new products. See 项目工程文档/13-动态输入与存储架构修订.md.
No shopping credentials, arbitrary URL fetch or ML claims.
"""
from __future__ import annotations

import hashlib
import re
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser


def now():
    return datetime.now(timezone.utc).isoformat()


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript'):
            self.skip += 1
        if tag in ('p', 'h1', 'h2', 'h3', 'li', 'dt', 'dd', 'tr', 'br', 'div'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript'):
            self.skip = max(0, self.skip - 1)
        if tag in ('p', 'h1', 'h2', 'h3', 'li', 'dt', 'dd', 'tr', 'div'):
            self.parts.append('\n')

    def handle_data(self, text):
        if not self.skip:
            self.parts.append(text)

    def lines(self):
        return [re.sub(r'\s+', ' ', s).strip() for s in ''.join(self.parts).splitlines() if s.strip()]


@dataclass(frozen=True)
class SourceProduct:
    id: str
    category: str
    brand: str
    label: str
    aliases: tuple[str, ...]
    url: str
    adapter: str
    scope: str


CATALOG = (
    SourceProduct('apple_iphone16pro', 'phone', 'Apple', 'iPhone 16 Pro', ('iphone16pro', '苹果16pro'), 'https://support.apple.com/zh-cn/121031', 'iphone', '机型级规格；容量、颜色和销售版本待购物信息确认'),
    SourceProduct('apple_iphone16promax', 'phone', 'Apple', 'iPhone 16 Pro Max', ('iphone16promax', '苹果16promax'), 'https://support.apple.com/zh-cn/121032', 'iphone', '机型级规格；容量、颜色和销售版本待购物信息确认'),
    SourceProduct('apple_ipad13m4', 'tablet', 'Apple', 'iPad Pro 13 M4', ('ipadpro13m4', '13英寸ipadprom4', 'ipadpro13英寸m4'), 'https://support.apple.com/zh-cn/119891', 'ipad', '仅13英寸M4无线局域网机型；不含键盘及保护壳'),
    SourceProduct('apple_air13m4', 'laptop', 'Apple', 'MacBook Air 13 M4', ('macbookair13m4', 'macbookair13英寸m4'), 'https://support.apple.com/zh-cn/122209', 'mac', '仅2025年13英寸M4机型；不含电源适配器'),
    SourceProduct('apple_watch10_46gps', 'smartwatch', 'Apple', 'Apple Watch Series 10 46mm GPS', ('applewatchseries10', 'applewatch10', '苹果手表s10'), 'https://support.apple.com/zh-cn/121202', 'watch', '仅46mm铝金属GPS表壳；不含表带；不是蜂窝或钛金属版'),
    SourceProduct('sony_a6700', 'camera', 'Sony', 'Sony α6700', ('sonya6700', '索尼a6700', '索尼6700', 'a6700', 'ilce6700'), 'https://www.sony.com/electronics/support/e-mount-body/ilce-6700/specifications', 'camera', '机身含电池及存储卡；不含镜头，不能视为完整拍摄套装'),
    SourceProduct('sony_wh1000xm5', 'headphones', 'Sony', 'Sony WH-1000XM5', ('sonywh1000xm5', '索尼wh1000xm5', 'wh1000xm5'), 'https://www.sony.co.in/electronics/headband-headphones/wh-1000xm5/specifications', 'headphones', '仅头戴式WH-1000XM5；不是入耳式WF-1000XM5'),
)
BY_ID = {p.id: p for p in CATALOG}
NORMALIZE = lambda s: re.sub(r'[^a-z0-9\u4e00-\u9fff]', '', s.lower().replace('α', 'a'))


def matches(text):
    """Longest non-overlapping alias first: Pro must not also match Pro Max."""
    haystack = NORMALIZE(text)
    hits = []
    for p in CATALOG:
        for alias in (*p.aliases, p.label):
            needle = NORMALIZE(alias)
            for match in re.finditer(re.escape(needle), haystack):
                hits.append((match.start(), match.end(), p.id))
    used, found = [], []
    for start, end, pid in sorted(hits, key=lambda h: (-(h[1]-h[0]), h[0])):
        if not any(start < b and end > a for a, b in used):
            used.append((start, end))
            if pid not in found:
                found.append(pid)
    return [BY_ID[pid] for pid in found]


def product(p):
    return dict(product_id=p.id, category_id=p.category, brand=p.brand, model=p.label,
                aliases=list(p.aliases), variants=[dict(variant_id=p.id+'_scope', product_id=p.id,
                label=p.scope, attributes=[])], available_metric_ids=['carry_weight', 'thickness', 'screen_size'])


def fetch(p):
    """Fetch only registered immutable HTTPS destinations; reject redirects and oversized pages."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request(p.url, headers={'User-Agent': 'DigitalSelection/0.2 source-verification', 'Accept-Language': 'zh-CN'})
    with opener.open(request, timeout=18) as response:
        if 'text/html' not in response.headers.get('Content-Type', '').lower():
            raise ValueError('来源不是HTML规格页')
        raw = response.read(3_000_001)
        if len(raw) > 3_000_000:
            raise ValueError('来源超出3MB读取限制')
    return raw


def extract(p, raw):
    html = raw.decode('utf-8', errors='replace')
    if re.search(r'cf-chl-|challenges.cloudflare.com/turnstile|<title>\s*(?:Just a moment|Verify you are human)', html, re.I):
        raise ValueError('来源需要人工验证；未尝试绕过')
    parser = PageText(); parser.feed(html)
    lines = parser.lines()
    text = '\n'.join(lines)
    expected = {'iphone': 'iPhone 16 Pro', 'ipad': 'iPad Pro', 'mac': 'MacBook Air', 'watch': 'Apple Watch Series 10', 'camera': 'ILCE-6700', 'headphones': 'WH-1000XM5'}[p.adapter]
    if expected.lower() not in text.lower():
        raise ValueError('页面未包含预期产品正文')
    facts = []

    def add(metric, pattern, unit, scale=1.0, scope=None):
        hit = re.search(pattern, text, re.I)
        if hit:
            start = text.rfind('\n', 0, hit.start()) + 1
            end = text.find('\n', hit.end())
            excerpt = text[start:end if end >= 0 else len(text)].strip()[:260]
            facts.append(dict(metric_id=metric, value=round(float(hit.group(1))*scale, 6), unit=unit,
                              excerpt=excerpt, scope=scope or p.scope))

    if p.adapter in ('iphone', 'ipad'):
        add('carry_weight', r'重量[：:]\s*([\d.]+)\s*克', 'g')
        add('thickness', r'厚度[：:]\s*([\d.]+)\s*毫米', 'mm')
        add('screen_size', r'([\d.]+)\s*英寸\s*\(对角线\)', 'inch')
    elif p.adapter == 'mac':
        add('carry_weight', r'重量[：:]\s*([\d.]+)\s*千克', 'g', 1000.0)
        add('thickness', r'高度[：:]\s*([\d.]+)\s*厘米', 'mm', 10.0)
        add('screen_size', r'([\d.]+)\s*英寸\s*\(对角线\)', 'inch')
    elif p.adapter == 'watch':
        # Explicit scope, never first arbitrary weight across all sizes/materials.
        add('carry_weight', r'46mm[\s\S]{0,200}?重量\s*\(铝金属；GPS\)[：:]\s*([\d.]+)\s*克', 'g')
        add('thickness', r'46mm[\s\S]{0,90}?厚度[：:]\s*([\d.]+)\s*毫米', 'mm')
    elif p.adapter == 'camera':
        add('carry_weight', r'WEIGHT \(WITH BATTERY AND MEMORY CARD INCLUDED\)\s*[^\n]*?([\d.]+)\s*g\b', 'g')
    else:
        add('carry_weight', r'WEIGHT\s*Approx\.\s*([\d.]+)\s*g\b', 'g')
    if not facts:
        raise ValueError('未找到受支持的规格字段；未生成替代值')
    return dict(product_id=p.id, source_url=p.url, collected_at=now(), sha256=hashlib.sha256(raw).hexdigest(),
                bytes=len(raw), facts=facts, extractor_version='deterministic-specs-0.2.0')
