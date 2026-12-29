"""Exact model matching against live SOCPK whole-device tests; no product URL seeds."""
import json
import math
from .source_types import ParsedSource, Fact
from .public_data import bundle_artifacts
from .chart_codec import decode_chart,VERSION as CODEC_VERSION
from .discovery import Discovery
from .identification import identify
from .price_data import condition

ROOT='https://socpk.com'
DATASETS=('battery-life-5-0','charge-curves')


class SOCPKProvider:
    def __init__(self,fetch_public):self.fetch_public=fetch_public

    def discover(self,identity,force=False):
        if identity.status!='identified' or identity.category!='phone':return [],[]
        records=[];attempts=[]
        for slug in DATASETS:
            url=f'{ROOT}/chart/{slug}';steps=[]
            try:
                meta_art=self.fetch_public(f'{ROOT}/api/pages/{slug}',force=force)
                steps.append(meta_art.step());meta=json.loads(meta_art.raw)
                if meta.get('slug')!=slug or not isinstance(meta.get('series'),list):raise ValueError('Unexpected catalogue')
                selected=[]
                for row in meta['series'][:2000]:
                    if not isinstance(row,dict) or not isinstance(row.get('name'),str):continue
                    # Published group is the brand context, not an arbitrary recommendation.
                    candidate=identify(row['name'],brand=row.get('group'),source_kind='media')
                    if candidate.status=='identified' and candidate.model_key==identity.model_key:selected.append((row,candidate))
                if not selected:
                    attempts.append(Discovery('not_found','当前公开测试表没有该型号；未按相似型号替代。',identity.model_key,url,provider='geekerwan_socpk',steps=steps));continue
                if len(selected)>3:raise ValueError('Too many test variants')
                data_art=self.fetch_public(f'{ROOT}/api/pages/{slug}/data',force=force)
                steps.append(data_art.step());data=json.loads(data_art.raw)
                if data.get('v')!=1 or data.get('dataVersion')!=meta.get('dataVersion') or not data.get('dataVersion'):raise ValueError('Dataset revision mismatch')
                rows=data.get('series',[])
                if not isinstance(rows,list) or len({r.get('id') for r in rows})!=len(rows):raise ValueError('Duplicate series')
                by_id={r['id']:r for r in rows};made=[]
                for row,candidate in selected:
                    payload=by_id.get(row.get('id'))
                    if not payload:raise ValueError('Missing selected series')
                    values=decode_chart(payload.get('p'))
                    context=row.get('meta') or {};protocol='SOCPK battery-life 5.0' if slug=='battery-life-5-0' else 'SOCPK original-charger input-energy curve'
                    conditions=[condition('publisher','测评媒体','极客湾 SOCPK'),condition('test_protocol','测试项目',protocol),
                        condition('measurement_scope','适用范围','whole_device'),condition('system_version','测试系统版本',context.get('systemVersion') or '来源未披露'),
                        condition('sample_status','样机说明','自购零售机' if '自购零售机' in (meta.get('subtitle_zh') or '') else '来源未披露'),condition('test_description','测试说明',meta.get('subtitle_zh') or '来源未披露'),condition('dataset_version','数据集版本',data['dataVersion']),
                        condition('series_id','原始记录编号',row['id']),condition('codec_version','图表格式',CODEC_VERSION)]
                    parsed=ParsedSource(url,'socpk','media','parsed','已按唯一品牌型号读取公开整机测试记录；系统版本及测试范围保留。',
                        title=candidate.brand+' '+candidate.model+' · '+str(meta.get('title_zh') or slug),brand=candidate.brand,category='phone',
                        external_id=slug+':'+str(row['id']),identity_status='source_extracted',model_hint=candidate.model,
                        raw=bundle_artifacts([meta_art,data_art]),collected_at=min(meta_art.collected_at,data_art.collected_at),origin='media_discovery')
                    candidate.scope='model';parsed.identity=candidate
                    if slug=='battery-life-5-0':
                        if meta.get('config',{}).get('unit')!='min' or len(values)!=1 or isinstance(values[0],list) or not 0<values[0]<100000:raise ValueError('Invalid runtime measurement')
                        # Quantisation is ~1e-4 min; retain the decoder value as provenance.
                        conditions.append(condition('decoded_raw_value','原格式解码值',repr(values[0])+' min'))
                        if context.get('ratedEnergyWh') is not None:conditions.append(condition('rated_energy_wh','来源额定能量',context['ratedEnergyWh']))
                        video=context.get('videoUrl')
                        if isinstance(video,str) and video.startswith('https://www.bilibili.com/video/'):
                            conditions.append(condition('video_url','全程测试录像',video));parsed.related_videos=[video]
                        parsed.facts=[Fact('battery_runtime_socpk_5','极客湾整机续航 · 5.0',dict(kind='number',value=round(values[0],2),unit='min'),f'测试表 {slug}，series={row["id"]}；系统={context.get("systemVersion","未披露")}',conditions)]
                    else:
                        config=meta.get('config',{})
                        if config.get('xUnit')!='min' or config.get('yUnit')!='Wh' or len(values)<2 or not all(isinstance(p,list) and len(p)==2 for p in values):raise ValueError('Unexpected charging units')
                        # Publisher line-chart renderer uses a 60 divisor when
                        # config.xUnit == 'min': encoded x coordinates are seconds.
                        points=[dict(x=round((max(0,x) if abs(x)<.001 else x)/60,6),y=round(max(0,y) if abs(y)<.001 else y,6)) for x,y in values]
                        if any(a['x']>=b['x'] for a,b in zip(points,points[1:])) or any(p['x']<0 or p['y']<0 for p in points):raise ValueError('Invalid charging order')
                        conditions.extend([condition('charger_power_w','来源标注充电器功率',context.get('chargerPowerW','未披露')),
                            condition('raw_x_unit','原始横轴单位','s'),condition('time_normalization','横轴转换','原始秒数除以60，转为分钟；与发布者图表显示规则一致。'),
                            condition('energy_scope','能量口径','电源端输入能量，包含电路损耗；不能作为电池可用容量或充电功率曲线。')])
                        parsed.facts=[Fact('charging_input_energy','充电输入能量曲线（含损耗）',dict(kind='series',x_unit='min',y_unit='Wh',points=points),f'测试表 {slug}，series={row["id"]}，{len(points)}个原始曲线点',conditions)]
                        duration=context.get('fullDurationMinutes')
                        if isinstance(duration,(int,float)) and not isinstance(duration,bool) and math.isfinite(duration) and 0<duration<10000:
                            if abs(points[-1]['x']-duration)>max(1,duration*.02):raise ValueError('Charging duration/unit mismatch')
                            parsed.facts.append(Fact('charging_duration_full','来源标注充满时长',dict(kind='number',value=float(duration),unit='min'),f'测试表 {slug}，series={row["id"]}，meta.fullDurationMinutes={duration}',conditions))
                    made.append(parsed)
                records.extend(made)
                attempts.append(Discovery('found','已从极客湾公开测试表匹配型号及原始记录。',identity.model_key,url,[url],meta_art.sha256,meta_art.storage_key,provider='geekerwan_socpk',steps=steps))
            except Exception:
                attempts.append(Discovery('unavailable','该公开测试表暂不可用、版本不一致或数据格式未通过校验；没有生成测试数值。',identity.model_key,url,provider='geekerwan_socpk',steps=steps))
        return records,attempts
