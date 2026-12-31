"""Deterministic identity baseline. Product family rules, not a product catalogue."""
from dataclasses import dataclass,field,asdict
import re,unicodedata
from .product_families import family_matches, is_accessory, model_text, extra_phone_matches

VERSION='identity-rules-1.6.0'
BRANDS={'sony':('Sony',('sony','索尼')),'apple':('Apple',('apple','苹果','iphone','ipad','macbook','airpods')),
        'xiaomi':('Xiaomi',('xiaomi','小米','redmi','红米')),'samsung':('Samsung',('samsung','三星','galaxy')),
        'canon':('Canon',('canon','佳能')),'nikon':('Nikon',('nikon','尼康')),'huawei':('Huawei',('huawei','华为')),
        'lenovo':('Lenovo',('lenovo','联想','小新','拯救者','thinkbook','thinkpad','来酷','lecoo')),
        'asus':('ASUS',('asus','华硕','天选','灵耀','无畏')),'dell':('Dell',('dell','戴尔')),
        'mechrevo':('机械革命',('机械革命','mechrevo')), 'machenike':('机械师',('机械师','machenike')),
        'acer':('Acer',('acer','宏碁')), 'eben':('E人E本',('e人e本',)),
        'iflytek':('科大讯飞',('科大讯飞','讯飞','iflytek')),
        'baseus':('倍思',('倍思','baseus')), 'jbl':('JBL',('jbl',)),
        'edifier':('漫步者',('漫步者','edifier')), 'sanag':('SANAG',('塞那','sanag')),
        'weilide':('唯立德',('唯立德',)), 'insta360':('Insta360',('insta360','影石')),
        'iqoo':('iQOO',('iqoo',)), 'realme':('realme',('realme','真我')),
        'redmagic':('REDMAGIC',('红魔','redmagic')), 'nubia':('nubia',('努比亚','nubia')),
        'dji':('DJI',('dji','大疆','osmo')),
        'honor':('Honor',('honor','荣耀')),'oppo':('OPPO',('oppo',)),
        'vivo':('vivo',('vivo',)),'oneplus':('OnePlus',('oneplus','一加')),
        'google':('Google',('google','pixel','谷歌'))}

# The model family and suffix must occur together in the input. Never resolve an
# unsupported suffix to the cheaper base model, or use a list of pre-seeded SKUs.
PHONE_FAMILIES = {
    'samsung': (r'Samsung|三星', r'(?:Galaxy\s*)?([SA]\s*\d{2})', 'Galaxy ', r'Ultra|Edge|FE|Plus|\+'),
    'huawei': (r'Huawei|华为', r'((?:Mate\s*X?|Pura|Nova|P|畅享)\s*\d{1,3})', '', r'Pro\s*(?:Max|\+)|Pro|Ultra|Plus|RS'),
    'honor': (r'Honor|荣耀', r'(Magic\s*\d{1,2}|\d{3}|Win|GT)', 'Honor ', r'Pro|Ultimate|至臻版|RT'),
    'oppo': (r'OPPO', r'((?:Find\s*X|Reno)\s*\d{1,2}s?)', 'OPPO ', r'Ultra|Pro\s*\+|Pro|Plus'),
    'vivo': (r'vivo', r'([XS]\s*\d{2,3}s?)', 'vivo ', r'Pro\s*mini|Pro|Ultra|Plus'),
    'oneplus': (r'OnePlus|一加', r'((?:Ace\s*)?\d{1,2})', 'OnePlus ', r'Pro|Ultra|[TRs]|至尊版'),
    'iqoo': (r'iQOO', r'((?:Neo|Z)?\s*\d{1,2})', 'iQOO ', r'Pro\s*\+|Pro|Turbo\s*\+|Turbo|Ultra|[Ts]'),
    'realme': (r'realme|真我', r'((?:GT|Neo)\s*\d{1,2})', 'realme ', r'Pro\s*\+|Pro|Ultra'),
    'redmagic': (r'红魔|RedMagic', r'(\d{1,2}s?)', 'REDMAGIC ', r'Pro\s*\+|Pro|Ultra'),
    'nubia': (r'努比亚|nubia', r'(Z\s*\d{1,2})', 'nubia ', r'Ultra|Pro'),
    'google': (r'Google|谷歌', r'(?:Pixel\s*)?(\d{1,2})', 'Pixel ', r'Pro\s*(?:XL|Fold)|Pro|XL|a'),
}


def phone_models(brand, text):
    prefix, family, label, variants = PHONE_FAMILIES[brand]
    if not re.search(rf'(?<![a-z])(?:{prefix})', text, re.I):
        text = BRANDS[brand][0] + ' ' + text
    if brand == 'huawei':
        text = re.sub(r'(Mate\s*X\d+)\s*典藏版',r'\1 Collector',text,flags=re.I)
        variants += r'|Collector'
    pattern = (rf'(?<![a-z])(?:{prefix})\s*{family}\s*({variants})?'
               rf'(?![a-z0-9+]|\s*[/／]?\s*(?:版|至尊|典藏|尊享|至臻版|青春版|Ultra|Pro|Plus|Max|mini|Edge|FE\b|Fold|Flip|Lite|SE\b|Turbo|RT\b|RSR?|Air\b))')
    for hit in re.finditer(pattern, text, re.I):
        base = re.sub(r'\s+', '', hit[1]).upper()
        base = re.sub(r'^(MATE|PURA|NOVA|MAGIC|FIND)', lambda m: m[0].title() + ' ', base)
        base = re.sub(r'^(ACE|NEO|RENO)', lambda m: m[0].title() + ' ', base)
        suffix = re.sub(r'\s+', ' ', hit[2] or '').title()
        suffix = {'+':'Plus', 'Pro +':'Pro+', 'Fe':'FE', 'Rs':'RS', 'Pro Xl':'Pro XL', 'Proxl':'Pro XL',
                  'Profold':'Pro Fold','Promini':'Pro Mini','Promax':'Pro Max','Rt':'RT',
                  'Collector':'典藏版','Turbo +':'Turbo+'}.get(suffix, suffix)
        yield label + base + (suffix if len(suffix)==1 else ' '+suffix if suffix else '')


@dataclass
class Identity:
    brand: str|None=None
    model_key: str|None=None
    model: str|None=None
    category: str|None=None
    attributes: dict=field(default_factory=dict)
    status: str='unresolved'
    reasons: list[str]=field(default_factory=list)
    scope: str='listing'
    version: str=VERSION
    def wire(self): return asdict(self)


def key(text): return re.sub(r'[^a-z0-9]','',unicodedata.normalize('NFKC',text).lower())

CAPACITY_FIELDS = {"ram_gb": "运行内存", "storage_gb": "机身存储"}
RAM_LABEL = r"运行内存|运存|\bRAM\b"
STORAGE_LABEL = r"机身存储(?:容量)?|存储(?:空间|容量)?|内置存储|\bROM\b"
CAPACITY = r"(?<!\d)(\d{1,4})\s*(TB|GB|G|T)(?![A-Za-z])"


def capacity_gb(amount, unit):
    return int(amount) * (1024 if unit.upper() in ("TB", "T") else 1)


def capacity_attributes(title):
    text = unicodedata.normalize("NFKC", title or "")
    text = re.sub(r"(?:一加|OnePlus|小米|Xiaomi|iQOO)\s*(?:Ace\s*)?\d{1,2}T(?![a-z])", "", text, flags=re.I)
    text = re.sub(r"(?<!\d)(\d{2,4})\s*/\s*(\d{2,4})\s*(GB|G)(?![a-z])", r"\1\3/\2\3", text, flags=re.I)
    # Chip suffixes like Snapdragon 780G are not storage capacity.
    text = re.sub(r"(?:高通(?:骁龙)?|骁龙|Snapdragon)\s*\d{3,4}\s*G(?:\s*\+)?(?![a-z\d])", " ", text, flags=re.I)
    # Remove labelled virtual memory first. A suffix matcher could otherwise
    # swallow the preceding real 256GB in "8+256GB 扩展内存 8GB".
    text = re.sub(r"(?:虚拟|扩展)\s*(?:运行内存|内存|RAM)?\s*[:：]?\s*\d+\s*(?:GB|G)", " ", text, flags=re.I)
    text = re.sub(r"\d+\s*(?:GB|G)\s*(?:虚拟内存|内存扩展|扩展内存)", " ", text, flags=re.I)
    # Data plans, free cloud subscriptions and bundled memory cards are not ROM.
    text = re.sub(rf"(?:云空间|云存储|网盘|流量|存储卡|内存卡)\s*[:：]?\s*{CAPACITY}|"
                  rf"{CAPACITY}\s*(?:云空间|云存储|网盘|流量|存储卡|内存卡)", "", text, flags=re.I)
    ram, disk = set(), set()
    for label, values in ((RAM_LABEL, ram), (STORAGE_LABEL, disk)):
        suffix = list(re.finditer(rf"{CAPACITY}\s*(?:{label})", text, re.I))
        values.update(capacity_gb(*match.groups()) for match in suffix)
        values.update(capacity_gb(*match.groups()) for match in re.finditer(rf"(?:{label})\s*[:：]?\s*{CAPACITY}", text, re.I)
                      if not any(prior.start() < match.start() < prior.end() for prior in suffix))
    for match in re.finditer(r"(?<![a-z\d])(\d{1,2})\s*(?:GB|G)?\s*\+\s*" + CAPACITY, text, re.I):
        left, amount, unit = match.groups()
        right = capacity_gb(amount, unit)
        if 1 <= int(left) <= 64 and right >= 64 and int(left) < right and not re.match(r"5\s*G\s*\+", match[0], re.I):
            ram.add(int(left))
            disk.add(right)
    disk.update(value for m in re.finditer(CAPACITY, text, re.I)
                if (value := capacity_gb(*m.groups())) >= 64 and value not in ram)
    attrs = {}
    for field, values, maximum in (("ram_gb", ram, 64), ("storage_gb", disk, 16384)):
        status = field.replace("_gb", "_status")
        if len(values) > 1:
            attrs[status] = "ambiguous"
        elif values and 0 < (value := next(iter(values))) <= maximum:
            attrs[field] = str(value)
    return attrs


def listing_identity(parsed):
    """Reconcile structured properties and the title before any SKU lookup."""
    identity = identify(parsed.title, parsed.brand, parsed.category, parsed.model_hint, parsed.source_kind)
    if parsed.source_kind not in ('manufacturer', 'retailer'):
        return identity
    for field, label in CAPACITY_FIELDS.items():
        status = field.replace('_gb', '_status')
        values = {fact.value['value'] for fact in parsed.facts if fact.key == field and fact.value['kind'] == 'text'}
        if not values:
            continue
        if field in identity.attributes:
            values.add(identity.attributes[field])
        if len(values) == 1 and identity.attributes.get(status) != 'ambiguous':
            identity.attributes[field] = next(iter(values))
        else:
            identity.attributes.pop(field, None)
            identity.attributes[status] = 'ambiguous'
            identity.reasons.append(label + '存在多个规格，需核对所选配置。')
    return identity


def display_label(identity,fallback):
    parts=[identity.model or fallback]
    attrs=identity.attributes
    if attrs.get('storage_gb'):
        memory = (attrs['ram_gb']+'GB+') if attrs.get('ram_gb') else ''
        parts.append(memory+attrs['storage_gb']+'GB')
    if identity.category=="watch":
        if re.fullmatch(r"[3-5]\d",attrs.get("case_size_mm","")):parts.append(attrs["case_size_mm"]+"mm")
        if attrs.get("connectivity") in {"gps","cellular"}:parts.append("GPS" if attrs["connectivity"]=="gps" else "GPS + 蜂窝")
    if attrs.get('sales_region'):parts.append({'china':'国行','hong_kong':'港版','us':'美版','japan':'日版'}.get(attrs['sales_region'],attrs['sales_region']))
    if attrs.get('bundle') in ('body_only','lens_kit'):
        parts.append('机身参考' if identity.scope=='model' else '单机身' if attrs['bundle']=='body_only' else '含镜头套装')
    return ' · '.join(parts)[:300]


def identify(title,brand=None,category=None,model_hint=None,source_kind='retailer'):
    text=unicodedata.normalize('NFKC',title or '').replace('α','A').replace('Α','A')
    text=re.sub(r'(Apple)(?=iPhone)',r'\1 ',text,flags=re.I)
    text=re.sub(r'苹果\s*(?=\d{1,2}\s*(?:Pro|Plus|Mini|e|手机|$))','苹果 iPhone ',text,flags=re.I)
    text=re.sub(r'(Sony)(?=A\d)',r'\1 ',text,flags=re.I)
    explicit=unicodedata.normalize('NFKC',brand or '').lower()
    result=Identity(category=category,scope='model' if source_kind=='manufacturer' else 'listing')
    if is_accessory(text) or (re.search(r'\bApple\s+Watch\b',text,re.I) and re.search(
            r'(?:替换|适用|快拆|硅胶|编织).{0,4}表带|保护壳|保护膜|充电线|充电底座|\b(?:replacement\s+band|strap\s+for|case\s+for)\b',text,re.I)):
        result.category='accessory';result.reasons=['标题描述配件，不能按其适用机型当成整机。'];return result
    text = model_text(text)
    # The OEM often appears twice in bilingual JD listings.
    text = re.sub(r'(华为|小米|荣耀|一加|真我|三星|联想)\s*\((?:HUAWEI|MI|HONOR|OnePlus|realme|Samsung|Lenovo)\)',
                  r'\1 ', text, flags=re.I)
    text = re.sub(r'(?i)\bvivo\s*(?=iQOO)', '', text)
    text = re.sub(r'(?i)\bOPPO\s*(?=一加|OnePlus)', '', text)
    if explicit == "vivo" and re.search("iqoo", text, re.I):
        explicit = "iqoo"
    if explicit == "oppo" and re.search("一加|oneplus", text, re.I):
        explicit = "oneplus"
    candidates=[b for b,(label,aliases) in BRANDS.items() if any(a in explicit for a in aliases)] if explicit else []
    if not candidates: candidates=[b for b,(label,aliases) in BRANDS.items() if any(a in text.lower() for a in aliases)]
    if len(set(candidates))!=1:
        result.reasons=['品牌缺失或出现多个品牌，未自动匹配官网。'];return result
    brand_key=candidates[0];result.brand=BRANDS[brand_key][0]
    if brand_key=='apple':
        # Never collapse a selector that contains multiple diagonals or watch sizes to its first item.
        if re.search(r'(?:iPad|MacBook|Apple\s+Watch)',text,re.I) and re.search(
                r'(?<!\d)(?:\d{1,2}(?:\.\d+)?\s*(?:英寸|inch(?:es)?|mm|毫米)?)\s*[/、]\s*\d{1,2}(?:\.\d+)?\s*(?:英寸|inch(?:es)?|mm|毫米)',text,re.I):
            result.status='ambiguous';result.reasons=['同一标题列出多个屏幕或表壳尺寸。'];return result
        # Apple support moves the diagonal before iPad in Chinese, and places Mac size/chip in parentheses.
        text=re.sub(r'(\d{1,2}(?:\.\d+)?)\s*(?:英寸|-inch)\s*(iPad(?:\s+(?:Air|Pro|mini))?)\s*\(\s*([MA]\d{1,2})\s*\)',r'\2 \1 英寸 \3',text,flags=re.I)
        text=re.sub(r'(MacBook\s+(?:Air|Pro))\s*\(\s*(\d{2}(?:\.\d+)?)\s*(?:英寸|-inch)\s*[,，]\s*(M\d+)',r'\1 \2 英寸 \3',text,flags=re.I)
    models={code:(name,cat) for code,name,cat in family_matches(brand_key,text)}
    models.update({code:(name,cat) for code,name,cat in extra_phone_matches(brand_key,text)})
    # Do not confuse an alias such as ILCE-7M4/A7M4 or a regulatory ID
    # pair A1234/A2345 with a list of selectable product generations.
    if re.search(r'(?:\d|Pro|Ultra|Max)\s*/\s*(?:Pro|Ultra|Max|Plus|Mini|Lite|SE\b|Air\b|[a-z]*\d{1,3}(?![a-z0-9]|\s*[gt]b?(?![a-z])))',text,re.I):
        result.status='ambiguous';result.reasons=['标题可能包含多个型号，需确认所选机型。'];return result
    if brand_key=='apple':
        if re.search(r'\biPhone\s+Air\b',text,re.I):models['iphoneair']=('iPhone Air','phone')
        if re.search(r'iPhone\s*\d+\s*Pro\s*[/／]\s*(?:Pro\s*)?Max',text,re.I):
            result.status='ambiguous';result.reasons=['标题同时描述Pro和Pro Max，需确认所选机型。'];return result
        for m in re.finditer(r'(?<![A-Za-z0-9])iPhone\s*(\d{1,2})(e|\s*(?:Pro\s*Max|Pro|Plus|mini))?'
                             r'(?=\d+\s*(?:GB|TB|G|T)(?![A-Za-z])|[^A-Za-z0-9+]|$)'
                             r'(?!\s*(?:Pro|Plus|Max|mini|Ultra|Lite|Air|SE\b|Fold|青春版|典藏版))',text,re.I):
            suffix=re.sub(r'\s+',' ',(m.group(2) or '').strip()).title()
            name='iPhone '+m.group(1)+((' '+suffix) if suffix and suffix.lower()!='e' else suffix.lower())
            models[key(name)]=(name,'phone')
        for m in re.finditer(r'\bApple\s+Watch\s+(Series\s+\d{1,2}|Ultra\s+\d{1,2})(?![a-z0-9]|\s*(?:Pro|Max|Plus|SE)\b)',text,re.I):
            name='Apple Watch '+re.sub(r'\s+',' ',m[1]).title(); models[key(name)]=(name,'watch')
        # Other families require their generation/chip/size; no guessing missing generation.
        for m in re.finditer(r'\b(MacBook\s+(?:Air|Pro))\s*(\d{2}(?:\.\d)?)\s*(?:英寸|inch)?\s*[,，(（]?\s*(M\d+(?:\s+(?:Pro|Max|Ultra))?)',text,re.I):
            name=re.sub(r'\s+',' ',m.group(1))+' '+m.group(2)+' '+m.group(3).upper();models[key(name)]=(name,'laptop')
    elif brand_key=='xiaomi':
        normalized=re.sub(r'红米','Redmi ',text,flags=re.I)
        normalized=re.sub(r'小米','Xiaomi ',normalized,flags=re.I)
        if not re.search(r'\b(?:Redmi|Xiaomi)',normalized,re.I):
            normalized=('Redmi ' if any(a in explicit for a in ('redmi','红米')) else 'Xiaomi ')+normalized
        for found in re.finditer(r'(?<![a-z])(Redmi|Xiaomi)\s*((?:(?:K|Note|Turbo)\s*)?\d{1,3}(?:[st](?!b))?)(\s*(?:Pro\s*Max|Pro\s*\+|Pro|Plus|Ultra|Max|至尊版))?(?=\d+\s*(?:GB|G)|[^A-Za-z0-9+]|$)(?!\s*(?:Pro|Ultra|Max|Lite|典藏|青春版|至尊版))',normalized,re.I):
            family=re.sub(r'\s+',' ',found.group(1)+' '+found.group(2)).strip()
            suffix=re.sub(r'\s+',' ',(found.group(3) or '').strip())
            suffix='Ultra' if suffix=='至尊版' else suffix.title()
            name=family+(' '+suffix if suffix else '')
            models[key(name.replace('+', 'Plus'))]=(name,'phone')
    elif brand_key in PHONE_FAMILIES:
        for name in phone_models(brand_key, text):
            code = key(name.replace('+', 'Plus').replace('至尊版', 'Ultra').replace('典藏版', 'Collector')
                           .replace('至臻版','Ultimate').replace('畅享', 'Enjoy'))
            models[code]=(name,'phone')
    elif brand_key=='canon':
        for found in re.finditer(r'(?<![A-Za-z0-9])EOS\s*R\s*(\d{1,2})(?:\s*(C|Mark\s+[IVX]+))?(?![A-Za-z0-9])',text,re.I):
            name='EOS R'+found.group(1)+(' '+found.group(2).upper() if found.group(2) else '')
            models[key(name)]=(name,'camera')
    elif brand_key=='dji':
        if re.search(r'仅配件|保护套|收纳包|转接件|贴膜|\bND\s*滤镜|收纳盒|替换镜头',text,re.I):
            result.category='accessory';result.reasons=['标题含配件范围，未自动绑定整机报价。'];return result
        for m in re.finditer(r'(?<![A-Za-z0-9])Osmo\s*(Pocket\s*\d{1,2}P?|Action\s*\d{1,2}(?:\s*Pro)?)(?![A-Za-z0-9])',text,re.I):
            name='Osmo '+re.sub(r'(?i)(Pocket|Action)\s*(\d+)',lambda g: g[1].title()+' '+g[2],m[1])
            name=re.sub(r'(?i)(\d)p\b',r'\1P',name)
            name=re.sub(r'(?i)\s*pro$', ' Pro', name)
            models[key(name)]=(name,'camera')
        packages = [value for pattern,value in [
            (r'标准(?:套装|版本|版)|standard\s*combo','standard'),
            (r'全能套装|创作套装|creator\s*combo','creator'),
            (r'旅拍套装|Vlog\s*(?:套装|combo)','vlog'),
        ] if re.search(pattern,text,re.I)]
        if packages:
            result.attributes['package'] = packages[0] if len(packages)==1 else 'ambiguous'
    elif brand_key=='sony':
        for m in re.finditer(r'(?<![A-Za-z0-9])(ILCE)[-\s]?(\d+[A-Z]?)(?:M(\d+))?([KL])?(?![A-Z0-9])',text,re.I):
            name='ILCE-'+m.group(2).upper()+('M'+m.group(3) if m.group(3) else '')
            models[key(name)]=(name,'camera')
            if m.group(4):result.attributes['bundle']='lens_kit'
        for m in re.finditer(r'(?<![A-Za-z0-9])(W[HF])[-\s]?(\d+)[-\s]?XM(\d+)(?![A-Za-z0-9])',text,re.I):
            name=m.group(1).upper()+'-'+m.group(2)+'XM'+m.group(3);models[key(name)]=(name,'headphones')
        for m in re.finditer(r'(?<![A-Za-z0-9])A\s*(\d+)([RS])?\s*M(\d+)(?![A-Za-z0-9])',text,re.I):
            name='ILCE-'+m.group(1)+(m.group(2) or '').upper()+'M'+m.group(3);models[key(name)]=(name,'camera')
        for m in re.finditer(r'(?<![a-z0-9])(?:A\s*|Alpha\s+)(6\d{3})(?:\s*(?:镜头套装|套机))?(?![a-z0-9]|\s*(?:ii\b|iii\b|iv\b|mark\b|pro\b))',text,re.I):
            name='ILCE-'+m[1];models[key(name)]=(name,'camera')
        # Roman marketing generations are converted algorithmically, not looked up per SKU.
        for m in re.finditer(r'(?<![A-Za-z0-9])(?:Alpha\s*|A)(\d+)([RS])?\s*(VIII|VII|VI|IV|III|II|V|I)(?![A-Za-z0-9])',text,re.I):
            roman=m.group(3).upper();numbers={'I':1,'V':5,'X':10};value=sum(-numbers[c] if i+1<len(roman) and numbers[c]<numbers[roman[i+1]] else numbers[c] for i,c in enumerate(roman))
            name='ILCE-'+m.group(1)+(m.group(2) or '').upper()+('M'+str(value) if value>1 else '');models[key(name)]=(name,'camera')
    if model_hint and not models and not re.search(r'典藏|尊享|至尊|版|Lite|Ultra|Pro\s*Max|[\d]\s*/\s*\d', text, re.I):
        name=str(model_hint).strip()
        if re.search(r'[A-Za-z]',name) and re.search(r'\d',name): models[key(name)]=(name[:150],category or 'unclassified')
    if len(models)!=1:
        if not models and category in ('phone','tablet','laptop','computer'):
            result.attributes.update(capacity_attributes(text))
        result.status='ambiguous' if len(models)>1 else 'unresolved';result.reasons=['发现多个型号，需确认分析对象。' if models else '型号信息不足，未按相似标题匹配。'];return result
    model_key,(model,cat)=next(iter(models.items()));result.model_key=brand_key+':'+model_key;result.model=model;result.category=cat;result.status='identified'
    if cat in ('phone','tablet','laptop') or (cat=='camera' and brand_key=='dji' and 'Nano' in model):
        model_numbers={m.group(1).upper() for m in re.finditer(r'(?<![A-Za-z0-9])(A\d{4})(?![A-Za-z0-9])',text,re.I)}
        if len(model_numbers)==1:result.attributes['model_number']=next(iter(model_numbers))
        elif model_numbers:result.attributes['model_number_status']='ambiguous'
        # Catalogue rows may contain just "13T" with a separate OnePlus label.
        capacity_text = result.brand+' '+text if brand_key in ('oneplus', 'xiaomi','iqoo') else text
        result.attributes.update(capacity_attributes(capacity_text))
        if cat == "laptop" and "ram_gb" not in result.attributes and "ram_status" not in result.attributes:
            # Notebook listings also use "16G 1T". Ignore graphics memory and CPU model suffixes.
            pairs = set(re.findall(r"(?<![a-z\d.])(\d{1,2})\s*GB?\s+(\d{1,4})\s*(TB?|GB?)(?![a-z])",
                                   capacity_text, re.I))
            sizes = {int(ram) for ram, disk, unit in pairs if 5 < int(ram) <= 64
                     and str(capacity_gb(disk,unit)) == result.attributes.get("storage_gb")}
            if len(sizes) == 1:
                result.attributes["ram_gb"] = str(sizes.pop())
            elif len(sizes) > 1:
                result.attributes["ram_status"] = "ambiguous"
        if any(result.attributes.get(field) == 'ambiguous' for field in ('ram_status','storage_status')):
            result.reasons.append('标题含多个内存或存储规格，未自动选择。')
    regions=[v for pattern,v in [(r'国行|中国大陆版','china'),(r'港版','hong_kong'),(r'美版','us'),(r'日版','japan')] if re.search(pattern,text)]
    if len(regions)==1:result.attributes['sales_region']=regions[0]
    elif len(regions)>1:result.attributes['region_status']='ambiguous'
    if cat=='watch':
        sizes=set(re.findall(r'(?<!\d)([3-5]\d)\s*(?:mm|毫米)',text,re.I))
        if len(sizes)==1:result.attributes['case_size_mm']=next(iter(sizes))
        elif sizes:result.attributes['case_size_mm']='ambiguous'
        if re.search(r'蜂窝|Cellular|LTE',text,re.I):result.attributes['connectivity']='cellular'
        elif re.search(r'\bGPS\b',text,re.I):result.attributes['connectivity']='gps'
    if cat=='camera' and brand_key!='dji':
        body=bool(re.search(r'单机身|单机\b|body\s*only',text,re.I));kit=bool(re.search(r'套机|套装|含镜头|搭配\s*\d+-\d+|\+\s*(?:FE|RF|E|Z)\s*\d',text,re.I))
        if body and kit:result.attributes['bundle']='ambiguous'
        elif kit:result.attributes['bundle']='lens_kit'
        elif body or source_kind=='manufacturer':result.attributes['bundle']='body_only'
    return result


def match_identity(target,source):
    if target.status!='identified' or source.status!='identified':return 'ambiguous',['型号尚未唯一识别。']
    if target.model_key!=source.model_key:return 'rejected',['品牌或规范型号不一致。']
    conflicts=[k for k in ('storage_gb','ram_gb','sales_region','model_number','package','case_size_mm','connectivity') if k in target.attributes and k in source.attributes and target.attributes[k]!=source.attributes[k]]
    if conflicts:return 'rejected',['配置冲突：'+','.join(conflicts)]
    if any(v=='ambiguous' for v in target.attributes.values()):return 'ambiguous',['目标配置尚有歧义。']
    if any(v=='ambiguous' for v in source.attributes.values()):return 'ambiguous',['来源配置尚有歧义。']
    if source.scope=='listing' and target.attributes and target.attributes==source.attributes:return 'exact_variant',['型号及已识别配置一致；未识别维度和到手价不在此结论内。']
    reasons=['规范型号一致；未确认的容量、地区或套装不能视为已核实。']
    if target.attributes.get('bundle')=='lens_kit' and source.attributes.get('bundle')=='body_only':reasons.append('官网仅机身信息，不代表所选镜头套装。')
    return 'model_reference',reasons


def metric_applicable(target,fact):
    if target.attributes.get('bundle') in ('lens_kit','ambiguous') and fact.key in ('carry_weight','width','height','depth','thickness'):
        return False,'仅有机身规格，不能当作套装总量。'
    return True,''
