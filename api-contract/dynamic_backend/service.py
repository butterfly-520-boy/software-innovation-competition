"""Dynamic source acquisition -> structured evidence -> versioned visual result."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json

import redis

from .common import digest, stamp, uid, utcnow
from .config import Settings
from .discovery import OfficialDiscovery
from .media_discovery import MediaDiscovery
from .ocr_engine import LocalOCR, canonical_image
from .public_data import PublicArtifact
from .publication import publish
from .repository import Repository
from .socpk_data import SOCPKProvider
from .socpk_efficiency import SOCPKChipEfficiency
from .source_pipeline import SourcePipeline
from .sources import SourceCollector, normalize_url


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

    def process(self, task):
        # Source reads and snapshot writes must finish before locking the task.
        batch = SourcePipeline(self, task).collect()
        return self.finish(task, batch.records, batch.issues, batch.attempts)

    def finish(self, task, records, extra_issues, attempts=None):
        return publish(self.repo, task, records, extra_issues, attempts or (), build_result)


def build_result(task,alternatives,evidence,problems,profiles=None,associations=None,facts=None,audit_sink=None):
    from .comparison import build_comparison
    return build_comparison(task,alternatives,evidence,problems,profiles or {},associations or [],facts or {},audit_sink)
