"""Read the stated RAM for an exact iPhone model from iFixit's public device specifications."""
from http.client import HTTPException
import json
import re
from urllib.parse import urlsplit

from .identification import identify
from .sources import Fact, ParsedSource, SourceFailure, public_page_bytes


def iphone_ram_reference(identity, fetch, force=False):
    if identity.brand != "Apple" or identity.category != "phone" or identity.status != "identified":
        return None
    slug = identity.model.replace(" ", "_")
    if not re.fullmatch(r"iPhone_(?:\d{1,2}e?(?:_(?:Pro(?:_Max)?|Mini|Plus))?|Air)", slug):
        return None
    path = "/api/2.0/wikis/CATEGORY/" + slug
    url = "https://www.ifixit.com" + path
    try:
        page = fetch(url, force=force)
        if urlsplit(page.url).hostname != "www.ifixit.com" or urlsplit(page.url).path != path:
            return None
        data = json.loads(public_page_bytes(page.raw))
    except (ValueError, OSError, EOFError, KeyError, HTTPException, SourceFailure):
        return None
    if not isinstance(data, dict) or data.get("namespace") != "CATEGORY":
        return None
    heading = data.get("title")
    contents = data.get("contents_raw")
    if not isinstance(heading, str) or not isinstance(contents, str):
        return None
    exact = identify(heading, brand="Apple", source_kind="manufacturer")
    if exact.model_key != identity.model_key:
        return None
    lines = re.findall(r"^[* \t]*RAM[* \t]*:[ \t]*(\d{1,2})[ \t]*GB\b([^\n]*)$", contents, flags=re.M | re.I)
    values = {int(size) for size, trailing in lines if not re.search(r"\d+\s*GB|[/–]", trailing, re.I) and 0 < int(size) <= 64}
    if len(values) != 1 or len(lines) != 1:
        return None
    size, = values
    condition = dict(key="configuration_scope",label="适用范围",
        value=dict(kind="text",value="iFixit 机型资料；运行内存参考。"))
    parsed = ParsedSource(page.url,"ifixit","media","parsed","取得 iFixit 机型资料中的运行内存。",
        title=identity.model,brand="Apple",category="phone",raw=page.raw,collected_at=page.collected_at,
        origin="media_discovery",facts=[Fact("ram_gb","运行内存",dict(kind="text",value=str(size)),
            "RAM: "+lines[0][0]+" GB"+lines[0][1], [condition])])
    parsed.identity = identify(identity.model, brand="Apple", source_kind="manufacturer")
    return parsed
