from typing import Annotated, Literal
from pydantic import Field,model_validator
import models as m

SourceState = Literal['parsed','metadata_only','missing_data','requires_authorization','requires_verification','unavailable','unsupported_source','awaiting_extraction','invalid_url']


class NormalizedIdentity(m.Model):
    brand: str | None
    model_key: str | None
    model: str | None
    category: str | None
    attributes: dict[str,str]
    status: Literal['identified','unresolved','ambiguous']
    reasons: list[str]
    scope: Literal['listing','model']
    version: str


class SourceDocument(m.Model):
    document_id: m.Id
    run_id: m.Id
    source_kind: str
    source_url: str | None
    platform_key: str | None
    fetch_status: SourceState
    message: str
    collected_at: str | None
    snapshot_sha256: str | None
    parser_version: str | None
    external_id: str | None = None
    title: str | None = None
    origin: str = 'user_input'
    normalized_identity: NormalizedIdentity | None = None
    asset_id: m.Id | None = None
    ocr_revision: int | None = None


class DynamicTask(m.Task):
    source_documents: list[SourceDocument] = Field(default_factory=list)


class DynamicInputMutation(m.Model):
    added_input_indexes: list[int]
    task: DynamicTask


class ComparisonRemoval(m.Model):
    alternative_id: m.Id | None = None
    input_index: Annotated[int, Field(strict=True, ge=0, lt=20)] | None = None

    @model_validator(mode="after")
    def one_target(self):
        if (self.alternative_id is None) == (self.input_index is None):
            raise ValueError("Specify exactly one comparison item or input")
        return self


class ProductIdentity(m.Model):
    platform_key: str
    external_id: str
    identity_kind: str
    verification_status: str


class DynamicProduct(m.Product):
    identity_status: str
    identities: list[ProductIdentity]
    normalized_identity: NormalizedIdentity | None = None


class SourceAssociation(m.Model):
    association_id: str
    target_product_id: str
    source_product_id: str | None
    document_id: str
    decision: str
    details: dict


class DiscoveryAttempt(m.Model):
    attempt_id: str
    target_product_id: str | None
    details: dict


class ProductSearch(m.Model):
    items: list[DynamicProduct]
    next_cursor: str | None = None
    coverage: Literal['indexed_sources'] = 'indexed_sources'


class TaskPage(m.Model):
    items: list[DynamicTask]
    next_cursor: str | None = None


class DynamicCapabilities(m.Model):
    data_mode: Literal['live'] = 'live'
    catalogue: Literal['dynamic_inputs'] = 'dynamic_inputs'
    supported_platforms: list[str]
    official_discovery_families: list[str] = Field(default_factory=list)
    input_kinds: list[str]
    features: dict[str, bool]
    limits: dict[str, int]
    price_sources: list[str] = Field(default_factory=list)
    media_sources: list[str] = Field(default_factory=list)
    media_discovery_categories: list[str] = Field(default_factory=list)


class PriceObservation(m.Model):
    quote_key: str
    amount: m.Amount
    currency: m.Currency
    listing_sku: str | None
    offer_sku: str | None
    seller: str | None
    availability: str | None
    valid_until: str | None
    market: str | None
    quote_kind: Literal['public_listing','screenshot_claim','official_store']
    selection: Literal['single_offer','ambiguous_offer','sku_mismatch','invalid_validity','expired','screenshot_confirmed','not_total_price','unknown_terms']
    checkout_verified: Literal[False]
    document_id: m.Id
    product_id: m.Id | None
    source_url: str | None
    collected_at: m.AwareDatetime
    snapshot_sha256: str | None
    freshness: Literal['fresh_snapshot','stale_snapshot','image_capture_time_unknown']
    evidence_refs: list[m.EvidenceRef]
    asset_id: m.Id | None = None
    ocr_revision: int | None = None
    configuration: str | None = None


OcrPriceKind = Literal['listed','coupon','member','installment','deposit','unknown']


class OcrLine(m.Model):
    line_id: m.Id
    text: Annotated[str,Field(min_length=1,max_length=1000)]
    confidence: Annotated[float,Field(ge=0,le=1)]
    bbox: Annotated[list[Annotated[float,Field(ge=0,le=1)]],Field(min_length=4,max_length=4)]
    @model_validator(mode='after')
    def check_box(self):
        m.ImageLocator(kind='image',bbox=self.bbox)
        return self


class OcrCandidate(m.Model):
    candidate_id: m.Id
    line_id: m.Id
    amount: m.Amount
    currency: m.Currency | None
    price_kind: OcrPriceKind
    context: str
    confidence: float


class OcrReview(m.Model):
    expected_ocr_revision: m.PositiveInt
    model_text: Annotated[str,Field(min_length=2,max_length=300)]
    price_line_id: m.Id | None = None
    amount: m.Amount | None = None
    currency: m.Currency = 'CNY'
    price_kind: OcrPriceKind = 'unknown'
    conditions_text: Annotated[str,Field(max_length=2000)] = ''
    target_product_id: m.Id | None = None


class OcrTarget(m.Model):
    product_id: m.Id
    label: str
    match: str
    reasons: list[str]


class OcrReport(m.Model):
    asset_id: m.Id
    revision: m.PositiveInt
    state: Literal['pending_review','reviewed']
    image_width: Annotated[int,Field(ge=16,le=2400)]
    image_height: Annotated[int,Field(ge=16,le=2400)]
    lines: list[OcrLine]
    candidates: list[OcrCandidate]
    suggested_model_text: str
    model_line_id: str | None
    model_version: str
    inference_location: Literal['local_backend_cpu']
    inference_offline: Literal[True]
    original_sha256: str
    preview_sha256: str
    created_at: m.AwareDatetime
    review: OcrReview | None = None
    notices: list[str]
    matching_products: list[OcrTarget] = Field(default_factory=list)


class PriceReport(m.Model):
    task_id: m.Id
    run_id: m.Id
    task_revision: int
    quotes: list[PriceObservation]
    notices: list[str]


class ReviewMeasurement(m.Model):
    target_product_ids: list[m.Id]
    evidence: m.Evidence


class ReviewReport(m.Model):
    task_id: m.Id
    run_id: m.Id
    task_revision: int
    measurements: list[ReviewMeasurement]
    notices: list[str]


class VideoPart(m.Model):
    cid: str
    page: Annotated[int,Field(ge=1)]
    title: str
    duration_seconds: Annotated[int,Field(ge=0)]


class PublicSubtitleTrack(m.Model):
    language: str


class VideoMetadata(m.Model):
    bvid: Annotated[str,Field(pattern=r'^BV[A-Za-z0-9]{10}$')]
    title: str
    uploader_id: str
    uploader_name: str
    publisher: str | None
    publisher_identity_basis: Literal['matched_account_id','unverified_account']
    published_at: m.AwareDatetime | None
    duration_seconds: Annotated[int,Field(ge=0)]
    parts: list[VideoPart]
    subtitle_status: Literal['public_track_listed','not_exposed_in_public_metadata']
    subtitle_tracks: list[PublicSubtitleTrack]
    analysis_status: Literal['metadata_only']
    measurement_extracted: Literal[False]
    discovered_from: str | None = None
    cover_url: str | None = None


class VideoRecord(m.Model):
    document_id: m.Id
    target_product_ids: list[m.Id]
    source_url: str
    collected_at: m.AwareDatetime
    snapshot_sha256: str | None
    video: VideoMetadata


class VideoReport(m.Model):
    task_id: m.Id
    run_id: m.Id
    task_revision: int
    videos: list[VideoRecord]
    notices: list[str]


class CatalogProduct(m.Model):
    sku: str
    title: str
    url: str
    image_url: str | None = None
    brand: str | None = None


class CatalogCategory(m.Model):
    id: str
    label: str
    source_url: str
    collected_at: m.AwareDatetime | None
    products: list[CatalogProduct]


class StorefrontCatalog(m.Model):
    categories: list[CatalogCategory]
    next_page: int | None = None


class PublicVideoFeed(m.Model):
    keyword: str
    source_url: str
    videos: list[VideoMetadata]
    rank_mode: Literal["source", "llm"]
    status: Literal["ready", "unavailable", "ranking_unavailable"]
    collected_at: m.AwareDatetime | None = None


class PurchasePoint(m.Model):
    alternative_id: m.Id
    label: str
    value: float
    display: str
    evidence_ref: m.EvidenceRef
    context: str | None = None


class PurchaseDimension(m.Model):
    id: str
    priority: Literal["battery", "carry", "charging"]
    metric: str
    metric_id: str | None = None
    larger_is_better: bool
    winner_id: m.Id | None
    gap: str
    unit: str
    points: list[PurchasePoint]
    display_mode: Literal["verified", "benchmark"] = "verified"
    note: str | None = None


class PurchaseCheck(m.Model):
    source: Literal["classifier", "audit"]
    message: str
    evidence_refs: list[m.EvidenceRef]
    model_id: str | None


class PurchaseReason(m.Model):
    id: str
    alternative_id: m.Id
    title: str
    metric: str
    detail: str
    caveat: str
    evidence_refs: list[m.EvidenceRef]
    kind: Literal["recommend", "conditional"]
    dimension_id: str | None = None
    narrative: str | None = None


class PurchaseAdvice(m.Model):
    result_id: m.Id
    priority: Literal["battery", "carry", "charging"]
    status: Literal["generated", "insufficient", "model_unavailable"]
    reason: PurchaseReason | None
    model: str | None
    message: str
    dimensions: list[PurchaseDimension] = Field(default_factory=list)
    next_check: PurchaseCheck | None = None
    tradeoff: PurchaseDimension | None = None
    inspected_dimension_id: str | None = None


class JdAuthorizationStart(m.Model):
    attempt: str
    authorize_url: str


class JdAuthorizationStatus(m.Model):
    status: Literal["pending", "authorized", "cancelled", "failed"]


class Health(m.Model):
    ready: bool
    mysql: bool
    redis: bool
    schema_ready: bool


class AuditRecord(m.Model):
    alternative_id: m.Id
    evidence_ref: m.EvidenceRef
    source_kind: str
    value: m.EvidenceValue
    unit_converted: bool


class AuditGroup(m.Model):
    group_id: m.Id
    metric_id: m.Key
    title: str
    unit: str
    status: Literal['comparable','reference_only','conflict','missing']
    reasons: list[str]
    conditions: dict[str,str]
    missing_conditions: list[str]
    missing_alternative_ids: list[m.Id]
    conflicting_alternative_ids: list[m.Id]
    records: list[AuditRecord]


class AuditAction(m.Model):
    action_id: m.Id
    kind: Literal['add_screenshot','provide_review_link','refresh_sources']
    group_id: str | None
    alternative_ids: list[m.Id]
    message: str
    automatic: Literal[False]


class EvidenceAudit(m.Model):
    task_id: m.Id
    run_id: m.Id
    task_revision: int
    result_id: m.Id
    rules_version: str
    groups: list[AuditGroup]
    counts: dict[str,int]
    actions: list[AuditAction]
    automatic_agent: Literal[False]
    notices: list[str]


class AgentLimits(m.Model):
    model_calls: Annotated[int,Field(ge=1,le=8)] = 5
    tool_calls: Annotated[int,Field(ge=1,le=10)] = 6
    seconds: Annotated[int,Field(ge=15,le=300)] = 180
    source_reads: Annotated[int,Field(ge=0,le=8)] = 4


class JdQuoteInput(m.Model):
    """User-confirmed JD observation scoped to one candidate in one purchase request."""
    alternative_id: m.Id
    product_id: m.Id
    variant_id: m.Id | None
    amount: m.Amount
    kind: Literal["页面标价", "页面显示价", "补贴后价", "券后价", "会员价", "新人价", "到手价"]
    observed_at: m.AwareDatetime
    storage_gb: Annotated[int, Field(strict=True, ge=64, le=16384)]
    ram_gb: Annotated[int, Field(strict=True, ge=1, le=64)] | None = None
    confirmed: Literal[True]

    @model_validator(mode="before")
    @classmethod
    def explicit_confirmation(cls, data):
        if isinstance(data, dict) and data.get("confirmed") is not True:
            raise ValueError("Explicit confirmation required")
        return data

    @model_validator(mode="after")
    def positive(self):
        from decimal import Decimal
        if Decimal(self.amount) <= 0:
            raise ValueError("Expected a positive device price")
        return self


class JdQuoteCheck(JdQuoteInput):
    status: Literal["usable", "conditional", "expired", "unverified"]
    note: m.ShortText


class AgentStart(m.Model):
    result_id: m.Id
    mode: Literal["audit", "purchase"] = "audit"
    goal: Annotated[str,Field(min_length=1,max_length=300)] = '核对当前证据，优先补查官方规格与媒体实测；无法确认时说明缺口。'
    limits: AgentLimits = Field(default_factory=AgentLimits)
    jd_quotes: Annotated[list[JdQuoteInput], Field(max_length=6)] = Field(default_factory=list)
    previous_job_id: m.Id | None = None

    @model_validator(mode="after")
    def purchase_goal(self):
        if self.previous_job_id and self.mode != "purchase":
            raise ValueError("Continuation requires purchase mode")
        if self.jd_quotes and self.mode != "purchase":
            raise ValueError("Device quotes require purchase mode")
        if len({q.alternative_id for q in self.jd_quotes}) != len(self.jd_quotes):
            raise ValueError("Duplicate quotes for one candidate")
        if self.mode == "purchase" and ("goal" not in self.model_fields_set or not self.goal.strip()):
            raise ValueError("A purchase goal is required")
        return self


ShoppingField = Literal["carry", "battery", "charging", "price", "storage", "ram",
                        "cpu_efficiency", "gpu_efficiency", "display_refresh", "display_sdr", "display_density",
                        "camera_readout", "camera_burst", "memory_bandwidth"]


class ShoppingIntent(m.Model):
    budget: m.Amount | None
    min_storage_gb: m.PositiveInt | None
    min_ram_gb: m.PositiveInt | None
    max_weight_g: m.PositiveInt | None
    priorities: Annotated[list[ShoppingField], Field(max_length=14)]
    excluded: Annotated[list[ShoppingField], Field(max_length=14)]
    clarifications: list[m.Text]
    interpretation: Literal["rules", "model_assisted"]

    @model_validator(mode="after")
    def disjoint(self):
        all_fields = self.priorities + self.excluded
        if len(set(all_fields)) != len(all_fields):
            raise ValueError("Ambiguous priorities")
        return self


class ShoppingFact(m.Model):
    field: ShoppingField
    display: m.ShortText
    evidence_refs: Annotated[list[m.EvidenceRef], Field(min_length=1)]


class ShoppingCandidate(m.Model):
    alternative_id: m.Id
    label: m.ShortText
    state: Literal["eligible", "pending", "excluded"]
    reasons: list[m.Text]
    facts: Annotated[list[ShoppingFact], Field(max_length=14)]
    jd_quote: JdQuoteCheck | None = None


class ShoppingGap(m.Model):
    alternative_id: m.Id
    field: ShoppingField
    action: Literal["official", "media", "price", "ask"]
    message: m.Text


class ShoppingDecision(m.Model):
    result_id: m.Id
    intent: ShoppingIntent
    status: Literal["recommend", "tradeoff", "insufficient", "no_match", "clarify"]
    summary: m.Text
    tradeoff: str
    rows: Annotated[list[ShoppingCandidate], Field(max_length=6)]
    gaps: Annotated[list[ShoppingGap], Field(max_length=84)]
    follow_up: str
    explanation_source: Literal["rules", "model_selected"] = "rules"
    explanation_evidence_refs: Annotated[list[m.EvidenceRef],Field(max_length=84)] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent(self):
        ids = {row.alternative_id for row in self.rows}
        if len(ids) != len(self.rows) or any(g.alternative_id not in ids for g in self.gaps):
            raise ValueError("Unknown or duplicate shopping candidate")
        if any(row.jd_quote and row.jd_quote.alternative_id != row.alternative_id for row in self.rows):
            raise ValueError("Device price belongs to a different candidate")
        if self.status == "recommend" and not any(row.state == "eligible" for row in self.rows):
            raise ValueError("A recommendation requires eligible evidence")
        facts={(ref.evidence_id,ref.version) for row in self.rows for fact in row.facts for ref in fact.evidence_refs}
        explanation={(ref.evidence_id,ref.version) for ref in self.explanation_evidence_refs}
        if not explanation <= facts or (self.explanation_source=="model_selected" and not explanation):
            raise ValueError("Explanation must use verified current facts")
        return self


class IntentChange(m.Model):
    field: Literal["budget","min_storage_gb","min_ram_gb","max_weight_g","priorities","excluded"]
    before: str | None
    after: str | None


class ShoppingContinuation(m.Model):
    previous_job_id: m.Id
    previous_status: Literal["recommend","tradeoff","insufficient","no_match","clarify"]
    current_status: Literal["recommend","tradeoff","insufficient","no_match","clarify"]
    current_result_id: m.Id
    changes: Annotated[list[IntentChange],Field(max_length=6)]
    clarification_pending: bool


class AgentModelStatus(m.Model):
    ready: bool
    provider: str
    model: str
    inference_location: Literal['local_pc','configured_service']


class AgentEvent(m.Model):
    sequence: int
    at: m.AwareDatetime
    tool: str
    status: Literal['completed','failed','stopped']
    message: str
    arguments: dict[str,str]


class AgentReport(m.Model):
    job_id: m.Id
    previous_job_id: m.Id | None = None
    mode: Literal["audit", "purchase"] = "audit"
    shopping: ShoppingDecision | None = None
    continuation: ShoppingContinuation | None = None
    task_id: m.Id
    state: Literal['queued','running','completed','needs_input','cancelled','superseded','budget_exhausted','failed']
    goal: str
    model: AgentModelStatus
    base_result_id: m.Id
    current_result_id: m.Id
    expected_revision: int
    expected_run_id: m.Id
    limits: AgentLimits
    usage: dict[str,int]
    events: list[AgentEvent]
    requests: list[str]
    stop_reason: str | None
    created_at: m.AwareDatetime
    updated_at: m.AwareDatetime
    started_at: m.AwareDatetime | None

    @model_validator(mode="after")
    def current_decision(self):
        if self.shopping and (self.mode != "purchase" or self.shopping.result_id != self.current_result_id):
            raise ValueError("Shopping decision from another result")
        if self.continuation and (self.mode!="purchase" or not self.shopping or
                self.continuation.previous_job_id!=self.previous_job_id or
                self.continuation.current_result_id!=self.current_result_id or
                self.continuation.current_status!=self.shopping.status or
                len({c.field for c in self.continuation.changes})!=len(self.continuation.changes)):
            raise ValueError("Continuation from another decision")
        return self


def agent_public(report):
    # Old durable jobs have neither of the optional purchase fields.
    return {key:report[key] for key in AgentReport.model_fields if key in report}
