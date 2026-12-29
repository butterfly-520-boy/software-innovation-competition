"""Public listing quotes; never infer personalised checkout prices."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re


QUOTE_LIFETIME = timedelta(minutes=5)


def fresh_at(collected: datetime, now: datetime) -> bool:
    """Timestamps must be absolute. A future quote is never a current observation."""
    if collected.utcoffset() is None or now.utcoffset() is None:
        return False
    elapsed = now.astimezone(timezone.utc) - collected.astimezone(timezone.utc)
    return timedelta(0) <= elapsed <= QUOTE_LIFETIME


def condition(key, label, value):
    return dict(key=key,label=label,value=dict(kind='text',value=str(value)[:2000]))


def price_configuration(identity, kind):
    """Return the configuration shown on this source, never a guessed option."""
    attrs = identity.attributes
    pieces = []
    if identity.category in ('phone', 'tablet', 'laptop', 'computer') or any(
        field in attrs for field in ('ram_gb', 'storage_gb', 'ram_status', 'storage_status')
    ):
        ram, storage = attrs.get('ram_gb'), attrs.get('storage_gb')
        memory = (f'{ram}GB+' if ram else '') + f'{storage}GB' if storage else '容量未核实'
        pieces.append(memory)
    for key, labels in (
        ('sales_region', {'china': '国行', 'us': '美版', 'japan': '日版', 'hong_kong': '港版'}),
        ('package', {'standard': '标准套装', 'creator': '创作套装', 'vlog': '旅拍套装'}),
        ('bundle', {'lens_kit': '含镜头套装', 'body_only': '单机身'}),
    ):
        if attrs.get(key) in labels:
            pieces.append(labels[attrs[key]])
    return ' · '.join([*pieces, kind])


def price_scope(identity):
    keys = {'ram_gb': '运行内存/GB', 'storage_gb': '机身存储/GB', 'sales_region': '销售版本',
            'model_number': '机型编号', 'package': '套装版本', 'bundle': '购买范围'}
    scope = [condition(key, label, identity.attributes[key]) for key, label in keys.items()
             if key in identity.attributes]
    if identity.category in ('phone', 'tablet', 'laptop', 'computer'):
        scope.append(condition('product_category', '商品品类', identity.category))
    return scope


def extract_quotes(node, url, platform):
    offers=node.get('offers',[])
    offers=[offers] if isinstance(offers,dict) else offers
    if not isinstance(offers,list):return []
    quotes=[];seen=set()
    for offer in offers[:20]:
        if not isinstance(offer,dict) or offer.get('@type','Offer')!='Offer':continue
        try:amount=Decimal(str(offer.get('price')))
        except (InvalidOperation,ValueError):continue
        currency=offer.get('priceCurrency','')
        if not amount.is_finite() or not 0<amount<=Decimal('999999999999.99') or amount.as_tuple().exponent < -2 or not re.fullmatch('[A-Z]{3}',str(currency)):continue
        seller=offer.get('seller');seller=seller.get('name') if isinstance(seller,dict) else seller if isinstance(seller,str) else None
        sku=str(node.get('sku') or '')[:150] or None;offer_sku=str(offer.get('sku') or '')[:150] or None
        end=offer.get('priceValidUntil');end=str(end)[:50] if end else None
        valid=True
        if end:
            try:datetime.fromisoformat(end.replace('Z','+00:00'))
            except ValueError:valid=False
        selection='single_offer' if len(offers)==1 else 'ambiguous_offer'
        if sku and offer_sku and sku!=offer_sku:selection='sku_mismatch'
        if not valid:selection='invalid_validity'
        quote=dict(amount=format(amount,'f'),currency=currency,listing_sku=sku,offer_sku=offer_sku,seller=seller or ('Sony Electronics' if platform=='sony_store' else None),
            availability=str(offer.get('availability'))[:200] if offer.get('availability') else None,valid_until=end,market='US' if platform=='sony_store' else None,
            quote_kind='public_listing',selection=selection,checkout_verified=False)
        fingerprint=json.dumps(quote,sort_keys=True)
        if fingerprint in seen:continue
        seen.add(fingerprint);quote['quote_key']=hashlib.sha256((url+fingerprint).encode()).hexdigest()[:24]
        quotes.append(quote)
    return quotes


def validity(quote, observed_at):
    """Evaluate expiry against the snapshot, not today's date when replaying cached HTML."""
    if quote['selection']!='single_offer':return quote['selection']
    if not quote.get('valid_until'):return 'single_offer'
    end=datetime.fromisoformat(quote['valid_until'].replace('Z','+00:00'))
    if end.tzinfo is None:end=end.replace(tzinfo=timezone.utc)
    # A date-only priceValidUntil includes that calendar day.
    if len(quote['valid_until'])==10:end=end.replace(hour=23,minute=59,second=59,microsecond=999999)
    return 'expired' if end<observed_at else 'single_offer'


def quote_conditions(q):
    return [condition('quote_kind','价格性质','公开网页标价，非个性化到手价'),condition('price_kind','标价类型','公开标价'),condition('listing_sku','页面SKU',q.get('listing_sku') or '来源未提供'),
        condition('seller','销售方',q.get('seller') or '来源未提供'),condition('market','销售市场',q.get('market') or '未核实'),
        condition('availability','库存状态',q.get('availability') or '来源未提供'),condition('price_valid_until','价格有效期',q.get('valid_until') or '来源未提供'),
        condition('checkout_conditions','结算条件','税费、运费、优惠券、会员价和地区补贴未核实；币种不自动换算。')]
