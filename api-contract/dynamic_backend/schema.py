"""Normalized authoritative MySQL schema. JSON is used for typed variable payloads."""
from sqlalchemy import MetaData, Table, Column as C, String as S, Integer as I, DateTime as DT, JSON, Text, ForeignKey as FK, Index, UniqueConstraint as U
from sqlalchemy.dialects.mysql import DATETIME

DT = DT().with_variant(DATETIME(fsp=6), 'mysql')

metadata = MetaData()
product = Table('product', metadata,
    C('product_id', S(96), primary_key=True), C('brand', S(150)), C('model_label', S(300), nullable=False),
    C('category_key', S(100)), C('identity_status', S(32), nullable=False), C('aliases', JSON, nullable=False), C('created_at', DT, nullable=False))
variant = Table('product_variant', metadata,
    C('variant_id', S(96), primary_key=True), C('product_id', S(96), FK('product.product_id'), nullable=False),
    C('attributes', JSON, nullable=False), C('attributes_hash', S(64), nullable=False), C('identity_status', S(32), nullable=False), U('product_id','attributes_hash',name='uq_product_variant_hash'))
identity = Table('product_identity', metadata,
    C('identity_id', S(96), primary_key=True), C('product_id', S(96), FK('product.product_id'), nullable=False), C('variant_id', S(96), FK('product_variant.variant_id')),
    C('platform_key', S(64), nullable=False), C('external_id', S(255), nullable=False), C('identity_kind', S(32), nullable=False),
    C('verification_status', S(32), nullable=False), U('platform_key','identity_kind','external_id',name='uq_external_identity'))
task = Table('analysis_task', metadata,
    C('task_id', S(96), primary_key=True), C('guest_session_hash', S(64), nullable=False), C('revision', I, nullable=False),
    C('entry_kind', S(32), nullable=False), C('inputs', JSON, nullable=False), C('constraints_json', JSON, nullable=False), C('alternatives', JSON, nullable=False),
    C('state', S(32), nullable=False), C('stage', S(32), nullable=False), C('active_run_id', S(96), nullable=False), C('latest_result_id', S(96)),
    C('created_at', DT, nullable=False), C('updated_at', DT, nullable=False), Index('ix_guest_created','guest_session_hash','created_at'))
run = Table('analysis_run', metadata,
    C('run_id', S(96), primary_key=True), C('task_id', S(96), FK('analysis_task.task_id'), nullable=False), C('task_revision', I, nullable=False),
    C('state', S(32), nullable=False), C('stage', S(32), nullable=False), C('reason', S(32), nullable=False), C('result_id', S(96)),
    C('issues', JSON, nullable=False), C('confirmations', JSON, nullable=False), C('attempts', I, nullable=False), C('lease_token', S(96)), C('lease_until', DT),
    C('created_at', DT, nullable=False), C('updated_at', DT, nullable=False), Index('ix_run_state_lease','state','lease_until'))
outbox = Table('dispatch_event', metadata,
    C('run_id', S(96), FK('analysis_run.run_id'), primary_key=True), C('next_delivery_at', DT, nullable=False), Index('ix_delivery','next_delivery_at'))
document = Table('source_document', metadata,
    C('document_id', S(96), primary_key=True), C('task_id', S(96), FK('analysis_task.task_id'), nullable=False), C('run_id', S(96), FK('analysis_run.run_id'), nullable=False),
    C('source_kind', S(32), nullable=False), C('source_url', Text), C('source_url_hash', S(64)), C('platform_key', S(64)),
    C('collected_at', DT), C('snapshot_sha256', S(64)), C('storage_key', S(500)), C('fetch_status', S(32), nullable=False),
    C('parser_version', S(100)), C('metadata_json', JSON, nullable=False), Index('ix_source_hash_time','source_url_hash','collected_at'))
product_source = Table('product_source', metadata,
    C('product_id', S(96), FK('product.product_id'), primary_key=True),
    C('document_id', S(96), FK('source_document.document_id'), primary_key=True))
evidence = Table('evidence', metadata,
    C('evidence_id', S(96), primary_key=True), C('version', I, primary_key=True), C('document_id', S(96), FK('source_document.document_id'), nullable=False),
    C('product_id', S(96), FK('product.product_id')), C('variant_id', S(96), FK('product_variant.variant_id')), C('metric_key', S(100), nullable=False),
    C('value_json', JSON, nullable=False), C('conditions_json', JSON, nullable=False), C('locator_json', JSON, nullable=False),
    C('evidence_type', S(32), nullable=False), C('review_status', S(32), nullable=False), C('extractor_version', S(100), nullable=False), Index('ix_product_metric','product_id','metric_key'))
result = Table('analysis_result', metadata,
    C('result_id', S(96), primary_key=True), C('task_id', S(96), FK('analysis_task.task_id'), nullable=False), C('run_id', S(96), FK('analysis_run.run_id'), nullable=False),
    C('task_revision', I, nullable=False), C('schema_version', I, nullable=False), C('result_json', JSON, nullable=False), C('created_at', DT, nullable=False))
idempotency = Table('idempotency_record', metadata,
    C('scope_hash', S(64), primary_key=True), C('key_hash', S(64), primary_key=True), C('request_hash', S(64), nullable=False),
    C('response_json', JSON), C('expires_at', DT, nullable=False), Index('ix_idempotency_expiry','expires_at'))
asset = Table('uploaded_asset', metadata,
    C('asset_id', S(96), primary_key=True), C('guest_session_hash', S(64), nullable=False), C('mime_type', S(100), nullable=False),
    C('size_bytes', I, nullable=False), C('sha256', S(64), nullable=False), C('storage_key', S(500), nullable=False), C('created_at', DT, nullable=False))
asset_ocr = Table('asset_ocr_revision', metadata,
    C('asset_id',S(96),FK('uploaded_asset.asset_id'),primary_key=True),C('revision',I,primary_key=True),
    C('report_json',JSON,nullable=False),C('created_at',DT,nullable=False))
schema_revision = Table('backend_schema_revision', metadata, C('revision', I, primary_key=True), C('applied_at', DT, nullable=False))
profile = Table('product_profile',metadata,
    C('product_id',S(96),FK('product.product_id'),primary_key=True),C('normalized_json',JSON,nullable=False),C('normalizer_version',S(100),nullable=False),C('updated_at',DT,nullable=False))
association = Table('source_association',metadata,
    C('association_id',S(96),primary_key=True),C('task_id',S(96),FK('analysis_task.task_id'),nullable=False),C('run_id',S(96),FK('analysis_run.run_id'),nullable=False),
    C('target_product_id',S(96),FK('product.product_id'),nullable=False),C('source_product_id',S(96),FK('product.product_id')),
    C('document_id',S(96),FK('source_document.document_id'),nullable=False),C('decision',S(40),nullable=False),C('details_json',JSON,nullable=False),C('created_at',DT,nullable=False))
discovery = Table('discovery_attempt',metadata,
    C('attempt_id',S(96),primary_key=True),C('task_id',S(96),FK('analysis_task.task_id'),nullable=False),C('run_id',S(96),FK('analysis_run.run_id'),nullable=False),
    C('target_product_id',S(96),FK('product.product_id')),C('details_json',JSON,nullable=False),C('created_at',DT,nullable=False))
audit = Table('analysis_evidence_audit',metadata,
    C('result_id',S(96),FK('analysis_result.result_id'),primary_key=True),C('report_json',JSON,nullable=False),C('created_at',DT,nullable=False))
agent_job = Table('agent_job',metadata,
    C('job_id',S(96),primary_key=True),C('task_id',S(96),FK('analysis_task.task_id'),nullable=False),
    C('state',S(32),nullable=False),C('report_json',JSON,nullable=False),C('lease_until',DT),
    C('created_at',DT,nullable=False),C('updated_at',DT,nullable=False),Index('ix_agent_state_lease','state','lease_until'))
learning_sample = Table('learning_sample',metadata,
    C('sample_id',S(96),primary_key=True),C('owner_hash',S(64),nullable=False),C('task_id',S(96),FK('analysis_task.task_id'),nullable=False),
    C('result_id',S(96),FK('analysis_result.result_id'),nullable=False),C('sample_json',JSON,nullable=False),C('created_at',DT,nullable=False),Index('ix_learning_owner','owner_hash','created_at'))
learning_review = Table('learning_review',metadata,
    C('sample_id',S(96),FK('learning_sample.sample_id'),primary_key=True),C('revision',I,primary_key=True),C('review_json',JSON,nullable=False),C('created_at',DT,nullable=False))
SCHEMA_REVISION = 2
