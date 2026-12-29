"""Conservative article-section extraction. Catalogue specs are not lab results."""
from html.parser import HTMLParser
import json
import re
from .source_types import Fact, clean
from .price_data import condition

MEDIA_SCALARS={'battery_runtime_anc_on','battery_runtime_anc_off','battery_runtime_socpk_5','charging_duration_full'}
MEDIA_FIELDS=MEDIA_SCALARS|{'charging_input_energy'}


class Sections(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.tag=None;self.parts=[];self.blocks=[];self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style','noscript'):self.hidden+=1
        if not self.hidden and tag in ('h1','h2','h3','p') and self.tag is None:self.tag=tag;self.parts=[]
    def handle_data(self,text):
        if self.tag and not self.hidden:self.parts.append(text)
    def handle_endtag(self,tag):
        if tag in ('script','style','noscript'):self.hidden=max(0,self.hidden-1)
        if tag==self.tag:
            self.blocks.append((tag,re.sub(r'\s+',' ',''.join(self.parts)).strip()));self.tag=None


def soundguys_measurements(parsed, html, doc):
    from .identification import identify
    # A single review heading is the identity authority, not recommendations in its body.
    heading=clean(''.join(doc.h1))
    identity=identify(heading,source_kind='media')
    if identity.status!='identified' or not re.search(r'\breview\b',heading,re.I) or '/product/' in parsed.url:return
    parsed.title=heading;parsed.brand=identity.brand;parsed.category=identity.category
    dates={}
    for raw in doc.jsonld:
        try:obj=json.loads(raw)
        except ValueError:continue
        nodes=obj.get('@graph',[obj]) if isinstance(obj,dict) else []
        for node in nodes:
            if isinstance(node,dict) and node.get('@type') in ('Article','Review') and node.get('headline')==heading:
                dates={k:node[k] for k in ('datePublished','dateModified') if isinstance(node.get(k),str)}
    parser=Sections();parser.feed(html);sections=[];current=None
    for tag,text in parser.blocks:
        if tag in ('h1','h2','h3'):
            current=[] if 'battery' in text.lower() and identity.model.lower() in text.lower() else None
            if current is not None:sections.append(current)
        elif current is not None and text:current.append(text)
    for section in sections:
        joined=' '.join(section)
        caveats='pre-production sample' if re.search(r'pre[- ]production|engineering sample',joined,re.I) else 'sample/firmware not fully specified'
        for paragraph in section:
            # Require an attributed test result. Avoid advertised figures and rival comparisons.
            hits=[]
            on=re.search(r'(?:Our standard battery\s*test yielded a result of|Under these conditions,?[^.]{0,80}?lasted(?: exactly)?)\s*(\d+)\s*hours?\s*(?:,|and)\s*(\d+)\s*minutes?',paragraph,re.I)
            if on and re.search(r'ANC\s*(?:on|enabled)',paragraph,re.I):hits.append(('on',on))
            off=re.search(r'disabling ANC[^.]{0,250}?yielding a total battery life of\s*(\d+)\s*hours?\s*(?:,|and)\s*(\d+)\s*minutes?',paragraph,re.I)
            if off:hits.append(('off',off))
            for state,hit in hits:
                hours,minutes=map(int,hit.groups())
                if minutes>=60 or hours>500:continue
                excerpt=clean(hit.group(0))
                conditions=[condition('measurement_kind','数据性质','媒体正文报告的实验室实测；未人工复核'),condition('publisher','测评媒体','SoundGuys'),
                    condition('test_protocol','测试协议','SoundGuys battery test; revision unspecified'),condition('protocol_url','测试方法说明','https://www.soundguys.com/how-we-test/'),
                    condition('anc','主动降噪',state),condition('sample_status','样机与固件',caveats),
                    condition('sound_level','测试音量','75 dB SPL peak' if re.search(r'75\s*dB\s*\(SPL\)',joined,re.I) else 'article does not specify'),
                    condition('codec','蓝牙编码','article does not specify'),condition('article_modified_at','文章更新日期',dates.get('dateModified','not specified')),
                    condition('duration_original','原始时长',f'{hours} h {minutes} min')]
                parsed.facts.append(Fact('battery_runtime_anc_'+state,'媒体实测续航 · ANC '+state.upper(),dict(kind='number',value=hours*60+minutes,unit='min'),excerpt,conditions))
    if parsed.facts:parsed.message='已提取独立测评正文中的实测时长；保留ANC、测试方法、样机说明和原始分钟值。'
