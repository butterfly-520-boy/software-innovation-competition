"""Deterministic identity baseline. Product family rules, not a product catalogue."""
from dataclasses import dataclass,field,asdict
import re,unicodedata

VERSION='identity-rules-1.1.0'
BRANDS={'sony':('Sony',('sony','索尼')),'apple':('Apple',('apple','苹果','iphone','ipad','macbook','airpods')),
        'xiaomi':('Xiaomi',('xiaomi','小米','redmi','红米')),'samsung':('Samsung',('samsung','三星')),
        'canon':('Canon',('canon','佳能')),'nikon':('Nikon',('nikon','尼康')),'huawei':('Huawei',('huawei','华为')),
        'lenovo':('Lenovo',('lenovo','联想')),'asus':('ASUS',('asus','华硕')),'dell':('Dell',('dell','戴尔'))}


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


def display_label(identity,fallback):
    parts=[identity.model or fallback]
    attrs=identity.attributes
    if attrs.get('storage_gb'):parts.append(attrs['storage_gb']+'GB')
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
    candidates=[b for b,(label,aliases) in BRANDS.items() if any(a in explicit for a in aliases)] if explicit else []
    if not candidates: candidates=[b for b,(label,aliases) in BRANDS.items() if any(a in text.lower() for a in aliases)]
    result=Identity(category=category,scope='model' if source_kind=='manufacturer' else 'listing')
    if len(set(candidates))!=1:
        result.reasons=['品牌缺失或出现多个品牌，未自动匹配官网。'];return result
    brand_key=candidates[0];result.brand=BRANDS[brand_key][0]
    if re.search(r'手机壳|保护壳|贴膜|替换耳垫|屏幕总成|适用.+(?:保护套|外壳)',text):
        result.category='accessory';result.reasons=['标题描述配件，不能按其适用机型当成整机。'];return result
    models={}
    if brand_key=='apple':
        if re.search(r'\biPhone\s+Air\b',text,re.I):models['iphoneair']=('iPhone Air','phone')
        if re.search(r'iPhone\s*\d+\s*Pro\s*[/／]\s*(?:Pro\s*)?Max',text,re.I):
            result.status='ambiguous';result.reasons=['标题同时描述Pro和Pro Max，需确认所选机型。'];return result
        for m in re.finditer(r'(?<![A-Za-z0-9])iPhone\s*(\d{1,2})(e|\s*(?:Pro\s*Max|Pro|Plus|mini))?(?=\d+\s*(?:GB|TB|G|T)(?![A-Za-z])|[^A-Za-z0-9]|$)',text,re.I):
            suffix=re.sub(r'\s+',' ',(m.group(2) or '').strip()).title()
            name='iPhone '+m.group(1)+((' '+suffix) if suffix and suffix.lower()!='e' else suffix.lower())
            models[key(name)]=(name,'phone')
        # Other families require their generation/chip/size; no guessing missing generation.
        for m in re.finditer(r'\b(MacBook\s+(?:Air|Pro))\s*(\d{2}(?:\.\d)?)\s*(?:英寸|inch)?\s*[,，(（]?\s*(M\d+(?:\s+(?:Pro|Max|Ultra))?)',text,re.I):
            name=re.sub(r'\s+',' ',m.group(1))+' '+m.group(2)+' '+m.group(3).upper();models[key(name)]=(name,'laptop')
    elif brand_key=='xiaomi':
        normalized=re.sub(r'红米','Redmi ',text,flags=re.I)
        normalized=re.sub(r'小米','Xiaomi ',normalized,flags=re.I)
        if not re.search(r'\b(?:Redmi|Xiaomi)',normalized,re.I):
            normalized=('Redmi ' if any(a in explicit for a in ('redmi','红米')) else 'Xiaomi ')+normalized
        for found in re.finditer(r'\b(Redmi|Xiaomi)\s*((?:(?:K|Note|Turbo)\s*)?\d{1,3})(\s*(?:Pro\s*Max|Pro\s*\+|Pro|Plus|Ultra|Max|至尊版))?(?=\d+\s*(?:GB|G)|[^A-Za-z0-9]|$)',normalized,re.I):
            family=re.sub(r'\s+',' ',found.group(1)+' '+found.group(2)).strip()
            suffix=re.sub(r'\s+',' ',(found.group(3) or '').strip())
            suffix='Ultra' if suffix=='至尊版' else suffix.title()
            name=family+(' '+suffix if suffix else '')
            models[key(name)]=(name,'phone')
    elif brand_key=='canon':
        for found in re.finditer(r'(?<![A-Za-z0-9])EOS\s*R\s*(\d{1,2})(?:\s*(C|Mark\s+[IVX]+))?(?![A-Za-z0-9])',text,re.I):
            name='EOS R'+found.group(1)+(' '+found.group(2).upper() if found.group(2) else '')
            models[key(name)]=(name,'camera')
    elif brand_key=='sony':
        for m in re.finditer(r'(?<![A-Za-z0-9])(ILCE)[-\s]?(\d+[A-Z]?)(?:M(\d+))?([KL])?(?![A-Z0-9])',text,re.I):
            name='ILCE-'+m.group(2).upper()+('M'+m.group(3) if m.group(3) else '')
            models[key(name)]=(name,'camera')
            if m.group(4):result.attributes['bundle']='lens_kit'
        for m in re.finditer(r'(?<![A-Za-z0-9])(W[HF])[-\s]?(\d+)[-\s]?XM(\d+)(?![A-Za-z0-9])',text,re.I):
            name=m.group(1).upper()+'-'+m.group(2)+'XM'+m.group(3);models[key(name)]=(name,'headphones')
        for m in re.finditer(r'(?<![A-Za-z0-9])A\s*(\d+)([RS])?\s*M(\d+)(?![A-Za-z0-9])',text,re.I):
            name='ILCE-'+m.group(1)+(m.group(2) or '').upper()+'M'+m.group(3);models[key(name)]=(name,'camera')
        # Roman marketing generations are converted algorithmically, not looked up per SKU.
        for m in re.finditer(r'(?<![A-Za-z0-9])(?:Alpha\s*|A)(\d+)([RS])?\s*(VIII|VII|VI|IV|III|II|V|I)(?![A-Za-z0-9])',text,re.I):
            roman=m.group(3).upper();numbers={'I':1,'V':5,'X':10};value=sum(-numbers[c] if i+1<len(roman) and numbers[c]<numbers[roman[i+1]] else numbers[c] for i,c in enumerate(roman))
            name='ILCE-'+m.group(1)+(m.group(2) or '').upper()+('M'+str(value) if value>1 else '');models[key(name)]=(name,'camera')
    if model_hint and not models:
        name=str(model_hint).strip()
        if re.search(r'[A-Za-z]',name) and re.search(r'\d',name): models[key(name)]=(name[:150],category or 'unclassified')
    if len(models)!=1:
        result.status='ambiguous' if len(models)>1 else 'unresolved';result.reasons=['发现多个型号，需确认分析对象。' if models else '型号信息不足，未按相似标题匹配。'];return result
    model_key,(model,cat)=next(iter(models.items()));result.model_key=brand_key+':'+model_key;result.model=model;result.category=cat;result.status='identified'
    if cat in ('phone','tablet','laptop'):
        model_numbers={m.group(1).upper() for m in re.finditer(r'(?<![A-Za-z0-9])(A\d{4})(?![A-Za-z0-9])',text,re.I)}
        if len(model_numbers)==1:result.attributes['model_number']=next(iter(model_numbers))
        elif model_numbers:result.attributes['model_number_status']='ambiguous'
        pair=re.search(r'(\d+)\s*(?:GB|G)\s*\+\s*(\d+)\s*(TB|GB|G)\b',text,re.I)
        if pair:
            result.attributes['ram_gb']=str(int(pair.group(1)));result.attributes['storage_gb']=str(int(pair.group(2))*(1024 if pair.group(3).upper()=='TB' else 1))
        else:
            sizes={int(m.group(1))*(1024 if m.group(2).upper() in ('TB','T') else 1) for m in re.finditer(r'(?<!\d)(\d+)\s*(TB|GB|G|T)(?![A-Z])',text,re.I) if not (m.group(2).upper()=='G' and int(m.group(1)) in (2,3,4,5,6))}
            if len(sizes)==1:result.attributes['storage_gb']=str(next(iter(sizes)))
            elif sizes:result.reasons.append('标题含多个容量，未自动选择。');result.attributes['storage_status']='ambiguous'
    regions=[v for pattern,v in [(r'国行|中国大陆版','china'),(r'港版','hong_kong'),(r'美版','us'),(r'日版','japan')] if re.search(pattern,text)]
    if len(regions)==1:result.attributes['sales_region']=regions[0]
    elif len(regions)>1:result.attributes['region_status']='ambiguous'
    if cat=='camera':
        body=bool(re.search(r'单机身|单机\b|body\s*only',text,re.I));kit=bool(re.search(r'套机|套装|含镜头|搭配\s*\d+-\d+|\+\s*(?:FE|RF|E|Z)\s*\d',text,re.I))
        if body and kit:result.attributes['bundle']='ambiguous'
        elif kit:result.attributes['bundle']='lens_kit'
        elif body or source_kind=='manufacturer':result.attributes['bundle']='body_only'
    return result


def match_identity(target,source):
    if target.status!='identified' or source.status!='identified':return 'ambiguous',['型号尚未唯一识别。']
    if target.model_key!=source.model_key:return 'rejected',['品牌或规范型号不一致。']
    conflicts=[k for k in ('storage_gb','ram_gb','sales_region','model_number') if k in target.attributes and k in source.attributes and target.attributes[k]!=source.attributes[k]]
    if conflicts:return 'rejected',['配置冲突：'+','.join(conflicts)]
    if any(v=='ambiguous' for v in target.attributes.values()):return 'ambiguous',['目标配置尚有歧义。']
    if source.scope=='listing' and target.attributes and target.attributes==source.attributes:return 'exact_variant',['型号及已识别配置一致；未识别维度和到手价不在此结论内。']
    reasons=['规范型号一致；未确认的容量、地区或套装不能视为已核实。']
    if target.attributes.get('bundle')=='lens_kit' and source.attributes.get('bundle')=='body_only':reasons.append('官网仅机身信息，不代表所选镜头套装。')
    return 'model_reference',reasons


def metric_applicable(target,fact):
    if target.attributes.get('bundle') in ('lens_kit','ambiguous') and fact.key in ('carry_weight','width','height','depth','thickness'):
        return False,'仅有机身规格，不能当作套装总量。'
    return True,''
