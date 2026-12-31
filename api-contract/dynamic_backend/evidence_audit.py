"""Deterministic evidence alignment. Plans are explicit actions, not an LLM agent."""
from collections import defaultdict
from decimal import Decimal
import hashlib,json

from .category_specs import FIELDS as OFFICIAL_FIELDS
from .independent_labs import LAB_FIELDS

VERSION='evidence-audit-1.3.0'
PHYSICAL={'carry_weight','width','height','depth','thickness','screen_size'}
UNKNOWN={'','unknown','未核实','未披露','来源未披露','来源未提供','article does not specify','not specified','null','none','n/a'}

MEDIA_CONTEXT = ('publisher','test_protocol','dataset_version','anc','system_version','sample_status',
                 'sound_level','codec','energy_scope','measurement_scope','ambient_temperature',
                 'screen_brightness','workload','charger_power_w','firmware_version','test_description')


def conditions(e):return {c['key']:str(c['value'].get('value','')) for c in e['conditions']}


def measurement_context(e):
    c=conditions(e);kind=e['evidence_type']
    if e['metric_id']=='purchase_cost':
        keys=('quote_kind','price_kind','seller','market','checkout_conditions','purchase_conditions',
              'product_category','storage_gb','ram_gb','sales_region','package','bundle',
              'availability','price_valid_until','capture_time')
    elif kind=='media_report' and e['metric_id'].startswith('soc_efficiency_'):
        # Retain the identity and sampling method for each curve, even when the
        # display chart has multiple chipsets sharing the same benchmark axes.
        keys=(*MEDIA_CONTEXT, 'chipset', 'sample_format')
    elif kind=='media_report' and e['metric_id'] in LAB_FIELDS:
        # A distinct tested device/configuration is a distinct record group, not just a publisher.
        keys=tuple(sorted(k for k in c if k not in {'snapshot_sha256','configuration_scope'}))
    elif kind=='media_report':
        keys=MEDIA_CONTEXT
    else:keys=('configuration_scope',)
    return json.dumps([kind,[(k,c.get(k,'')) for k in keys]],ensure_ascii=False,separators=(',',':'))


def _matched_lab(metric, conditions):
    protocols = {
        'battery_runtime_socpk_5': 'SOCPK battery-life 5.0',
        'charging_duration_full': 'SOCPK original-charger input-energy curve',
    }
    if metric not in protocols:
        return False
    return (conditions.get('publisher') == '极客湾 SOCPK'
            and conditions.get('measurement_scope') == 'whole_device'
            and conditions.get('test_protocol') == protocols[metric]
            and all(conditions.get(k, '').strip().lower() not in UNKNOWN
                    for k in ('dataset_version', 'sample_status')))


def normalized(e):
    v=e['value'];out=dict(v);converted=False
    if v['kind']=='number':
        transform={'kg':('g','1000'),'g':('g','1'),'cm':('mm','10'),'mm':('mm','1'),'h':('min','60'),'hour':('min','60'),'min':('min','1')}.get(v['unit'])
        if transform:
            unit,factor=transform;out=dict(kind='number',value=float(Decimal(str(v['value']))*Decimal(factor)),unit=unit);converted=unit!=v['unit']
    return out,converted


def build_audit(task,result,evidence,bindings,context_blocks):
    by_id={e['evidence_id']:e for e in evidence};targets={a['alternative_id']:a for a in result['alternatives']}
    grouped={};declared={(r['evidence_id'], r['version']) for r in result['evidence_refs']}
    charts = {entry['evidence_id']: block for block in result['blocks'] if block['type']=='series_chart'
              for series in block['series'] for entry in series['basis'].get('refs', [])}
    # Bind through the published result, never through a rejected or foreign source.
    for pid,eid in sorted(set(bindings)):
        e=by_id.get(eid)
        if not e or (eid,e['version']) not in declared or e['value']['kind'] not in ('number','money','series'):
            continue
        value,converted=normalized(e)
        unit=value.get('unit') or value.get('currency') or value.get('y_unit','')
        key=(e['metric_id'],unit,measurement_context(e))
        block=charts.get(eid) if value['kind']=='series' else context_blocks.get(key)
        if block is None:continue
        for alt in targets.values():
            if len(alt['items'])!=1 or alt['items'][0]['product_id']!=pid or alt['items'][0]['quantity']!=1:continue
            aid=alt['alternative_id']
            terms=conditions(e)
            group=grouped.setdefault(key,dict(metric_id=block['metric_id'],title=block['title'],unit=unit,context=terms,records={},block_comparable=block['comparability']=='comparable',series=block['type']=='series_chart'))
            # A shared row cannot inherit the first product's SKU or test video.
            group['context']={k:v for k,v in group['context'].items() if terms.get(k)==v}
            group['records'][(aid,eid)]=dict(alternative_id=aid,evidence_ref=dict(evidence_id=eid,version=e['version']),source_kind=e['source']['kind'],value=value,unit_converted=converted)
    groups=[];actions=[]
    for key,g in grouped.items():
        records=list(g.pop('records').values());present={r['alternative_id'] for r in records};missing=sorted(set(targets)-present)
        conflicts=[]
        for aid in present:
            vals={json.dumps(r['value'],sort_keys=True) for r in records if r['alternative_id']==aid}
            if len(vals)>1:conflicts.append(aid)
        reasons=[];metric=g['metric_id'];c=g['context']
        required={}
        if metric=='purchase_cost':
            required={'seller':'销售方','market':'销售市场','checkout_conditions':'税费、优惠和结算资格'}
            if c.get('product_category') in ('phone','tablet','laptop','computer'):
                required.update(storage_gb='机身存储',ram_gb='运行内存',sales_region='销售版本')
        elif metric=='battery_runtime_socpk_5':required={'system_version':'测试系统版本','ambient_temperature':'环境温度','screen_brightness':'屏幕亮度','workload':'具体测试负载'}
        elif metric.startswith('battery_runtime_anc_'):required={'sound_level':'播放音量','codec':'蓝牙编码','firmware_version':'固件版本'}
        elif metric.startswith('charging_'):required={'charger_power_w':'充电器功率','system_version':'测试系统版本','ambient_temperature':'环境温度'}
        elif metric in LAB_FIELDS:required={'publisher':'测评来源','tested_model':'测试样机','test_protocol':'测试方法','test_configuration':'测试配置'}
        missing_conditions=[label for k,label in required.items() if c.get(k,'').strip().lower() in UNKNOWN or any(w in c.get(k,'').lower() for w in ('未核实','未披露','not specify','unspecified'))]
        if conflicts and metric=='purchase_cost':
            state='reference_only';reasons.append('存在不同报价，但时间、销售方或优惠资格未完整核实；并列保留，不认定为同一成交条件下的矛盾。');conflicts=[]
        elif conflicts:state='conflict';reasons.append('同一商品、同一口径存在不同数值，未平均或挑选。')
        elif missing:
            state='missing'
            reasons.append('其他商品缺少相同配置及条件的报价，不能将价差认定为优惠。' if metric=='purchase_cost' else '部分商品缺少这一口径的证据。')
        elif g['series']:state='reference_only';reasons.append('能效图按来源的测试子项与数据版本分组，不用于推断整机实际表现。' if metric.startswith('soc_efficiency_') else '曲线按单条原始记录展示，尚未建立跨商品统一测试条件。')
        elif (len(present)>1 and not missing_conditions and g['unit']=='min' and _matched_lab(metric, c)
              and all(by_id[r['evidence_ref']['evidence_id']]['evidence_type']=='media_report' for r in records)):
            state='comparable';reasons.append('极客湾同一测试、版本与必要条件已对齐。只比较所测样机。')
        elif metric in PHYSICAL and g['block_comparable'] and len(present)>1 and all(by_id[r['evidence_ref']['evidence_id']]['evidence_type']=='manufacturer_spec' for r in records):
            state='comparable';reasons.append('同品类官网物理参考字段、单位及来源范围通过现有规则校验。')
        else:
            state='reference_only'
            if metric=='purchase_cost':reasons.append('报价的时点、资格、税费或优惠条件未完整核实，不能据此认定最低到手价。')
            elif metric in OFFICIAL_FIELDS:reasons.append('厂商公布的技术规格，不是独立测试；该项不评价整机体验。')
            elif metric in LAB_FIELDS:reasons.append('仅代表所列样机和原文方法；不会推广到未核实的销售配置，或与其他实验协议合并。')
            elif metric in PHYSICAL:reasons.append('配置、地区或品类范围尚未满足统一比较条件。')
            else:reasons.append('记录已按媒体、协议、版本和条件分组，完整实验条件尚未核实。')
        if len(targets)==1 and not conflicts:state='reference_only';reasons.append('当前只有一个购买对象，不产生跨商品优劣结论。')
        gid='audit_'+hashlib.sha256(json.dumps(key,ensure_ascii=False).encode()).hexdigest()[:18]
        if missing_conditions:reasons.append('仍待核实：'+'、'.join(missing_conditions)+'。')
        groups.append(dict(group_id=gid,metric_id=metric,title='充电输入能量曲线（独立记录）' if metric=='charging_input_energy' else g['title'],unit=g['unit'],status=state,reasons=reasons,conditions=c,missing_conditions=missing_conditions,missing_alternative_ids=missing,conflicting_alternative_ids=sorted(conflicts),records=records))
        if state in ('missing','conflict') or missing_conditions:
            action='provide_review_link' if metric!='purchase_cost' else 'add_screenshot'
            actions.append(dict(action_id=gid+'_supplement',kind=action,group_id=gid,alternative_ids=sorted(set(missing)|set(conflicts)) or sorted(present),message='补充相同型号、同一测试口径的资料。' if action=='provide_review_link' else '补充报价截图并核对容量、价格类型和优惠条件。',automatic=False))
    if not groups or not any(g['metric_id']=='purchase_cost' for g in groups):
        actions.append(dict(action_id='missing_price',kind='add_screenshot',group_id=None,alternative_ids=sorted(targets),message='当前没有适用价格证据，可补充商品报价截图。',automatic=False))
    if any(i.get('retryable') for i in task.get('audit_issues',[])):
        actions.append(dict(action_id='retry_sources',kind='refresh_sources',group_id=None,alternative_ids=[],message='来源暂时失败，可以重试；遇到登录或验证码时需用户处理。',automatic=False))
    counts={k:sum(g['status']==k for g in groups) for k in ('comparable','reference_only','conflict','missing')}
    return dict(task_id=result['task_id'],run_id=result['run_id'],task_revision=result['task_revision'],result_id=result['result_id'],rules_version=VERSION,groups=groups,counts=counts,actions=actions,automatic_agent=False,notices=['不同协议、系统版本、币种或价格类型分组保留；同数值不代表同口径。','补查清单为规则生成的建议，不会自动发起网站请求或执行购买。'])
