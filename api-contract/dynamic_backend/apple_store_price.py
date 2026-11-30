"""Public China store quotes from the full-price field of an exact iPhone variant."""
import json
import gzip
from io import BytesIO
import re
from decimal import Decimal, InvalidOperation

from .identification import identify
from .price_data import extract_quotes
from .sources import ParsedSource, SourceFailure


STORE = "https://www.apple.com.cn/shop/buy-iphone/"
PRODUCTS = re.compile(r'"currency"\s*:\s*"CNY"\s*,\s*"area"\s*:\s*"shop"\s*,\s*"category"\s*:\s*"iphone_[a-z0-9_]+"\s*,\s*"products"\s*:\s*', re.I)


def decode_price_page(raw):
    limit = 3_000_000
    if raw.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=BytesIO(raw)) as stream:
            raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Store price page is over the decoded size limit")
    return raw.decode("utf-8")


def full_prices(data, expected, url):
    storage = expected.attributes.get("storage_gb")
    selected = {}
    for hit in PRODUCTS.finditer(data):
        try:
            rows, _ = json.JSONDecoder().raw_decode(data[hit.end():])
        except ValueError:
            continue
        if not isinstance(rows, list):
            continue
        for product in rows[:80]:
            if not isinstance(product, dict):
                continue
            name = product.get("name")
            sku = product.get("partNumber")
            if not isinstance(name, str) or not isinstance(sku, str) or not re.fullmatch(r"[A-Z0-9]{4,12}CH/A", sku):
                continue
            identity = identify(name, brand="Apple")
            capacity = identity.attributes.get("storage_gb")
            if identity.model_key != expected.model_key or not capacity or (storage and storage != capacity):
                continue
            price = product.get("price")
            if not isinstance(price, dict):
                continue
            try:
                price = Decimal(str(price.get("fullPrice")))
            except InvalidOperation:
                continue
            if not price.is_finite() or not 1 <= price <= 100000:
                continue
            options = extract_quotes(
                {"sku": sku, "offers": {"price": str(price), "priceCurrency": "CNY", "seller": "Apple 中国大陆官方商店"}},
                url, "apple")
            if options:
                observation = {**options[0], "market": "CN", "quote_kind": "official_store",
                               "configuration": f"{capacity}GB · 官网公开整机价"}
                selected[(capacity, price)] = observation
    return [observation for _, observation in sorted(selected.items(), key=lambda item: (int(item[0][0]), item[0][1]))][:6]


def discover_store_price(identity, fetch, force=False):
    if identity.brand != "Apple" or identity.category != "phone" or identity.status != "identified":
        return None
    slug = re.sub(r"\s+", "-", identity.model.lower())
    if not re.fullmatch(r"iphone-(?:\d{1,2}(?:e)?(?:-(?:plus|pro(?:-max)?|mini))?|air)", slug):
        return None
    # Apple groups Pro and Pro Max in one shop page; ignore SKUs from sibling models.
    url = STORE + slug.removesuffix("-max")
    try:
        page = fetch(url, force=force, max_age_seconds=300)
        quotes = full_prices(decode_price_page(page.raw), identity, url)
    except (ValueError, OSError, EOFError, SourceFailure, KeyError):
        return None
    if not quotes:
        return None
    parsed = ParsedSource(url, "apple", "manufacturer", "parsed", "读取 Apple 中国大陆官网的对应配置整机价格。",
                          title=identity.model + " · Apple 中国大陆官方商店", brand="Apple", category="phone",
                          raw=page.raw, collected_at=page.collected_at, origin="official_discovery")
    # The quote is a model-reference store option, not an assertion about the JD SKU.
    parsed.identity = identify(identity.model, brand="Apple", source_kind="manufacturer")
    parsed.identity.scope = "model"
    parsed.price_quotes = quotes
    return parsed
