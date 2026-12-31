"""Evidence-backed comparison. No invented scores or automatic variant equivalence."""
from decimal import Decimal
import json
import models as m
from .common import uid, digest, issue, utcnow, stamp
from .identification import CAPACITY_FIELDS,metric_applicable,VERSION
from .media_data import MEDIA_FIELDS
from .category_specs import FIELDS as CATEGORY_FIELDS
from .evidence_audit import measurement_context,normalized,build_audit
from .professional_coverage import coverage_block, professional_scope
from .independent_labs import LAB_FIELDS
from .socpk_efficiency import METRIC_PREFIX, OFFICIAL_CHIP_FIELD

MODEL_FIELDS={'carry_weight','width','height','depth','thickness','screen_size'}
RULES_VERSION='aligned-evidence-1.2.0'


def chipset_curves(curves, alternatives, labels):
    candidates = {}
    for (pid, metric, _), rec in curves.items():
        if not metric.startswith(METRIC_PREFIX):
            continue
        context = {row["key"]: row["value"]["value"] for row in rec["conditions"]}
        if context.get("publisher") != "极客湾 SOCPK" or not context.get("dataset_version") or not context.get("test_protocol"):
            continue
        value = rec["value"]
        key = (metric, context["test_protocol"], context["dataset_version"], value["x_unit"], value["y_unit"])
        candidates.setdefault(key, {}).setdefault(pid, []).append((rec, context))
    blocks = []
    for key, machines in candidates.items():
        metric, protocol, version, x_unit, y_unit = key
        series, details = [], []
        for alt in alternatives:
            if len(alt["items"]) != 1 or alt["items"][0]["quantity"] != 1:
                continue
            samples = machines.get(alt["items"][0]["product_id"], [])
            # Conflicting published series for one chip/test stay out of the shared axes.
            if len(samples) != 1:
                continue
            rec, context = samples[0]
            series.append(dict(alternative_id=alt["alternative_id"], points=rec["value"]["points"],
                value_type="media_report", basis=dict(kind="evidence", refs=[
                    dict(evidence_id=rec["evidence_id"], version=rec["version"])])))
            details.append(f'{alt["label"]}：{context.get("chipset", "已核对芯片")}，{context.get("sample_format", "见原页")}')
        if series:
            note = ("。".join(details)[:160] + "。同一发布者、同一测试子项及同一数据版本。"
                "横轴为测试样机主板功耗，纵轴为该项目得分。"
                "芯片样机结果不能代替选中手机的温度、续航或游戏帧率。")
            blocks.append(dict(block_id="chip_curve_"+digest("|".join(key))[:16],
                type="series_chart", metric_id=metric, title=labels.get(metric, protocol),
                x_axis=dict(label="主板功耗", unit=x_unit), y_axis=dict(label="测试得分", unit=y_unit),
                comparability="comparable" if len(series)>1 else "unknown", conditions_note=note,
                series=series))
    return blocks


def build_comparison(task,alternatives,evidence,problems,profiles,associations,facts,audit_sink=None):
    target_ids={a['items'][0]['product_id'] for a in alternatives if len(a['items'])==1 and a['items'][0]['quantity']==1}
    by_id={e['evidence_id']:e for e,_ in evidence};labels={e['metric_id']:label for e,label in evidence}
    title_refs={}
    capacity_records={}
    for e,_ in evidence:
        if e['metric_id']=='listing_title':title_refs.setdefault(e['product_id'],[]).append(dict(evidence_id=e['evidence_id'],version=e['version']))
        if e['metric_id'] in CAPACITY_FIELDS and e['product_id'] in target_ids and e['value']['kind']=='text':
            capacity_records.setdefault((e['product_id'],e['metric_id']),[]).append(e)
    bound={};curves={};accepted=set();issues=list(problems);bindings=[]
    def bind(pid,e):
        allowed, why = professional_scope(profiles.get(pid),e,LAB_FIELDS)
        if not allowed:
            issues.append(issue('scope_mismatch', why));return
        bindings.append((pid,e['evidence_id']))
        value,converted=normalized(e)
        e={**e,'value':value,'unit_converted':converted}
        unit=e['value'].get('unit') or e['value'].get('currency')
        accepted.add(e['evidence_id'])
        if e['value']['kind']=='series':
            curves[(pid,e['metric_id'],e['evidence_id'])]=e;return
        # Keep independent publishers/protocols in separate chart groups.
        context=measurement_context(e)
        if unit:bound.setdefault((pid,e['metric_id'],unit,context),[]).append(e)
    for e,_ in evidence:
        pid=e['product_id']
        if pid not in target_ids:continue
        profile=profiles.get(pid);fact=facts.get(e['evidence_id'])
        if profile and fact and not metric_applicable(profile,fact)[0]:
            issues.append(issue('scope_mismatch','机身物理规格不作为镜头套装总量，相关对比项保持缺失。'));continue
        bind(pid,e)
    links={}
    for a in associations:
        if a['decision'] not in ('model_reference','exact_variant'):continue
        target=a['target_product_id'];source=a['source_product_id'];links.setdefault(target,[]).append(a)
        if target not in target_ids:continue
        profile=profiles.get(target)
        for e,_ in evidence:
            if e['product_id']!=source or e['source'].get('source_id')!=a['document_id']:continue
            if e['metric_id']=='listing_title':accepted.add(e['evidence_id']);continue
            fact=facts.get(e['evidence_id'])
            if e['metric_id']=='ram_gb' and e['evidence_type']=='media_report' and fact and profile and profile.brand=='Apple':
                capacity_records.setdefault((target,'ram_gb'),[]).append(e)
                accepted.add(e['evidence_id'])
                continue
            if (e['metric_id'] not in MODEL_FIELDS|MEDIA_FIELDS|set(CATEGORY_FIELDS)|set(LAB_FIELDS)|{OFFICIAL_CHIP_FIELD}
                and not e['metric_id'].startswith(METRIC_PREFIX)) or not fact or not profile:continue
            usable,reason=metric_applicable(profile,fact)
            if not usable:
                issues.append(issue('scope_mismatch',reason));continue
            bind(target,e)
    refs=[dict(evidence_id=eid,version=by_id[eid]['version']) for eid in by_id if eid in accepted]
    claims=[dict(text=f'本次对照{len(alternatives)}个购买对象，关联{sum(len(v) for v in links.values())}条官网或媒体参考。价格为公开标价，实测按条件分列；缺失数据保持缺失。',evidence_refs=refs,scope='已识别机型的来源关联；未验证全部SKU配置或购买优劣')]
    if task['constraints_json'].get('budget'):claims.append(dict(text='预算已保存；未核实报价及优惠条件，不据标价断言预算内或最划算。',evidence_refs=[],scope='预算适用条件未核实'))
    blocks=[dict(block_id='summary',type='summary',title='资料核对结果',claims=claims)]
    if capacity_records or any(p and (p.status=='identified' or CAPACITY_FIELDS.keys() & p.attributes.keys())
                               for pid,p in profiles.items() if pid in target_ids):
        rows=[]
        fields=[('brand','品牌'),('model','规范型号'),('model_number','机型编号'),*CAPACITY_FIELDS.items(),
                ('sales_region','销售版本'),('bundle','购买范围'),('reference_status','参考资料关联')]
        chip_by_product={}
        for pid,eid in set(bindings):
            row=by_id[eid]
            if row["metric_id"]==OFFICIAL_CHIP_FIELD and row["evidence_type"]=="manufacturer_spec" and row["value"]["kind"]=="text":
                chip_by_product.setdefault(pid, []).append(row)
        if chip_by_product:
            fields.insert(2,(OFFICIAL_CHIP_FIELD,"搭载芯片"))
        for field,label in fields:
            cells=[]
            for alt in alternatives:
                pid=alt['items'][0]['product_id'];profile=profiles.get(pid);basis_refs=title_refs.get(pid,[])
                if field==OFFICIAL_CHIP_FIELD:
                    chips=chip_by_product.get(pid,[])
                    values={record["value"]["value"] for record in chips}
                    if len(values)==1:
                        cells.append(dict(alternative_id=alt["alternative_id"], value=dict(kind="text",value=next(iter(values))),
                            value_type="manufacturer_spec", basis=dict(kind="evidence",refs=[
                                dict(evidence_id=row["evidence_id"],version=row["version"]) for row in chips])))
                        continue
                value=getattr(profile,field,None) if profile and field in ('brand','model') else profile.attributes.get(field) if profile else None
                if field=='reference_status' and basis_refs:
                    value=f'{len(links.get(pid,[]))}条机型参考' if links.get(pid) else '未关联，保留现有来源'
                if value=='body_only':value='仅机身'
                elif value=='lens_kit':value='含镜头套装'
                elif value=='ambiguous':value=None
                if field in CAPACITY_FIELDS:
                    direct=capacity_records.get((pid,field),[]) if pid in target_ids and len(alt['items'])==1 and alt['items'][0]['quantity']==1 else []
                    explicit={record['value']['value'] for record in direct}
                    if value is not None and basis_refs:
                        explicit.add(value)
                    unresolved = profile and profile.attributes.get(field.replace('_gb', '_status')) == 'ambiguous'
                    if len(explicit)>1 or unresolved:
                        cells.append(dict(alternative_id=alt['alternative_id'],
                            value=dict(kind='missing',reason='unknown',explanation='该配置的容量记录不一致。'),
                            value_type='calculated',basis=dict(kind='unavailable',explanation='来源数值冲突')))
                        continue
                    if direct:
                        refs_for_capacity = [dict(evidence_id=e['evidence_id'],version=e['version']) for e in direct]
                        is_reference = all(e['evidence_type']=='media_report' for e in direct)
                        basis = dict(kind='calculation',method_id='ifixit_model_ram',method_version='1.0.0',
                                     input_refs=refs_for_capacity) if is_reference else dict(kind='evidence',refs=refs_for_capacity)
                        cells.append(dict(alternative_id=alt['alternative_id'],value=direct[0]['value'],
                            value_type='calculated' if is_reference else direct[0]['evidence_type'],basis=basis))
                        continue
                    if len(alt['items'])!=1 or alt['items'][0]['quantity']!=1:
                        value=None
                cells.append(dict(alternative_id=alt['alternative_id'],value=dict(kind='text',value=str(value)) if value is not None and basis_refs else dict(kind='missing',reason='unknown',explanation='来源尚未明确该项，未猜选配置。'),
                    value_type='calculated',basis=dict(kind='calculation',method_id='normalize_product_identity',method_version=VERSION,input_refs=basis_refs) if value is not None and basis_refs else dict(kind='unavailable',explanation='缺少可引用的身份字段')))
            rows.append(dict(capability_id=field,label=label,cells=cells))
        blocks.append(dict(block_id='identity_comparison',type='capability_matrix',title='商品身份与配置差异',rows=rows))
    keys=list(dict.fromkeys((metric,unit,context) for pid,metric,unit,context in bound))
    context_blocks = {}
    for metric,unit,context in keys:
        data=[];chosen=[]
        for alt in alternatives:
            item=alt['items'][0] if len(alt['items'])==1 and alt['items'][0]['quantity']==1 else None
            matches=bound.get((item['product_id'],metric,unit,context),[]) if item else []
            values={json.dumps(e['value'],sort_keys=True) for e in matches}
            selected=matches[0] if len(values)==1 else None
            all_refs=[dict(evidence_id=e['evidence_id'],version=e['version']) for e in matches]
            if len(values)>1:issues.append({**issue('conflicting_evidence','同一对象的'+labels.get(metric,metric)+'存在不同来源数值，未平均或选取其中一个。'),'evidence_refs':all_refs})
            data.append(dict(alternative_id=alt['alternative_id'],value=selected['value'] if selected else dict(kind='missing',reason='unavailable',explanation='字段缺失、口径冲突或不适用于所选套装。'),
                value_type=selected['evidence_type'] if selected else 'model_estimate',basis=dict(kind='evidence',refs=all_refs) if selected else dict(kind='unavailable',explanation='缺少唯一且适用的证据')))
            if selected and selected.get('unit_converted'):
                data[-1].update(value_type='calculated',basis=dict(kind='calculation',method_id='normalize_measurement_unit',method_version='1.0.0',input_refs=all_refs))
            if selected:chosen.append(selected)
        categories={profiles[pid].category for pid in target_ids if pid in profiles}
        region_uncertain=any(profiles[pid].attributes.get('sales_region') for pid in target_ids if pid in profiles)
        comparable=(len(alternatives)>=2 and len(chosen)==len(alternatives) and len(categories)==1 and None not in categories and metric in MODEL_FIELDS and not region_uncertain
                    and all(e['evidence_type']=='manufacturer_spec' for e in chosen))
        comparison='comparable' if comparable else 'not_comparable' if len(categories)>1 else 'unknown'
        title=('官网机型参考 · ' if chosen and all(e['evidence_type']=='manufacturer_spec' for e in chosen) else '')+labels.get(metric,metric)
        note='官网参考值仅适用于所标机型/组件，不代表全部销售版本实测。套装总量、报价与测试条件未核实项不生成排名。'
        if metric in CATEGORY_FIELDS:note=CATEGORY_FIELDS[metric][3]+'。本页面以证据为参考，不据此计算体验排名。'
        if metric=='purchase_cost':
            note='按报价性质和已知配置分列。容量、销售方、优惠资格及采集时间都需要核对，价差不代表优惠。'
            if chosen:
                terms={c['key']:c['value'].get('value') for c in chosen[0]['conditions']}
                title=terms.get('price_kind') or terms.get('quote_kind') or '报价记录'
                if terms.get('storage_gb'):
                    ram=terms.get('ram_gb')
                    title+=' · '+(ram+'GB+' if ram else '')+terms['storage_gb']+'GB'
        if metric in MEDIA_FIELDS:note='媒体正文报告的实验室实测，单位分钟；主动降噪开/关分列，来源、音量、样机和固件见证据。未核实完整测试协议时不判定可比或生成排名；不同来源数值冲突时保留缺失。'
        if metric in ('battery_runtime_socpk_5','charging_duration_full'):note='极客湾公开整机测试记录；测试项目、系统版本及充电器条件见证据。与其他媒体协议或不同版本不合并，机型测试不代表所有容量/地区SKU。'
        if metric in LAB_FIELDS and chosen:
            terms={c['key']:c['value'].get('value','') for c in chosen[0]['conditions']}
            title=str(terms.get('publisher','独立测评'))+' · '+title
            note=(LAB_FIELDS[metric][3]+'。测评样机：'+terms.get('tested_model','未披露')+'；配置：'+terms.get('test_configuration','未披露')+'。仅展示原文测量，不推广到其他配置或跨协议排序。')[:300]
        if metric in MEDIA_FIELDS and chosen:
            cs={c['key']:c['value'].get('value') for c in chosen[0]['conditions']}
            title=str(cs.get('publisher','媒体'))+' · '+title
            if cs.get('system_version'):title+=' · '+str(cs['system_version'])
        blocks.append(dict(block_id='metric_'+digest(metric+'|'+unit+'|'+context)[:16],type='metric_comparison',title=title[:300],metric_id=metric,unit=unit,comparability=comparison,
            conditions_note=note,data=data))
        context_blocks[(metric,unit,context)] = blocks[-1]
        if comparable and len(data)==2 and all(d['value']['kind']=='number' for d in data):
            delta=abs(Decimal(str(data[0]['value']['value']))-Decimal(str(data[1]['value']['value'])))
            claims.append(dict(text=labels.get(metric,metric)+'的官网参考值相差'+format(delta.normalize(),'f')+' '+unit+'；差值不代表体验优劣。',evidence_refs=[r for d in data for r in d['basis'].get('refs',d['basis'].get('input_refs',[]))],scope='程序计算两个机型标称物理值的绝对差'))
    for (pid,metric,eid),e in curves.items():
        if metric.startswith(METRIC_PREFIX):
            continue
        alt=next((a for a in alternatives if len(a['items'])==1 and a['items'][0]['product_id']==pid),None)
        if alt is None:continue
        v=e['value'];ref=dict(evidence_id=eid,version=e['version'])
        blocks.append(dict(block_id='curve_'+digest(pid+'|'+eid)[:16],type='series_chart',metric_id=metric,title=(alt['label']+' · '+labels.get(metric,metric))[:300],
            x_axis=dict(label='充电时间',unit=v['x_unit']),y_axis=dict(label='电源端输入能量',unit=v['y_unit']),comparability='comparable',
            conditions_note='单条来源记录独立展示；输入能量含电路损耗，不是电池可用容量、瞬时功率或跨机型排名。测试版本与充电器条件见证据。',
            series=[dict(alternative_id=alt['alternative_id'],points=v['points'],value_type='media_report',basis=dict(kind='evidence',refs=[ref]))]))
    blocks.extend(chipset_curves(curves, alternatives, labels))
    coverage = coverage_block(alternatives, profiles, blocks, by_id, LAB_FIELDS)
    if coverage:blocks.append(coverage)
    issues.append(issue('coverage_partial','仅使用本次核实且可溯源的资料。厂商标称、同型号样机实验、同芯片测试分开列示；没有匹配数值不代表产品性能为零。售价优惠资格和未披露测试条件仍需核实。'))
    if not any(k[1]=='purchase_cost' for k in bound):issues.append(issue('price_missing','没有取得适用报价，价格保持缺失。'))
    # Deduplicate repeated scope warnings without discarding conflicting evidence refs.
    seen=set();unique=[]
    for entry in issues:
        fingerprint=json.dumps(entry,sort_keys=True,ensure_ascii=False)
        if fingerprint not in seen:seen.add(fingerprint);unique.append(entry)
    blocks.append(dict(block_id='source_issues',type='evidence_issues',title='来源、冲突与缺失',issues=unique))
    ocr_versions=sorted({c['value']['value'] for e,_ in evidence if e['source']['kind']=='asset' for c in e['conditions'] if c['key']=='ocr_model_version'})
    result=dict(result_id=uid('result'),task_id=task['task_id'],task_revision=task['revision'],run_id=task['run_id'],schema_version=1,quality='partial',alternatives=alternatives,blocks=blocks,evidence_refs=refs,
        model_version=('pretrained-ocr:'+','.join(ocr_versions))[:300] if ocr_versions else 'none-deterministic-extraction',rules_version=RULES_VERSION,created_at=stamp(utcnow()))
    wire=m.Result.model_validate(result).model_dump(mode='json')
    if audit_sink is not None:audit_sink.update(build_audit({**task,'audit_issues':problems},wire,[e for e,_ in evidence],bindings,context_blocks))
    return wire
