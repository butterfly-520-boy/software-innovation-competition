"""Manufacturer-declared measurements. Applicability and units are explicit; never lab scores."""
import re
import unicodedata
from collections import defaultdict
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .source_types import Fact

# Each metric has one meaning, unit, category set and statement of scope.
# The same unit alone is not evidence of comparability.
FIELDS = {
    "notebook_wifi_runtime_max": ("无线上网最长时间", "h", {"laptop"}, "厂商指定网页浏览负载的最长续航，亮度与配置见原文，不是独立整机实测"),
    "notebook_stream_runtime_max": ("流媒体视频最长播放时间", "h", {"laptop"}, "厂商指定流媒体视频播放条件的最长续航，不与离线播放混比"),
    "tablet_wifi_web_video_max": ("Wi-Fi 浏览网页或观看视频最长时间", "h", {"tablet"}, "厂商声明的 Wi-Fi 浏览或视频播放上限，不拆分为两个独立测试结果"),
    "phone_local_video_max": ("本地视频最长播放时间", "h", {"phone"}, "厂商标称本地视频播放上限，不是流媒体或综合负载实测"),
    "phone_stream_video_max": ("流媒体视频最长播放时间", "h", {"phone"}, "厂商流媒体视频播放上限，不与本地视频或屏幕点亮时长混比"),
    "camera_drive_hi_plus_max": ("Hi+ 最高连拍速度", "fps", {"camera"}, "厂商声明的 Hi+ 最高连拍速度；与对焦模式、格式和快门条件相关，不是持续写卡实测"),
    "display_refresh_ceiling": ("屏幕最高刷新率", "Hz", {"phone","tablet"}, "厂商标称的内置屏幕自适应刷新率上限，不是游戏实测帧率"),
    "display_sdr_max": ("SDR 最大亮度", "nit", {"tablet"}, "厂商标称的 SDR 最大亮度，不是 HDR 局部峰值"),
    "display_hdr_peak": ("HDR 峰值亮度", "nit", {"tablet","phone"}, "厂商标称的 HDR 峰值，不是持续全屏亮度"),
    "display_pixel_density": ("内置屏幕像素密度", "ppi", {"laptop","tablet","watch","phone"}, "内置显示屏标称像素密度，不等于视觉体验评分"),
    "unified_memory_bandwidth": ("统一内存标称带宽", "GB/s", {"tablet","laptop"}, "厂商给出的芯片内存带宽，不是整机实测吞吐量"),
    "battery_design_energy": ("内置电池标称能量", "Wh", {"laptop","tablet"}, "厂商标称电池能量，不是设备实测续航时间"),
    "phone_typical_energy": ("电池典型能量", "Wh", {"phone"}, "厂商标称电池典型能量；不等于额定能量或使用时间"),
    "phone_rated_energy": ("电池额定能量", "Wh", {"phone"}, "厂商标称电池额定能量；保持电芯配置和额定/典型口径区分"),
    "phone_typical_capacity": ("电池典型容量", "mAh", {"phone"}, "厂商按所述电芯/等效条件给出的典型容量；不同电压下不按毫安时排名"),
    "phone_rated_capacity": ("电池额定容量", "mAh", {"phone"}, "厂商按所述电芯/等效条件给出的额定容量；不是续航实测"),
    "phone_touch_sample_ceiling": ("触控采样率上限", "Hz", {"phone"}, "厂商声明的最高触控采样率，不是屏幕刷新率或游戏帧率"),
    "watch_normal_runtime": ("正常使用最长续航", "h", {"watch"}, "厂商指定正常使用组合的最长续航；并非独立实测"),
    "watch_low_power_runtime": ("低电量模式最长续航", "h", {"watch"}, "厂商指定低电量模式的最长续航；不是正常模式"),
    "watch_display_max": ("显示屏最高亮度", "nit", {"watch"}, "厂商标称最高亮度，不是持续亮度或户外实测"),
    "camera_still_effective_pixels": ("静态照片有效像素", "MP", {"camera"}, "厂商标称的静态照片最大有效像素，不代表解析力实测"),
    "camera_movie_effective_pixels": ("视频有效像素", "MP", {"camera"}, "厂商标称的视频最大有效像素，不代表所有模式"),
    "camera_cipa_evf_shots": ("CIPA 取景器拍摄张数", "shots", {"camera"}, "厂商按 CIPA 条件给出的取景器拍摄张数，不是视频录制时长"),
    "camera_cipa_lcd_shots": ("CIPA 屏幕拍摄张数", "shots", {"camera"}, "厂商按 CIPA 条件给出的 LCD 拍摄张数，不是视频录制时长"),
    "headphone_driver_diameter": ("耳机驱动单元直径", "mm", {"headphones"}, "厂商标称单元尺寸，不是声音质量评分"),
    "headphone_nc_on_playback": ("连续音乐播放 · 降噪开启", "h", {"headphones"}, "厂商连续音乐播放最长时长，降噪开启，不是通话时长或媒体实测"),
    "headphone_nc_off_playback": ("连续音乐播放 · 降噪关闭", "h", {"headphones"}, "厂商连续音乐播放最长时长，降噪关闭，不是通话时长或媒体实测"),
}


class _SonyBodyRows(HTMLParser):
    """Read only visible cells whose row and exact product header name the requested body."""
    def __init__(self,model):
        super().__init__(convert_charrefs=True);self.model=model;self.row=None;self.cell=None;self.rows=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs); classes=set((a.get("class") or "").split())
        if tag=="tr":
            self.cell=None;self.row={"label":[],"value":[],"label_cells":0,"value_cells":0} if "SpecificationsTable__TableRow" in classes else None
        if self.row is None:return
        if tag=="th":
            self.cell="label" if a.get("scope")=="row" and "SpecificationsTable__TableSubhead" in classes else None
        elif tag=="td":
            self.cell="value" if a.get("data-product-id")==self.model and "SpecificationsTable__TableValue" in classes else None
        if self.cell and tag in ("th","td"):self.row[self.cell+"_cells"]+=1
        if self.cell and tag in ("div","br","p"): self.row[self.cell].append(" ")
    def handle_data(self,data):
        if self.cell and self.row is not None:self.row[self.cell].append(data)
    def handle_endtag(self,tag):
        if tag in ("th","td"):self.cell=None
        elif tag=="tr" and self.row is not None:
            key=" ".join("".join(self.row["label"]).split()).split("::",1)[0].strip()
            value=" ".join("".join(self.row["value"]).split())
            if key and value and self.row["label_cells"]==1 and self.row["value_cells"]==1:self.rows.extend((key,value))
            self.cell=None;self.row=None

def sony_modern_body_spec(parsed,html,text):
    """A modern Sony spec can have a body column and several kit columns on the same page."""
    if parsed.platform!="sony" or parsed.source_kind!="manufacturer":return False
    u=urlsplit(parsed.url)
    if u.scheme!="https" or u.netloc!="www.sony.co.in" or u.query or u.fragment:return False
    route=re.fullmatch(r"/interchangeable-lens-cameras/products/(ilce-6\d{3})/spec/?",u.path)
    if not route:return False
    model=route[1].upper(); first=next((x.strip() for x in text.splitlines() if x.strip()),"")
    if not re.fullmatch(re.escape(model)+r"(?:\s*/\s*"+re.escape(model)+r"[A-Z]){0,5}\s+Specifications\s*\|.*",first,re.I):return False
    body=_SonyBodyRows(model);body.feed(html)
    if not body.rows:return False
    from .identification import identify
    target=identify(model,brand="Sony",source_kind="manufacturer")
    facts=_read_scoped_fields(parsed,target,"\n".join(body.rows),grouped_sony=True)
    if not facts:return False
    parsed.title=model;parsed.brand="Sony";parsed.category="camera";parsed.identity_status="source_extracted"
    parsed.facts.extend(facts);parsed.status="parsed";parsed.message="仅引用官网规格表中精确机身列，不代表其他套机或价格。"
    return True

def official_metrics(parsed,identity,text):
    return _read_scoped_fields(parsed,identity,text)

def _read_scoped_fields(parsed, identity, text, grouped_sony=False):
    if parsed.source_kind != "manufacturer" or identity.status != "identified":
        return []
    parts=urlsplit(parsed.url)
    host=parts.hostname
    if parts.scheme!="https" or not host or parts.netloc!=host or parts.query or parts.fragment:return []
    apple=(parsed.platform=="apple" and host=="support.apple.com" and re.fullmatch(r"/(?:zh-cn/)?\d+/?",parts.path))
    sony=(parsed.platform=="sony" and host in {"www.sony.com","www.sony.co.in"} and re.fullmatch(
          r"/electronics/(?:support/[a-z0-9/-]+|headband-headphones|interchangeable-lens-cameras|truly-wireless)/"
          + re.escape(identity.model.lower()) + r"/specifications/?",parts.path,re.I))
    if grouped_sony:sony=(parsed.platform=="sony" and identity.category=="camera" and host=="www.sony.co.in")
    domestic=False
    if {"oppo":"OPPO","vivo":"vivo","honor":"Honor"}.get(parsed.platform)==identity.brand and identity.category=="phone" and parsed.platform in {"oppo","vivo","honor"}:
        from .discovery import phone_spec_url
        approved=phone_spec_url(identity.brand,parsed.url,identity)
        domestic=bool(approved and urlsplit(approved).path.rstrip("/").casefold()==parts.path.rstrip("/").casefold())
    if not (apple or sony or domestic): return []
    hits=defaultdict(dict)
    def add(key, value, excerpt):
        if identity.category not in FIELDS[key][2]: return
        number=float(value)
        if not 0<number<100000: return
        hits[key][number]=excerpt[:300]
    lines=[unicodedata.normalize("NFKC",line).strip() for line in text.splitlines()]
    # Verify the *page* describes this model. A URL/related link by itself is not enough.
    if apple:
        headers=[i for i,line in enumerate(lines) if re.search(r"\s[-–]\s(?:技术规格|Technical Specifications)$",line,re.I)]
        if not headers:return []
        from .identification import identify
        first=headers[0]
        actual=identify(re.split(r"\s[-–]\s",lines[first],maxsplit=1)[0],brand="Apple",source_kind="manufacturer")
        if not actual.model_key or actual.model_key!=identity.model_key:return []
        end=next((j for j in range(first+1,len(lines)) if lines[j] in {
            "Apple Footer","相关产品","相关主题","Related products","Related topics","探索 Apple 支持社区"}),len(lines))
        lines=lines[first+1:end]
    elif domestic:
        from .identification import identify
        first=next((l for l in lines if l and l!="\ufeff"),"")
        actual=identify(first,brand=identity.brand,source_kind="manufacturer")
        if actual.model_key!=identity.model_key:return []
    elif sony and not grouped_sony:
        first=next((l for l in lines if l and l!="\ufeff"),"")
        if re.match(re.escape(identity.model)+r"\s+(?:Specifications|Full Specifications)\b",first,re.I):
            if "Specifications" in lines:lines=lines[lines.index("Specifications")+1:]
        elif identity.category=="camera" and re.fullmatch(re.escape(identity.model)+r"(?:\s*/\s*"+re.escape(identity.model)+r"[A-Z]){1,5}\s+Specifications\s*\|.+",first,re.I):
            # Some Sony pages put several kit variants in one parallel table. Only consume the
            # exact camera's labelled body-only column; never borrow a kit's cells.
            starts=[i for i in range(len(lines)-3) if lines[i].upper()==identity.model.upper()
                    and lines[i+1].lower()=="body only" and lines[i+2].upper()==identity.model.upper()]
            if len(starts)!=1:return []
            start=starts[0]+3
            end=next((j for j in range(start,len(lines)-2) if re.fullmatch(r"ILCE-[A-Z0-9-]+",lines[j],re.I)
                      and lines[j+1].lower().startswith("body ") and lines[j+2].upper()==lines[j].upper()),None)
            if end is None:return []
            lines=lines[start:end]
        else:return []
        end=next((j for j,l in enumerate(lines) if l.lower() in {"related products","related articles","footnotes"}),len(lines))
        lines=lines[:end]
    for i,line in enumerate(lines):
        nxt=lines[i+1] if i+1<len(lines) else ""
        if apple:
            # Full lines exclude recommendations, footnotes and prose with another model.
            for key, pat in (
                ("unified_memory_bandwidth", r"(\d+(?:\.\d+)?)\s*GB/s\s*内存带宽"),
                ("battery_design_energy", r"内置\s*(\d+(?:\.\d+)?)\s*瓦时锂聚合物(?:充电)?电池"),
                ("display_refresh_ceiling",r"ProMotion 自适应刷新率技术[,，]\s*(?:可支持\s*\d+\s*Hz\s*至|最高可达)\s*(\d+)\s*Hz"),
                ("display_sdr_max",r"SDR 亮度:\s*最大\s*(\d+)\s*尼特"),
                ("display_hdr_peak",r"XDR 亮度:\s*最大\s*\d+\s*尼特\s*\(全屏\)[;；]\s*峰值亮度\s*(\d+)\s*尼特\s*\(仅限 HDR 内容\)"),
                ("display_hdr_peak",r"\d+ 尼特最大亮度 \(典型\)[;；]\s*(\d+) 尼特峰值亮度 \(HDR\)[;；].{1,65}"),
                ("display_pixel_density",r"(?:.{0,95}(?:分辨率|像素).{0,24}(?:\(|[,，])\s*)?(\d+)\s*ppi\)?"),
                ("watch_normal_runtime",r"从早用到晚的电池续航[,，]\s*正常使用下最长可达\s*(\d+)\s*小时\d{0,2}"),
                ("watch_low_power_runtime",r"低电量模式下最长可达\s*(\d+)\s*小时\d{0,2}"),
                ("notebook_wifi_runtime_max",r"最长可达\s*(\d+(?:\.\d+)?)\s*小时的无线上网"),
                ("notebook_stream_runtime_max",r"最长可达\s*(\d+(?:\.\d+)?)\s*小时的流媒体视频播放"),
                ("tablet_wifi_web_video_max",r"使用无线局域网浏览网页或观看视频[,，]\s*最长可达\s*(\d+(?:\.\d+)?)\s*小时"),
                ("phone_local_video_max",r"视频播放:\s*最长可达\s*(\d+(?:\.\d+)?)\s*小时"),
                ("phone_stream_video_max",r"流媒体视频播放:\s*最长可达\s*(\d+(?:\.\d+)?)\s*小时"),
                ("watch_display_max",r"亮度最高达\s*(\d+)\s*尼特"),
            ):
                m=re.fullmatch(pat,line,re.I)
                if m: add(key,m[1],line)
        elif domestic:
            # Require the explicit heading and the number in its neighboring specification lines.
            if parsed.platform=="oppo":
                if line in ("屏幕材质","AMOLED 柔性屏","柔性 AMOLED 屏幕") or re.fullmatch(r"最高支持\s*\d+\s*Hz\s*刷新率",line,re.I):
                    if re.fullmatch(r"最高支持\s*(\d+)\s*Hz\s*刷新率",nxt,re.I):
                        add("display_refresh_ceiling",re.search(r"\d+",nxt)[0],nxt)
                    if re.fullmatch(r"最高支持\s*(\d+)\s*Hz\s*触控采样率",nxt,re.I):
                        add("phone_touch_sample_ceiling",re.search(r"\d+",nxt)[0],nxt)
                if re.fullmatch(r"电池容量\d{0,2}",line):
                    for entry in lines[i+1:i+4]:
                        m=re.fullmatch(r"(\d{3,5})\s*mAh\s*/\s*(\d+(?:\.\d+)?)\s*Wh\s*\((典型|额定)值\)",entry,re.I)
                        if m:
                            k="typical" if m[3]=="典型" else "rated"
                            add("phone_"+k+"_capacity",m[1],line+" | "+entry)
                            add("phone_"+k+"_energy",m[2],line+" | "+entry)
            elif parsed.platform=="vivo":
                if line=="刷新率":
                    m=re.fullmatch(r"(?:(?:\d+)\s*[-–~至]\s*)?(\d+)\s*Hz",nxt,re.I)
                    if m:add("display_refresh_ceiling",m[1],line+" | "+nxt)
                if line=="电池容量":
                    for entry in lines[i+1:i+7]:
                        m=re.fullmatch(r"(典型|额定)(容量|能量):\s*(\d+(?:\.\d+)?)\s*(mAh|Wh)(?:\s*\(\s*[\d.]+\s*V\s*\))?。?",entry,re.I)
                        if m and ((m[2]=="容量")==(m[4].lower()=="mah")):
                            k="typical" if m[1]=="典型" else "rated"
                            add("phone_"+k+("_capacity" if m[2]=="容量" else "_energy"),m[3],line+" | "+entry)
        elif sony:
            label=line.upper()
            if label=="NUMBER OF PIXELS (EFFECTIVE)":
                for key,term in (("camera_still_effective_pixels","Still images"),("camera_movie_effective_pixels","Movies")):
                    m=re.search(r"(?:^|,\s*)"+term+r":\s*(?:Approx\.\s*)?(\d+(?:\.\d+)?)\s*megapixels\b",nxt,re.I)
                    if m:add(key,m[1],line+" | "+nxt)
            elif label=="BATTERY LIFE (STILL IMAGES)" and "CIPA standard" in nxt:
                for key,term in (("camera_cipa_evf_shots","Viewfinder"),("camera_cipa_lcd_shots","LCD monitor")):
                    m=re.search(r"(\d+)\s*shots\s*\("+term+r"\)",nxt,re.I)
                    if m:add(key,m[1],line+" | "+nxt)
            elif label=="CONTINUOUS DRIVE SPEED (APPROX. MAX.)":
                m=re.fullmatch(r"(?:Continuous shooting:\s*)?Hi\+\s*:\s*(\d+(?:\.\d+)?)\s*fps(?:(?:,\s*(?:Hi|Mid|Lo):\s*\d+(?:\.\d+)?\s*fps){1,4}|\s+\d{1,2})?",nxt,re.I)
                if m:add("camera_drive_hi_plus_max",m[1],line+" | "+nxt)
            elif label=="DRIVER UNIT":
                m=re.fullmatch(r"(\d+(?:\.\d+)?)\s*mm(?:,\s*dome type(?:\s*\([A-Za-z -]+\))?)?",nxt,re.I)
                if m:add("headphone_driver_diameter",m[1],line+" | "+nxt)
            elif label=="BATTERY LIFE (CONTINUOUS MUSIC PLAYBACK TIME)":
                for key,state in (("headphone_nc_on_playback","ON"),("headphone_nc_off_playback","OFF")):
                    m=re.search(r"Max\.\s*(\d+(?:\.\d+)?)\s*hrs?\s*\(NC "+state+r"\)",nxt,re.I)
                    if m:add(key,m[1],line+" | "+nxt)
    results=[]
    for key, values in hits.items():
        if len(values)!=1:continue
        value,excerpt=next(iter(values.items()))
        label,unit,_,scope=FIELDS[key]
        results.append(Fact(key,label,dict(kind="number",value=value,unit=unit),excerpt,[
            dict(key="configuration_scope",label="指标适用范围",value=dict(kind="text",value=scope)),
            dict(key="publisher",label="发布者",value=dict(kind="text",value=identity.brand)),
            dict(key="official_site_market",label="规格页地区",value=dict(kind="text",value={"www.sony.co.in":"印度官网","www.sony.com":"美国官网"}.get(host,"中国大陆官网") if host!="support.apple.com" or parts.path.startswith("/zh-cn/") else "未标明地区")),

            dict(key="measurement_kind",label="证据性质",value=dict(kind="text",value="厂商公开规格，不是独立测评"))
        ]))
    return results
