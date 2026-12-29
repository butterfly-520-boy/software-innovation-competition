"""Public video metadata. Video length/resolution are never product test metrics."""
from datetime import datetime,timezone
import json
import re
from .source_types import ParsedSource, clean
from urllib.parse import urlsplit,parse_qs

PUBLISHERS={946974:'影视飓风',25876945:'极客湾Geekerwan',3546579269060966:'极客湾测试录像',367877:'笔吧评测室'}


def video_id(url):
    p=urlsplit(url)
    if p.hostname not in ('www.bilibili.com','m.bilibili.com','bilibili.com'):return None
    m=re.fullmatch(r'/video/(BV[A-Za-z0-9]{10}|av\d{1,20})/?',p.path)
    return m.group(1) if m else None


def metadata_url(url):
    vid=video_id(url)
    if not vid:return None
    return 'https://api.bilibili.com/x/web-interface/view?'+('bvid='+vid if vid.startswith('BV') else 'aid='+vid[2:])


def cover_url(raw):
    if not isinstance(raw,str) or len(raw)>500:
        return None
    if raw.startswith('//'):
        raw='https:'+raw
    # Some older public records still advertise HTTP images on the same CDN.
    if raw.startswith('http://'):
        raw='https://'+raw[7:]
    if not re.fullmatch(r'https://i[012]\.hdslb\.com/bfs/archive/[a-zA-Z0-9_.@+-]+',raw):
        return None
    return raw


def parse_video(url,raw):
    parsed=ParsedSource(url,'bilibili','media','missing_data','视频公开元数据尚未取得。',raw=raw)
    try:
        text=raw.decode('utf-8',errors='replace')
        if text.lstrip().startswith('{'):
            response=json.loads(text)
            if response.get('code') in (-101,-403):parsed.status='requires_authorization';parsed.message='视频信息要求授权；未尝试绕过。';return parsed
            if response.get('code') in (-352,-412):parsed.status='requires_verification';parsed.message='视频接口要求验证；未尝试绕过。';return parsed
            if response.get('code')!=0:return parsed
            d=response.get('data') or {}
        else:
            match=re.search(r'__INITIAL_STATE__\s*=\s*',text)
            if not match:return parsed
            state,_=json.JSONDecoder().raw_decode(text[match.end():match.end()+2000000])
            d=state.get('videoData') or {}
        bvid=d.get('bvid');owner=d.get('owner') or {}
        if not isinstance(bvid,str) or not re.fullmatch(r'BV[A-Za-z0-9]{10}',bvid) or not isinstance(d.get('title'),str):return parsed
        requested=video_id(url)
        if requested and ((requested.startswith('BV') and requested!=bvid) or (requested.startswith('av') and str(d.get('aid'))!=requested[2:])):
            parsed.message='返回视频身份与输入链接不一致，未采用其信息。';return parsed
        published=datetime.fromtimestamp(int(d['pubdate']),timezone.utc).isoformat() if d.get('pubdate') else None
        parts=[]
        for row in d.get('pages',[])[:30]:
            if not isinstance(row,dict):continue
            parts.append(dict(cid=str(row.get('cid','')),page=int(row.get('page',len(parts)+1)),title=clean(row.get('part','')),duration_seconds=int(row.get('duration',0))))
        tracks=[]
        for track in (d.get('subtitle') or {}).get('list',[])[:10]:
            if not isinstance(track,dict):continue
            tracks.append(dict(language=clean(track.get('lan_doc') or track.get('lan') or '未知语言')))
        mid=int(owner.get('mid',0));publisher=PUBLISHERS.get(mid)
        parsed.url='https://www.bilibili.com/video/'+bvid+'/'
        parsed.external_id=bvid;parsed.title=clean(d['title']);parsed.identity_status='metadata_only'
        parsed.video_metadata=dict(bvid=bvid,title=parsed.title,uploader_id=str(mid),uploader_name=clean(owner.get('name','未知账号')),
            publisher=publisher,publisher_identity_basis='matched_account_id' if publisher else 'unverified_account',published_at=published,
            duration_seconds=int(d.get('duration',0)),parts=parts,subtitle_status='public_track_listed' if tracks else 'not_exposed_in_public_metadata',subtitle_tracks=tracks,
            analysis_status='metadata_only',measurement_extracted=False)
        poster=cover_url(d.get('pic'))
        if poster:
            parsed.video_metadata['cover_url']=poster
        parsed.status='metadata_only';parsed.message='已取得视频标题、作者、分P与公开字幕状态；视频时长不是产品实测，尚未提取画面/语音指标。'
        return parsed
    except (ValueError,TypeError,KeyError,OverflowError,RecursionError):return parsed
