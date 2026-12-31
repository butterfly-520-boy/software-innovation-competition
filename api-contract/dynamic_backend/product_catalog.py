"""Product visibility, identity and variant persistence. Writes share the caller's transaction."""
from sqlalchemy import insert, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert

from . import schema as s
from .common import BackendError, digest, payload_hash, uid, utcnow
from .contracts import DynamicProduct
from .independent_labs import PUBLISHERS


class ProductCatalog:
    def __init__(self, engine):
        self.engine = engine

    def product_row(self,c,pid):
        row=c.execute(select(s.product).where(s.product.c.product_id==pid)).mappings().first()
        if not row: raise BackendError(404,'PRODUCT_NOT_FOUND','尚未建立该产品记录。')
        return row

    def visible(self,c,owner,pid):
        row=self.product_row(c,pid)
        if row['identity_status']!='user_claimed': return row
        private_sources=s.product_source.join(s.document,s.document.c.document_id==s.product_source.c.document_id).join(s.task,s.task.c.task_id==s.document.c.task_id)
        own=c.execute(select(s.product_source.c.product_id).select_from(private_sources)
            .where(s.product_source.c.product_id==pid,s.task.c.guest_session_hash==owner).limit(1)).first()
        if own:return row
        raise BackendError(404,'PRODUCT_NOT_FOUND','该记录不是公开索引产品。')

    def product_wire(self,c,row):
        variants=c.execute(select(s.variant).where(s.variant.c.product_id==row['product_id'])).mappings().all()
        metric_query=select(s.evidence.c.metric_key).join(s.document).where(s.evidence.c.product_id==row['product_id'])
        if row['identity_status']!='user_claimed':metric_query=metric_query.where(s.document.c.source_kind!='asset')
        metrics=c.execute(metric_query.distinct()).scalars().all()
        identities=c.execute(select(s.identity.c.platform_key,s.identity.c.external_id,s.identity.c.identity_kind,s.identity.c.verification_status).where(s.identity.c.product_id==row['product_id'])).mappings().all()
        profile=c.execute(select(s.profile.c.normalized_json).where(s.profile.c.product_id==row['product_id'])).scalar()
        return DynamicProduct(product_id=row['product_id'],category_id=row['category_key'] or 'unclassified',brand=row['brand'] or '未识别',model=row['model_label'],aliases=row['aliases'],
            variants=[dict(variant_id=v['variant_id'],product_id=row['product_id'],label='已提取配置',attributes=v['attributes']) for v in variants],available_metric_ids=metrics,identity_status=row['identity_status'],identities=[dict(i) for i in identities],normalized_identity=profile).model_dump(mode='json')

    def get_product(self,owner,pid):
        with self.engine.connect() as c: return self.product_wire(c,self.visible(c,owner,pid))

    def search(self,query,limit=20,offset=0):
        escaped=query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        with self.engine.connect() as c:
            rows=c.execute(select(s.product).where(s.product.c.identity_status!='user_claimed',s.product.c.model_label.like('%'+escaped+'%',escape='\\')).order_by(s.product.c.product_id).offset(offset).limit(limit+1)).mappings().all()
            return dict(items=[self.product_wire(c,r) for r in rows[:limit]],next_cursor=str(offset+limit) if len(rows)>limit else None,coverage='indexed_sources')

    def indexed_sources(self,product_ids,queries):
        with self.engine.connect() as c:
            ids=set(product_ids)
            for query in queries:
                exact=c.execute(select(s.product.c.product_id).where(s.product.c.model_label==query.strip(),s.product.c.identity_status!='user_claimed').limit(2)).scalars().all()
                if len(exact)==1: ids.add(exact[0])
            if not ids: return []
            rows=c.execute(select(s.document.c.source_url).join(s.product_source,s.product_source.c.document_id==s.document.c.document_id).where(s.product_source.c.product_id.in_(ids),
                s.document.c.source_kind!='asset',s.document.c.source_url.is_not(None),
                # Private submission history for supported lab articles belongs to the guest-specific revalidation path.
                (s.document.c.source_kind!='media') | s.document.c.platform_key.is_(None) | s.document.c.platform_key.not_in(tuple(PUBLISHERS))).order_by(s.document.c.collected_at.desc()).limit(30)).scalars().all()
            return list(dict.fromkeys(rows))[:6]

    def save_product(self,c,parsed):
        # Match only a source's explicit identity or exact source URL. Never fuzzy-merge titles.
        platform=parsed.platform or 'unknown'
        identity_kind='platform_sku' if parsed.external_id else 'source_url'
        external=parsed.external_id or digest(parsed.url)
        found=c.execute(select(s.identity.c.product_id).where(s.identity.c.platform_key==platform,s.identity.c.identity_kind==identity_kind,s.identity.c.external_id==external)).scalar()
        if found: return found
        if parsed.source_kind=='asset':
            pid=uid('product')
            c.execute(insert(s.product).values(product_id=pid,brand=parsed.brand,model_label=parsed.title[:300],category_key=parsed.category,identity_status='user_claimed',aliases=[],created_at=utcnow()))
            c.execute(insert(s.identity).values(identity_id=uid('identity'),product_id=pid,variant_id=None,platform_key=platform,external_id=external,identity_kind=identity_kind,verification_status='user_confirmed'))
            return pid
        url_key=digest(parsed.url)
        # A public ranking URL identifies a collection, not any one SKU.
        product_page = parsed.origin != 'ranked_catalog'
        prior=c.execute(select(s.identity.c.product_id).where(s.identity.c.platform_key==platform,s.identity.c.identity_kind=='source_url',s.identity.c.external_id==url_key)).scalar() if product_page else None
        # Learning a main SKU on the same source promotes an unresolved URL record,
        # rather than creating duplicates when an adapter improves. Conflicting known
        # SKUs do not automatically merge merely because a URL was reused.
        known=c.execute(select(s.identity.c.external_id).where(s.identity.c.product_id==prior,s.identity.c.identity_kind=='platform_sku')).scalars().all() if prior else []
        pid=prior if prior and not known else uid('product')
        if pid!=prior:
            c.execute(insert(s.product).values(product_id=pid,brand=parsed.brand,model_label=parsed.title[:300],category_key=parsed.category,
                identity_status=parsed.identity_status,aliases=[],created_at=utcnow()))
        if product_page and not prior and identity_kind!='source_url':
            c.execute(insert(s.identity).values(identity_id=uid('identity'),product_id=pid,variant_id=None,platform_key=platform,external_id=url_key,identity_kind='source_url',verification_status='source_extracted'))
        c.execute(insert(s.identity).values(identity_id=uid('identity'),product_id=pid,variant_id=None,platform_key=platform,external_id=external,identity_kind=identity_kind,verification_status='source_extracted'))
        return pid

    def save_profile(self,c,pid,identity):
        data=identity.wire()
        statement=mysql_insert(s.profile).values(product_id=pid,normalized_json=data,normalizer_version=identity.version,updated_at=utcnow())
        c.execute(statement.on_duplicate_key_update(normalized_json=statement.inserted.normalized_json,normalizer_version=statement.inserted.normalizer_version,updated_at=statement.inserted.updated_at))
        if identity.status=='identified':c.execute(update(s.product).where(s.product.c.product_id==pid).values(brand=identity.brand,category_key=identity.category))
        attrs=identity.attributes
        if identity.status!='identified' or identity.scope=='model' or not attrs or any(v=='ambiguous' for v in attrs.values()):return None
        h=payload_hash(attrs)
        existing=c.execute(select(s.variant.c.variant_id).where(s.variant.c.product_id==pid,s.variant.c.attributes_hash==h)).scalar()
        if existing:return existing
        labels={'storage_gb':'存储容量/GB','ram_gb':'运行内存/GB','sales_region':'销售版本','model_number':'机型编号','bundle':'购买范围'}
        values=[dict(key=k,label=labels.get(k,k),value=dict(kind='text',value=str(v))) for k,v in attrs.items()]
        vid=uid('variant');c.execute(insert(s.variant).values(variant_id=vid,product_id=pid,attributes=values,attributes_hash=h,identity_status='extracted_unverified'));return vid
