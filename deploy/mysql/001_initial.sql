-- Generated schema, no product seeds. Existing databases: run init_database.py.

USE digital_selection;

CREATE TABLE IF NOT EXISTS analysis_task (
	task_id VARCHAR(96) NOT NULL, 
	guest_session_hash VARCHAR(64) NOT NULL, 
	revision INTEGER NOT NULL, 
	entry_kind VARCHAR(32) NOT NULL, 
	inputs JSON NOT NULL, 
	constraints_json JSON NOT NULL, 
	alternatives JSON NOT NULL, 
	state VARCHAR(32) NOT NULL, 
	stage VARCHAR(32) NOT NULL, 
	active_run_id VARCHAR(96) NOT NULL, 
	latest_result_id VARCHAR(96), 
	created_at DATETIME(6) NOT NULL, 
	updated_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (task_id)
);

CREATE INDEX ix_guest_created ON analysis_task (guest_session_hash, created_at);

CREATE TABLE IF NOT EXISTS backend_schema_revision (
	revision INTEGER NOT NULL AUTO_INCREMENT, 
	applied_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (revision)
);

CREATE TABLE IF NOT EXISTS idempotency_record (
	scope_hash VARCHAR(64) NOT NULL, 
	key_hash VARCHAR(64) NOT NULL, 
	request_hash VARCHAR(64) NOT NULL, 
	response_json JSON, 
	expires_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (scope_hash, key_hash)
);

CREATE INDEX ix_idempotency_expiry ON idempotency_record (expires_at);

CREATE TABLE IF NOT EXISTS product (
	product_id VARCHAR(96) NOT NULL, 
	brand VARCHAR(150), 
	model_label VARCHAR(300) NOT NULL, 
	category_key VARCHAR(100), 
	identity_status VARCHAR(32) NOT NULL, 
	aliases JSON NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (product_id)
);

CREATE TABLE IF NOT EXISTS uploaded_asset (
	asset_id VARCHAR(96) NOT NULL, 
	guest_session_hash VARCHAR(64) NOT NULL, 
	mime_type VARCHAR(100) NOT NULL, 
	size_bytes INTEGER NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	storage_key VARCHAR(500) NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (asset_id)
);

CREATE TABLE IF NOT EXISTS analysis_run (
	run_id VARCHAR(96) NOT NULL, 
	task_id VARCHAR(96) NOT NULL, 
	task_revision INTEGER NOT NULL, 
	state VARCHAR(32) NOT NULL, 
	stage VARCHAR(32) NOT NULL, 
	reason VARCHAR(32) NOT NULL, 
	result_id VARCHAR(96), 
	issues JSON NOT NULL, 
	confirmations JSON NOT NULL, 
	attempts INTEGER NOT NULL, 
	lease_token VARCHAR(96), 
	lease_until DATETIME(6), 
	created_at DATETIME(6) NOT NULL, 
	updated_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (run_id), 
	FOREIGN KEY(task_id) REFERENCES analysis_task (task_id)
);

CREATE INDEX ix_run_state_lease ON analysis_run (state, lease_until);

CREATE TABLE IF NOT EXISTS product_profile (
	product_id VARCHAR(96) NOT NULL, 
	normalized_json JSON NOT NULL, 
	normalizer_version VARCHAR(100) NOT NULL, 
	updated_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (product_id), 
	FOREIGN KEY(product_id) REFERENCES product (product_id)
);

CREATE TABLE IF NOT EXISTS product_variant (
	variant_id VARCHAR(96) NOT NULL, 
	product_id VARCHAR(96) NOT NULL, 
	attributes JSON NOT NULL, 
	attributes_hash VARCHAR(64) NOT NULL, 
	identity_status VARCHAR(32) NOT NULL, 
	PRIMARY KEY (variant_id), 
	CONSTRAINT uq_product_variant_hash UNIQUE (product_id, attributes_hash), 
	FOREIGN KEY(product_id) REFERENCES product (product_id)
);

CREATE TABLE IF NOT EXISTS analysis_result (
	result_id VARCHAR(96) NOT NULL, 
	task_id VARCHAR(96) NOT NULL, 
	run_id VARCHAR(96) NOT NULL, 
	task_revision INTEGER NOT NULL, 
	schema_version INTEGER NOT NULL, 
	result_json JSON NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (result_id), 
	FOREIGN KEY(task_id) REFERENCES analysis_task (task_id), 
	FOREIGN KEY(run_id) REFERENCES analysis_run (run_id)
);

CREATE TABLE IF NOT EXISTS discovery_attempt (
	attempt_id VARCHAR(96) NOT NULL, 
	task_id VARCHAR(96) NOT NULL, 
	run_id VARCHAR(96) NOT NULL, 
	target_product_id VARCHAR(96), 
	details_json JSON NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (attempt_id), 
	FOREIGN KEY(task_id) REFERENCES analysis_task (task_id), 
	FOREIGN KEY(run_id) REFERENCES analysis_run (run_id), 
	FOREIGN KEY(target_product_id) REFERENCES product (product_id)
);

CREATE TABLE IF NOT EXISTS dispatch_event (
	run_id VARCHAR(96) NOT NULL, 
	next_delivery_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (run_id), 
	FOREIGN KEY(run_id) REFERENCES analysis_run (run_id)
);

CREATE INDEX ix_delivery ON dispatch_event (next_delivery_at);

CREATE TABLE IF NOT EXISTS product_identity (
	identity_id VARCHAR(96) NOT NULL, 
	product_id VARCHAR(96) NOT NULL, 
	variant_id VARCHAR(96), 
	platform_key VARCHAR(64) NOT NULL, 
	external_id VARCHAR(255) NOT NULL, 
	identity_kind VARCHAR(32) NOT NULL, 
	verification_status VARCHAR(32) NOT NULL, 
	PRIMARY KEY (identity_id), 
	CONSTRAINT uq_external_identity UNIQUE (platform_key, identity_kind, external_id), 
	FOREIGN KEY(product_id) REFERENCES product (product_id), 
	FOREIGN KEY(variant_id) REFERENCES product_variant (variant_id)
);

CREATE TABLE IF NOT EXISTS source_document (
	document_id VARCHAR(96) NOT NULL, 
	task_id VARCHAR(96) NOT NULL, 
	run_id VARCHAR(96) NOT NULL, 
	source_kind VARCHAR(32) NOT NULL, 
	source_url TEXT, 
	source_url_hash VARCHAR(64), 
	platform_key VARCHAR(64), 
	collected_at DATETIME(6), 
	snapshot_sha256 VARCHAR(64), 
	storage_key VARCHAR(500), 
	fetch_status VARCHAR(32) NOT NULL, 
	parser_version VARCHAR(100), 
	metadata_json JSON NOT NULL, 
	PRIMARY KEY (document_id), 
	FOREIGN KEY(task_id) REFERENCES analysis_task (task_id), 
	FOREIGN KEY(run_id) REFERENCES analysis_run (run_id)
);

CREATE INDEX ix_source_hash_time ON source_document (source_url_hash, collected_at);

CREATE TABLE IF NOT EXISTS evidence (
	evidence_id VARCHAR(96) NOT NULL, 
	version INTEGER NOT NULL, 
	document_id VARCHAR(96) NOT NULL, 
	product_id VARCHAR(96), 
	variant_id VARCHAR(96), 
	metric_key VARCHAR(100) NOT NULL, 
	value_json JSON NOT NULL, 
	conditions_json JSON NOT NULL, 
	locator_json JSON NOT NULL, 
	evidence_type VARCHAR(32) NOT NULL, 
	review_status VARCHAR(32) NOT NULL, 
	extractor_version VARCHAR(100) NOT NULL, 
	PRIMARY KEY (evidence_id, version), 
	FOREIGN KEY(document_id) REFERENCES source_document (document_id), 
	FOREIGN KEY(product_id) REFERENCES product (product_id), 
	FOREIGN KEY(variant_id) REFERENCES product_variant (variant_id)
);

CREATE INDEX ix_product_metric ON evidence (product_id, metric_key);

CREATE TABLE IF NOT EXISTS product_source (
	product_id VARCHAR(96) NOT NULL, 
	document_id VARCHAR(96) NOT NULL, 
	PRIMARY KEY (product_id, document_id), 
	FOREIGN KEY(product_id) REFERENCES product (product_id), 
	FOREIGN KEY(document_id) REFERENCES source_document (document_id)
);

CREATE TABLE IF NOT EXISTS source_association (
	association_id VARCHAR(96) NOT NULL, 
	task_id VARCHAR(96) NOT NULL, 
	run_id VARCHAR(96) NOT NULL, 
	target_product_id VARCHAR(96) NOT NULL, 
	source_product_id VARCHAR(96), 
	document_id VARCHAR(96) NOT NULL, 
	decision VARCHAR(40) NOT NULL, 
	details_json JSON NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	PRIMARY KEY (association_id), 
	FOREIGN KEY(task_id) REFERENCES analysis_task (task_id), 
	FOREIGN KEY(run_id) REFERENCES analysis_run (run_id), 
	FOREIGN KEY(target_product_id) REFERENCES product (product_id), 
	FOREIGN KEY(source_product_id) REFERENCES product (product_id), 
	FOREIGN KEY(document_id) REFERENCES source_document (document_id)
);

INSERT IGNORE INTO backend_schema_revision (revision, applied_at) VALUES (2, UTC_TIMESTAMP(6));
