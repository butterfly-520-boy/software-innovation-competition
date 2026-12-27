"""Dynamic source acquisition -> structured evidence -> versioned visual result."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import redis
from sqlalchemy import select, insert, update, delete

import models as m
from . import schema as s
from .config import Settings
from .repository import ADDED_COMPARISON_LINKS, COMPARISON_LIMIT, REMOVED_PRODUCTS, Repository, BackendError, digest, uid, utcnow, stamp, issue
from .sources import SourceCollector, ParsedSource, Fact, normalize_url, text_urls, PARSER_VERSION, POLICIES
from .identification import CAPACITY_FIELDS,identify,listing_identity,match_identity,metric_applicable,display_label,VERSION as IDENTITY_VERSION
from .discovery import OfficialDiscovery,Discovery
from .media_discovery import MediaDiscovery
from .socpk_data import SOCPKProvider
from .socpk_efficiency import OFFICIAL_CHIP_FIELD, SOCPKChipEfficiency
from .apple_store_price import discover_store_price
from .dji_store_price import discover_dji_store_price
from .iphone_memory import iphone_ram_reference
from .review_library import supplemental_reviews
from .public_data import PublicArtifact
from .ocr_engine import LocalOCR,canonical_image
from .storefront import jd_ranked_identities


def meta(data): return dict(data=data,meta=dict(data_mode='live',request_id=uid('request')))


class Backend:
    def __init__(self,settings=None,collector=None,discovery=None,media_discovery=None,socpk_provider=None):
        self.settings=settings or Settings.load()
        self.repo=Repository(self.settings)
        self.redis=redis.Redis.from_url(self.settings.redis_url,decode_responses=True,socket_connect_timeout=3,socket_timeout=3)
        self.collector=collector or SourceCollector()
        self.discovery=discovery or OfficialDiscovery(self.fetch_index)
        self.media_discovery=media_discovery or MediaDiscovery(self.fetch_index)
        self.socpk=socpk_provider or SOCPKProvider(self.fetch_public)
        self.chip_efficiency=SOCPKChipEfficiency(self.fetch_public)
        self.ocr=LocalOCR()

    def close(self):
        self.redis.close(); self.repo.engine.dispose()

    @property
    def queue(self): return self.settings.namespace+':runs'

    def enqueue(self,runid):
        # Queue contains IDs only, no arbitrary Python function/pickle execution.
        self.redis.lpush(self.queue,runid)

    def dispatch(self): return self.repo.dispatch(self.enqueue)

    def notify(self):
        try: self.dispatch()
        except redis.RedisError: pass # Durable MySQL outbox will be picked up by worker.

    def _path(self,key):
        root=self.settings.data_dir.resolve(); path=(root/key).resolve()
        if not path.is_relative_to(root): raise ValueError('Invalid storage path')
        return path

    def _write_raw(self,raw,prefix='snapshots'):
        sha=hashlib.sha256(raw).hexdigest(); key=prefix+'/'+sha+'.bin'; path=self._path(key)
        path.parent.mkdir(parents=True,exist_ok=True)
        if not path.exists():
            try:
                with path.open('xb') as f: f.write(raw)
            except FileExistsError: pass
        return sha,key

    def collect(self,url,title=None,force=False):
        canonical=normalize_url(url); key=self.settings.namespace+':source:'+digest(canonical)
        cached=None
        try: cached=None if force else self.redis.get(key)
        except redis.RedisError: pass
        if cached:
            try:
                cached=json.loads(cached); path=self._path(cached['storage_key']); raw=path.read_bytes()
                if hashlib.sha256(raw).hexdigest()!=cached['snapshot_sha256']: raise ValueError('Corrupt cache snapshot')
                from .sources import parse_source
                parsed=parse_source(cached['final_url'],raw,title)
                parsed.collected_at=cached['collected_at']
                return parsed
            except (ValueError,KeyError,OSError,TypeError):
                try: self.redis.delete(key)
                except redis.RedisError: pass
        parsed=self.collector.collect(canonical,title)
        parsed.collected_at=stamp(utcnow())
        if parsed.raw is not None and parsed.status in ('parsed','metadata_only'):
            sha,storage=self._write_raw(parsed.raw)
            payload=json.dumps(dict(storage_key=storage,snapshot_sha256=sha,final_url=parsed.url,collected_at=parsed.collected_at))
            ttl={'manufacturer':86400,'retailer':300,'media':3600}.get(parsed.source_kind,300)
            try: self.redis.setex(key,ttl,payload)
            except redis.RedisError: pass
        return parsed

    def fetch_index(self,url,force=False):
        cache_key=self.settings.namespace+':official-index:'+digest(url)
        try:
            saved=None if force else self.redis.get(cache_key)
            if saved:
                saved=json.loads(saved);raw=self._path(saved['key']).read_bytes()
                if hashlib.sha256(raw).hexdigest()==saved['sha']:return raw,saved['sha'],saved['key']
        except (redis.RedisError,ValueError,KeyError,OSError):pass
        raw,final=self.collector.transport(url)
        if not raw or len(raw)>3_000_000:raise ValueError('Invalid official index')
        sha,key=self._write_raw(raw,'official-indexes')
        try:self.redis.setex(cache_key,21600,json.dumps(dict(key=key,sha=sha)))
        except redis.RedisError:pass
        return raw,sha,key

    def fetch_public(self,url,force=False,max_age_seconds=3600):
        canonical=normalize_url(url);cache_key=self.settings.namespace+':public-artifact:'+digest(canonical)
        try:
            cached=None if force else self.redis.get(cache_key)
            if cached:
                saved=json.loads(cached)
                age=(datetime.now(timezone.utc)-datetime.fromisoformat(saved['collected_at'])).total_seconds()
                if 0 <= age <= max_age_seconds:
                    raw=self._path(saved['storage_key']).read_bytes()
                    if hashlib.sha256(raw).hexdigest()==saved['sha256']:
                        return PublicArtifact(saved['url'],raw,saved['sha256'],saved['storage_key'],saved['collected_at'])
        except (redis.RedisError,ValueError,KeyError,OSError,TypeError):pass
        raw,final=self.collector.transport(canonical)
        if not raw or len(raw)>3_000_000:raise ValueError('Invalid public artifact')
        sha,key=self._write_raw(raw,'public-artifacts');observed=stamp(utcnow())
        saved=dict(url=final,sha256=sha,storage_key=key,collected_at=observed)
        try:self.redis.setex(cache_key,3600,json.dumps(saved))
        except redis.RedisError:pass
        return PublicArtifact(final,raw,sha,key,observed)

    def extract_ocr(self,owner,assetid,taskid=None):
        from .ocr_data import candidates_from_lines
        if taskid:self.repo.get_task(owner,taskid)
        asset=self.repo.asset_for(owner,assetid)
        existing=self.repo.ocr_report(owner,assetid,taskid=taskid,required=False)
        if existing:return existing
        image,preview=canonical_image(self._path(asset['storage_key']).read_bytes())
        lines,model=self.ocr.recognize(image)
        sha,preview_key=self._write_raw(preview,'previews/'+owner)
        candidates,model_text,model_line,notices=candidates_from_lines(lines)
        report=dict(asset_id=assetid,revision=1,state='pending_review',image_width=image.width,image_height=image.height,lines=lines,candidates=candidates,
            suggested_model_text=model_text,model_line_id=model_line,model_version=model,inference_location='local_backend_cpu',inference_offline=True,
            original_sha256=asset['sha256'],preview_sha256=sha,preview_storage_key=preview_key,created_at=stamp(utcnow()),review=None,notices=notices)
        return self.repo.store_ocr(owner,assetid,report,taskid)

    def process(self,task):
        # All network operations happen outside MySQL transactions/row locks.
        records=[]; seen=set(); extra_issues=[]
        refs=[i['payload']['product_id'] for i in task['inputs'] if i['kind']=='product_ref']+[i['product_id'] for a in task['alternatives'] for i in a['items']]
        queries=[i['payload']['text'] for i in task['inputs'] if i['kind']=='query']
        derived=self.repo.indexed_sources(refs,queries)
        for index,source in enumerate(task['inputs']):
            if source['kind']=='link':
                url=normalize_url(source['payload']['url'])
                if url in seen: continue
                seen.add(url)
                parsed=self.collect(url,source['payload'].get('shared_title'),force=task.get('reason')=='refresh')
                records.append((index,parsed))
            elif source['kind']=='asset_ref':
                asset=self.repo.asset_for(task['guest_session_hash'],source['payload']['asset_id'])
                report=self.repo.ocr_internal(task['guest_session_hash'],asset['asset_id'],source['payload'].get('ocr_revision'))
                if report and report['state']=='reviewed' and source['payload'].get('ocr_revision') is not None:
                    from .ocr_data import reviewed_source
                    parsed=reviewed_source(report,asset)
                else:
                    parsed=ParsedSource('',None,'asset','awaiting_extraction','截图已保存；'+('识别候选已准备，请核对型号和价格类型后再用于分析。' if report else '请先进行OCR识别与用户核对。'))
                    parsed.asset_id=asset['asset_id'];parsed.ocr_revision=report['revision'] if report else None;parsed.sha256=asset['sha256']
                records.append((index,parsed))
            elif source['kind'] in ('query','text'):
                for url in text_urls(source['payload']['text']):
                    if url not in seen and len(seen)<20:
                        seen.add(url); records.append((index,self.collect(url,force=task.get('reason')=='refresh')))
        for url in derived:
            if url not in seen and len(seen)<20:
                seen.add(url); records.append((0,self.collect(url,force=task.get('reason')=='refresh')))
        unresolved = {parsed.external_id: index for index, parsed in records
                      if parsed.platform == 'jd' and parsed.external_id and not parsed.title}
        for sku, parsed in jd_ranked_identities(self, unresolved, force=task.get('reason')=='refresh').items():
            records.append((unresolved[sku], parsed))
        for _,parsed in records:
            parsed.identity=listing_identity(parsed)
        attempts=[];extra=0
        attempted_models=set()
        present_models={p.identity.model_key for _,p in records if p.identity.status=='identified'}
        for input_index, item in enumerate(task['inputs']):
            if item['kind']!='query':
                continue
            requested=identify(item['payload']['text'])
            if requested.status!='identified' or requested.model_key in present_models|attempted_models:
                continue
            if len(attempted_models)>=2:
                break
            attempted_models.add(requested.model_key)
            attempt=self.discovery.discover(requested,force=task.get('reason')=='refresh')
            attempts.append((-1,attempt))
            matched=False
            for url in attempt.candidates[:1]:
                parsed=self.collect(url,force=task.get('reason')=='refresh');parsed.origin='query_discovery'
                parsed.identity=listing_identity(parsed)
                matched=parsed.identity.status=='identified' and parsed.identity.model_key==requested.model_key
                if not matched:
                    parsed.title=None;parsed.facts=[];parsed.status='missing_data';parsed.message='发现页面与请求机型不一致，未采用其字段。'
                    parsed.identity=identify(None)
                records.append((input_index,parsed))
            if requested.attributes:
                extra_issues.append(issue('query_variant_unverified','名称搜索返回机型参考，容量及地区等配置尚未验证为具体SKU。'))
            if not matched and requested.category=='phone':
                found,lookups=self.socpk.discover(requested,force=task.get('reason')=='refresh')
                first_idx=len(records)
                for offset,parsed in enumerate(found):
                    parsed.origin='query_discovery' if offset==0 else 'media_discovery'
                    if offset:parsed.for_records=[first_idx]
                    records.append((input_index,parsed))
                attempts.extend((first_idx if found else -1,a) for a in lookups)
        initial_count=len(records)
        ram_by_model = {}
        for target_idx, (input_index, target) in enumerate(records[:initial_count]):
            identity = target.identity
            if identity.brand != 'Apple' or identity.category != 'phone' or not identity.model_key:
                continue
            if identity.attributes.get('ram_gb') or identity.attributes.get('ram_status') or any(
                fact.key == 'ram_gb' for fact in target.facts
            ):
                continue
            if identity.model_key not in ram_by_model:
                if len(ram_by_model) >= 2:
                    continue
                reference = iphone_ram_reference(identity, self.fetch_public, force=task.get('reason')=='refresh')
                ram_by_model[identity.model_key] = reference
                if reference:
                    records.append((input_index, reference))
            reference = ram_by_model[identity.model_key]
            if reference:
                reference.for_records.append(target_idx)
        for target_idx in range(initial_count):
            target=records[target_idx][1]
            if target.source_kind=='manufacturer' or target.identity.status!='identified':continue
            supplied=[p for _,p in records[:initial_count] if p.source_kind=='manufacturer' and p.identity.model_key==target.identity.model_key]
            if supplied:
                attempts.append((target_idx,Discovery('provided','用户已提供对应型号官网资料，直接核对。',target.identity.model_key,candidates=[p.url for p in supplied])));continue
            attempt=self.discovery.discover(target.identity,force=task.get('reason')=='refresh');attempts.append((target_idx,attempt))
            for url in attempt.candidates:
                existing=next((p for _,p in records if p.url==url),None)
                if existing:
                    if target_idx not in existing.for_records:existing.for_records.append(target_idx)
                    continue
                if extra>=4:
                    extra_issues.append(issue('discovery_limit','本次自动补查最多4个官方页面，其余候选已记录。'));break
                parsed=self.collect(url,force=task.get('reason')=='refresh');parsed.origin='official_discovery';parsed.for_records=[target_idx]
                parsed.identity=listing_identity(parsed)
                records.append((records[target_idx][0],parsed));extra+=1
        media_targets=set();media_extra=0
        for target_idx in range(min(len(records),initial_count or len(records))):
            target=records[target_idx][1]
            if target.source_kind=='media' or target.identity.status!='identified' or target.identity.category!='headphones':continue
            if target.identity.model_key in media_targets:continue
            if media_extra>=2:
                extra_issues.append(issue('media_discovery_limit','本次最多自动补查2篇媒体测评，其余可手动补充。'));break
            media_targets.add(target.identity.model_key)
            supplied=[p for _,p in records if p.source_kind=='media' and p.identity.model_key==target.identity.model_key]
            if supplied:continue
            attempt=self.media_discovery.discover(target.identity,force=task.get('reason')=='refresh')
            attempt.provider='soundguys';attempts.append((target_idx,attempt))
            for url in attempt.candidates[:1]:
                if media_extra>=2:break
                parsed=self.collect(url,force=task.get('reason')=='refresh');parsed.origin='media_discovery';parsed.for_records=[target_idx]
                parsed.identity=identify(parsed.title,parsed.brand,parsed.category,parsed.model_hint,parsed.source_kind)
                records.append((records[target_idx][0],parsed));media_extra+=1
        # Whole-device Chinese lab data is an additional provider, independent of
        # the headphone article provider. Never attach component/SoC curves to phones.
        phone_targets=set()
        for target_idx in range(initial_count or len(records)):
            target=records[target_idx][1]
            if (target.source_kind=='media' and not target.video_metadata) or target.identity.status!='identified' or target.identity.category!='phone':continue
            if target.identity.model_key in phone_targets:continue
            if len(phone_targets)>=2:
                extra_issues.append(issue('socpk_limit','本次最多自动补查2个整机型号，其余可分批查询。'));break
            phone_targets.add(target.identity.model_key)
            found,lookups=self.socpk.discover(target.identity,force=task.get('reason')=='refresh')
            attempts.extend((target_idx,lookup) for lookup in lookups)
            for parsed in found:
                parsed.for_records=[target_idx];records.append((records[target_idx][0],parsed))
            for parsed in supplemental_reviews(self.collect,target.identity,force=task.get('reason')=='refresh'):
                if any(existing.url==parsed.url for _,existing in records):
                    continue
                parsed.origin='media_discovery'
                parsed.for_records=[target_idx]
                records.append((records[target_idx][0],parsed))
        # Recording URLs come from published test rows, not broad keyword guesses.
        recording_count=0
        for _,lab in list(records):
            for url in lab.related_videos:
                if recording_count>=2:break
                if any(p.url==url for _,p in records):continue
                parsed=self.collect(url,force=task.get('reason')=='refresh');parsed.origin='media_discovery';parsed.for_records=list(lab.for_records)
                parsed.identity=identify(parsed.title,parsed.brand,parsed.category,parsed.model_hint,parsed.source_kind)
                if parsed.video_metadata:parsed.video_metadata['discovered_from']=lab.url
                records.append((0,parsed));recording_count+=1
        efficiency_targets = {}
        inspected_chip_models = set()
        for ix, (_, target) in enumerate(records[:initial_count]):
            identity = target.identity
            if (identity.category != "phone" or identity.status != "identified"
                or target.source_kind not in ("manufacturer", "retailer") or identity.model_key in inspected_chip_models):
                continue
            inspected_chip_models.add(identity.model_key)
            sources = [parsed for _, parsed in records if parsed.source_kind == "manufacturer"
                       and parsed.identity.model_key == identity.model_key and parsed.identity.status == "identified"
                       and (parsed is target or "sales_region" not in identity.attributes)]
            names = {fact.value["value"] for parsed in sources for fact in parsed.facts
                     if fact.key == OFFICIAL_CHIP_FIELD and fact.value["kind"] == "text"}
            if len(names) == 1:
                chip, = names
                efficiency_targets[ix] = (identity, chip)
            if len(efficiency_targets) >= 2:
                break
        chip_records, chip_attempts = self.chip_efficiency.discover(efficiency_targets, force=task.get("reason") == "refresh")
        attempts.extend(chip_attempts)
        for ix, parsed in chip_records:
            records.append((records[ix][0], parsed))
        prices_by_config = {}
        price_fetchers = {"Apple": discover_store_price, "DJI": discover_dji_store_price}
        for target_idx, (input_index, target) in enumerate(records[:initial_count]):
            identity = target.identity
            fetcher = price_fetchers.get(identity.brand)
            if not identity.model_key or not fetcher or target.source_kind not in ("manufacturer", "retailer"):
                continue
            if identity.attributes.get("sales_region") not in (None, "china") or "ambiguous" in identity.attributes.values():
                continue
            if any(q["selection"] == "single_offer" and q["currency"] == "CNY" for q in target.price_quotes):
                continue
            config = (identity.model_key, identity.attributes.get("storage_gb"), identity.attributes.get("package"))
            if config not in prices_by_config:
                if len(prices_by_config) >= 4:
                    continue
                quote = fetcher(identity, self.fetch_public, force=task.get("reason") == "refresh")
                prices_by_config[config] = quote
                if quote is not None:
                    records.append((input_index, quote))
            quote = prices_by_config[config]
            if quote is not None:
                quote.for_records.append(target_idx)
        # Prepare files before transaction; DB snapshot links are published only with a fenced commit.
        for _,parsed in records:
            if parsed.raw is not None:
                parsed.sha256,parsed.storage_key=self._write_raw(parsed.raw)
        return self.finish(task,records,extra_issues,attempts)

    def finish(self,task,records,extra_issues,attempts=None):
        with self.repo.engine.begin() as c:
            current=c.execute(select(s.task).where(s.task.c.task_id==task['task_id']).with_for_update()).mappings().one()
            run=c.execute(select(s.run).where(s.run.c.run_id==task['run_id']).with_for_update()).mappings().one()
            if current['active_run_id']!=task['run_id'] or current['revision']!=task['revision'] or run['state']!='running' or run['lease_token']!=task['lease_token']:
                return False # Superseded or lease lost: stale worker cannot publish.
            docs=[]; evidence=[]; products={}; problems=list(extra_issues);record_products={};profiles={};variants={};fact_lookup={};associations=[]
            pinned = {}
            selected_items = [item for alt in task['alternatives'] for item in alt['items']]
            selected_items.extend(src['payload'] for src in task['inputs'] if src['kind']=='product_ref')
            for item in selected_items:
                if item.get('variant_id'):
                    pinned.setdefault(item['product_id'],set()).add(item['variant_id'])
            for record_idx,(input_index,parsed) in enumerate(records):
                did=uid('document'); collected=datetime.fromisoformat(parsed.collected_at).replace(tzinfo=None) if parsed.collected_at else utcnow()
                identity=getattr(parsed,'identity',None) or listing_identity(parsed)
                metadata=dict(message=parsed.message,title=parsed.title,input_index=input_index,external_id=parsed.external_id,origin=parsed.origin,normalized_identity=identity.wire(),price_quotes=parsed.price_quotes,video_metadata=parsed.video_metadata)
                if parsed.source_kind=='asset':metadata.update(asset_id=parsed.asset_id,ocr_revision=parsed.ocr_revision)
                storage=getattr(parsed,'storage_key',None)
                if parsed.source_kind=='asset':
                    uploaded=self.repo.asset_for(task['guest_session_hash'],task['inputs'][input_index]['payload']['asset_id'])
                    storage=uploaded['storage_key']
                document=dict(document_id=did,task_id=task['task_id'],run_id=task['run_id'],source_kind=parsed.source_kind,source_url=parsed.url or None,
                    source_url_hash=digest(parsed.url) if parsed.url else None,platform_key=parsed.platform,collected_at=collected,snapshot_sha256=getattr(parsed,'sha256',None),
                    storage_key=storage,fetch_status=parsed.status,parser_version=PARSER_VERSION,metadata_json=metadata)
                c.execute(insert(s.document).values(**document)); docs.append(document)
                if parsed.status!='parsed': problems.append(issue('source_'+parsed.status,parsed.message,parsed.status=='unavailable'))
                if not parsed.title or parsed.status not in ('parsed','metadata_only'): continue
                target=getattr(parsed,'confirmed_target_id',None) if parsed.source_kind=='asset' else None
                if target:
                    from .identification import Identity
                    self.repo._product_visible(c,task['guest_session_hash'],target)
                    pid=target;raw=c.execute(select(s.profile.c.normalized_json).where(s.profile.c.product_id==pid)).scalar()
                    current_identity=Identity(**raw) if raw else identity
                    if (identity.status==current_identity.status=='identified'
                            and match_identity(current_identity,identity)[0] in ('rejected','ambiguous')):
                        problems.append(issue('variant_mismatch','截图中的配置与本轮商品不一致，已保留原图，未采用该报价。'))
                        continue
                    identity=current_identity
                    variants.setdefault(pid,None)
                else:
                    pid=self.repo.save_product(c,parsed);variants[pid]=self.repo.save_profile(c,pid,identity)
                # An indexed URL can switch configurations between visits. When
                # an explicit variant is pinned, withhold any unverified snapshot
                # (including its offer) rather than binding it by product ID only.
                if pid in pinned and pinned[pid] != {variants[pid]}:
                    problems.append(issue('variant_mismatch','来源未能核实选中的商品配置，请重新选择容量、销售版本或套装。'))
                    continue
                products.setdefault(pid,parsed);record_products[record_idx]=pid;profiles[pid]=identity
                c.execute(insert(s.product_source).values(product_id=pid,document_id=did))
                dedup={}
                facts=list(parsed.facts)
                if identity.status=='identified' or CAPACITY_FIELDS.keys() & identity.attributes.keys():facts.append(Fact('listing_title','来源商品标题',dict(kind='text',value=parsed.title),('截图核对商品名：' if parsed.source_kind=='asset' else '页面标题：')+parsed.title,
                    [dict(key='ocr_model_version',label='OCR模型',value=dict(kind='text',value=parsed.ocr_model_version))] if parsed.source_kind=='asset' else []))
                for fact in facts:
                    dedup.setdefault(fact.key,[]).append(fact)
                for metric,facts in dedup.items():
                    if len({json.dumps(f.value,sort_keys=True) for f in facts})>1:
                        problems.append(issue('ambiguous_metric','同一来源含多种配置数值，未自动选取其中一项。')); continue
                    fact=facts[0]
                    conditions=list(fact.conditions)
                    if not any(item['key']=='configuration_scope' for item in conditions):
                        conditions.append(dict(key='configuration_scope',label='配置范围',value=dict(kind='text',value='按此页面实际展示记录；具体容量、地区和优惠条件未自动确认，不能作为完整套装结论。')))
                    conditions.append(dict(key='snapshot_sha256',label='原文快照SHA256',value=dict(kind='text',value=document['snapshot_sha256'])))
                    row=dict(evidence_id=uid('evidence'),version=1,document_id=did,product_id=pid,variant_id=variants[pid],metric_key=fact.key,value_json=fact.value,conditions_json=conditions,
                        locator_json=(getattr(parsed,'asset_locators',{}).get(fact.key) or parsed.asset_locator) if parsed.source_kind=='asset' else dict(kind='web',section=fact.excerpt[:300]),evidence_type='user_provided' if parsed.source_kind=='asset' else 'manufacturer_spec' if parsed.source_kind=='manufacturer' else 'media_report',
                        review_status='reviewed' if parsed.source_kind=='asset' else 'unverified',extractor_version=PARSER_VERSION)
                    # Retail offers are direct source reports, not independent media tests.
                    if parsed.source_kind!='asset' and (parsed.source_kind=='retailer' or fact.key=='purchase_cost'): row['evidence_type']='retailer_listing'
                    c.execute(insert(s.evidence).values(**row))
                    wire=self.repo.evidence_wire({**row,**{k:document[k] for k in ('source_url','source_kind','platform_key','collected_at','metadata_json','snapshot_sha256')}})
                    m.Evidence.model_validate(wire); evidence.append((wire,fact.label));fact_lookup[wire['evidence_id']]=fact
            # Preserve source identity records. Bind references for THIS analysis only.
            primary={pid for idx,pid in record_products.items() if records[idx][1].origin not in ('official_discovery','media_discovery') and records[idx][1].source_kind=='retailer'}
            listing_primary=set(primary)
            primary.update(pid for idx,pid in record_products.items() if records[idx][1].source_kind=='asset')
            # Manufacturer references outrank media as the single model anchor;
            # explicit official capacity variants still remain separate objects.
            for idx,pid in record_products.items():
                parsed=records[idx][1]
                if parsed.origin in ('official_discovery','media_discovery'):continue
                if parsed.source_kind=='manufacturer' and not any(profiles[p].model_key and profiles[p].model_key==profiles[pid].model_key for p in listing_primary):primary.add(pid)
            for idx,pid in record_products.items():
                parsed=records[idx][1]
                if parsed.source_kind!='media' or parsed.origin in ('official_discovery','media_discovery'):continue
                if profiles[pid].status!='identified':continue
                if parsed.video_metadata and listing_primary:continue
                if not any(profiles[p].model_key and profiles[p].model_key==profiles[pid].model_key for p in primary):primary.add(pid)
            for source_idx,(input_index,parsed) in enumerate(records):
                if parsed.source_kind not in ('manufacturer','media'):continue
                spid=record_products.get(source_idx)
                targets={record_products[t] for t in parsed.for_records if t in record_products}
                if spid and not (parsed.origin == 'official_discovery' and parsed.price_quotes):
                    targets.update(pid for pid in primary if pid!=spid and profiles[pid].model_key and profiles[pid].model_key==profiles[spid].model_key)
                for target_pid in targets:
                    if spid:
                        decision,reasons=match_identity(profiles[target_pid],profiles[spid])
                    else:decision,reasons='source_unavailable',[parsed.message]
                    entry=dict(association_id=uid('association'),task_id=task['task_id'],run_id=task['run_id'],target_product_id=target_pid,source_product_id=spid,
                        document_id=docs[source_idx]['document_id'],decision=decision,details_json=dict(reasons=reasons,normalizer_version=IDENTITY_VERSION,scope='model_reference',source_kind=parsed.source_kind),created_at=utcnow())
                    c.execute(insert(s.association).values(**entry));associations.append(entry)
                    if decision in ('rejected','ambiguous','source_unavailable'):problems.append(issue('association_'+decision,'参考来源关联未通过：'+'；'.join(reasons)))
            for target_idx,attempt in attempts or []:
                details=dict(status=attempt.status,message=attempt.message,model_key=attempt.model_key,index_url=attempt.index_url,candidates=attempt.candidates,index_sha256=attempt.index_sha256,index_storage_key=attempt.index_storage_key,provider=attempt.provider,steps=attempt.steps)
                c.execute(insert(s.discovery).values(attempt_id=uid('discovery'),task_id=task['task_id'],run_id=task['run_id'],target_product_id=record_products.get(target_idx),details_json=details,created_at=utcnow()))
                if attempt.status not in ('found','provided'):problems.append(issue('discovery_'+attempt.status,attempt.message,attempt.status=='unavailable'))
            removed=set(task['constraints_json'].get(REMOVED_PRODUCTS,[]))
            alternatives=list(task['alternatives'])
            for source in task['inputs']:
                if source['kind']=='product_ref' and source['payload']['product_id'] not in removed and not any(source['payload']['product_id']==i['product_id'] for a in alternatives for i in a['items']):
                    pid=source['payload']['product_id']; p=self.repo._product_row(c,pid)
                    alternatives.append(dict(alternative_id=uid('alternative'),label=p['model_label'],items=[dict(product_id=pid,variant_id=source['payload'].get('variant_id'),quantity=1)]))
            referenced={i['product_id'] for a in alternatives for i in a['items']}
            selected_links=set(task['constraints_json'].get(ADDED_COMPARISON_LINKS,[]))
            selected={
                pid for ix,pid in record_products.items()
                if records[ix][1].origin in ('user_input','ranked_catalog') and
                0<=records[ix][0]<len(task['inputs']) and
                task['inputs'][records[ix][0]]['kind']=='link' and
                normalize_url(task['inputs'][records[ix][0]]['payload']['url']) in selected_links
            }
            automatic=primary if not alternatives else primary & selected
            alternatives.extend(dict(alternative_id=uid('alternative'),label=display_label(profiles[pid],products[pid].title),
                items=[dict(product_id=pid,variant_id=variants[pid],quantity=1)])
                for pid in products if pid in automatic-removed-referenced)
            if len(alternatives)>COMPARISON_LIMIT:
                alternatives=alternatives[:COMPARISON_LIMIT]
                problems.append(issue('comparison_limit','对比最多同时展示6个商品；可从对比页移除商品或资料。'))
            now=utcnow()
            if not alternatives and task['inputs'] and not removed:
                if any(i['kind']=='asset_ref' for i in task['inputs']):
                    message='截图已保存。请打开截图核对页，确认型号、金额类型和关联商品后继续分析。'
                elif any(i['kind']=='link' for i in task['inputs']):
                    message='已保留当前链接和分享标题，但来源尚不能核实商品身份。可补充可访问的官方或测评链接；无需重复输入已有标题。'
                else:
                    message='未在动态索引或已接入的官方目录中找到唯一匹配型号。请补充商品或测评链接继续，不从预置型号中猜选。'
                c.execute(update(s.run).where(s.run.c.run_id==task['run_id']).values(state='needs_confirmation',stage='resolve',
                    confirmations=[dict(code='ambiguous_product',message=message,candidate_product_ids=[],resolve_via='patch_task')],issues=problems,lease_token=None,lease_until=None,updated_at=now))
                c.execute(update(s.task).where(s.task.c.task_id==task['task_id']).values(state='needs_confirmation',stage='resolve',updated_at=now))
                c.execute(delete(s.outbox).where(s.outbox.c.run_id==task['run_id'])); return True
            # Global indexed product IDs do not grant access to another guest's private evidence.
            # Only documents collected in THIS run form its result/provenance.
            audit={}
            result=build_result(task,alternatives,evidence,problems,profiles,associations,fact_lookup,audit)
            c.execute(insert(s.result).values(result_id=result['result_id'],task_id=task['task_id'],run_id=task['run_id'],task_revision=task['revision'],schema_version=1,result_json=result,created_at=now))
            from .contracts import EvidenceAudit
            EvidenceAudit.model_validate(audit)
            c.execute(insert(s.audit).values(result_id=result['result_id'],report_json=audit,created_at=now))
            c.execute(update(s.run).where(s.run.c.run_id==task['run_id']).values(state='succeeded',stage='complete',result_id=result['result_id'],issues=problems,confirmations=[],lease_token=None,lease_until=None,updated_at=now))
            # Do not persist auto-derived alternatives as user choices: appending a second
            # product link must discover both products on the next revision.
            c.execute(update(s.task).where(s.task.c.task_id==task['task_id']).values(state='succeeded',stage='complete',latest_result_id=result['result_id'],updated_at=now))
            c.execute(delete(s.outbox).where(s.outbox.c.run_id==task['run_id'])); return True


def build_result(task,alternatives,evidence,problems,profiles=None,associations=None,facts=None,audit_sink=None):
    from .comparison import build_comparison
    return build_comparison(task,alternatives,evidence,problems,profiles or {},associations or [],facts or {},audit_sink)
