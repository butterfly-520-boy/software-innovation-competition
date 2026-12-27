"""Fetch the named configuration from a public DJI China store page."""
from http.client import HTTPException
from decimal import Decimal
import re
from urllib.parse import urlsplit

from .identification import identify
from .sources import SourceFailure, parse_source


def discover_dji_store_price(identity, fetch, force=False):
    if identity.brand != "DJI" or identity.category != "camera" or identity.status != "identified":
        return None
    slug = re.sub(r"\s+", "-", identity.model.lower())
    if not re.fullmatch(r"osmo-(?:pocket-\d{1,2}p?|action-\d{1,2}(?:-pro)?)", slug):
        return None
    package = identity.attributes.get("package")
    if package not in (None, "standard", "creator", "vlog"):
        return None
    suffix = {"creator": "-creator-combo", "vlog": "-vlog-combo"}.get(package, "")
    path = f"/cn/product/{slug}{suffix}"
    url = "https://store.dji.com" + path + "?set_region=CN"
    try:
        page = fetch(url, force=force, max_age_seconds=300)
        final = urlsplit(page.url)
        if final.hostname != "store.dji.com" or final.path.rstrip("/") != path:
            return None
        parsed = parse_source(page.url, page.raw)
    except (ValueError, OSError, HTTPException, SourceFailure, KeyError):
        return None

    matched = identify(parsed.title, parsed.brand, source_kind="manufacturer")
    if matched.model_key != identity.model_key or matched.attributes.get("package") != (package or "standard"):
        return None
    if len(parsed.price_quotes) != 1:
        return None
    quote = parsed.price_quotes[0]
    if quote["currency"] != "CNY" or quote["selection"] != "single_offer" or Decimal(quote["amount"]) <= 0:
        return None
    parsed.price_quotes = [dict(quote, market="CN", seller="DJI 大疆官方商城",
        quote_kind="official_store", configuration=f"{parsed.title} · 官网标价")]
    # Store terms belong to this listing and must never become a JD offer.
    parsed.origin = "official_discovery"
    parsed.identity = matched
    parsed.collected_at = page.collected_at
    return parsed
