"""Public-source allowlist, canonical identities, and bounded HTTPS transport."""
import gzip
from io import BytesIO
import http.client
import ipaddress
import re
import socket
import ssl
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from .source_types import SourceFailure


# These are source policies, not product registration. Unknown product paths are accepted.
POLICIES = {
    'electronics.sony.com': ('sony_store','retailer'),
    'store.dji.com': ('dji_store','manufacturer'),
    'www.ifixit.com': ('ifixit','media'),
    'www.notebookcheck.net': ('notebookcheck','media'), 'www.cined.com': ('cined','media'),
    'www.chargerlab.com': ('chargerlab','media'),
    'jd.com': ('jd','retailer'), '3.cn': ('jd','retailer'), 'tmall.com': ('tmall','retailer'), 'taobao.com': ('taobao','retailer'),
    'tb.cn': ('taobao','retailer'), 'mi.com': ('xiaomi','manufacturer'),
    'www.oppo.com': ('oppo', 'manufacturer'), 'www.honor.com': ('honor', 'manufacturer'),
    'www.vivo.com.cn': ('vivo', 'manufacturer'), 'm.vivo.com.cn': ('vivo', 'manufacturer'),
    'support.apple.com': ('apple','manufacturer'), 'apple.com': ('apple','manufacturer'),
    'www.apple.com.cn': ('apple','manufacturer'),
    'sony.com': ('sony','manufacturer'), 'sony.co.in': ('sony','manufacturer'),
    'helpguide.sony.net': ('sony','manufacturer'), 'bilibili.com': ('bilibili','media'),
    'b23.tv': ('bilibili','media'), 'socpk.com': ('socpk','media'), 'gsmarena.com': ('gsmarena','media'),
    'soundguys.com': ('soundguys','media'), 'ysjf.com': ('mediastorm','media'),
}


def public_page_bytes(raw):
    limit = 3_000_000
    if raw.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=BytesIO(raw)) as stream:
            raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Public page exceeds the decoded size limit")
    return raw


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
