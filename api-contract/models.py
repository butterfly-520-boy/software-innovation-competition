"""Executable API contract. These models describe data, not product intelligence."""

from __future__ import annotations

from typing import Annotated, Generic, Literal, TypeVar

from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, StrictBool, StrictFloat,
    StrictInt, StringConstraints, model_validator,
)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,95}$")]
Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.]{0,95}$")]
Text = Annotated[str, StringConstraints(min_length=1, max_length=20000)]
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=300)]
PositiveInt = Annotated[StrictInt, Field(ge=1)]
Amount = Annotated[str, StringConstraints(pattern=r"^(0|[1-9][0-9]{0,11})(\.[0-9]{1,2})?$")]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Category = Key
Entry = Literal["share", "search", "upload", "screen"]
ValueType = Literal["manufacturer_spec", "retailer_listing", "media_report", "user_provided", "model_estimate", "calculated"]


class NumberValue(Model):
    kind: Literal["number"]
    value: StrictFloat
    unit: ShortText


class MoneyValue(Model):
    kind: Literal["money"]
    amount: Amount
    currency: Currency


class BooleanValue(Model):
    kind: Literal["boolean"]
    value: StrictBool


class TextValue(Model):
    kind: Literal["text"]
    value: Text


class MissingValue(Model):
    kind: Literal["missing"]
    reason: Literal["unknown", "unavailable", "not_applicable"]
    explanation: ShortText


KnownValue = Annotated[NumberValue | MoneyValue | BooleanValue | TextValue, Field(discriminator="kind")]
Value = Annotated[NumberValue | MoneyValue | BooleanValue | TextValue | MissingValue, Field(discriminator="kind")]


class SeriesPoint(Model):
    x: StrictFloat
    y: StrictFloat | None


class SeriesValue(Model):
    kind: Literal["series"]
    x_unit: ShortText
    y_unit: ShortText
    points: Annotated[list[SeriesPoint], Field(min_length=2)]

    @model_validator(mode="after")
    def ordered_points(self):
        if any(a.x >= b.x for a, b in zip(self.points, self.points[1:])):
            raise ValueError("Evidence series x coordinates must be strictly increasing")
        return self


EvidenceValue = Annotated[NumberValue | MoneyValue | BooleanValue | TextValue | MissingValue | SeriesValue, Field(discriminator="kind")]


class Attribute(Model):
    key: Key
    label: ShortText
    value: KnownValue


class Variant(Model):
    variant_id: Id
    product_id: Id
    label: ShortText
    attributes: list[Attribute]


class Product(Model):
    product_id: Id
    category_id: Category
    brand: ShortText
    model: ShortText
    aliases: list[ShortText]
    variants: list[Variant]
    available_metric_ids: list[Key]


class ProductItem(Model):
    product_id: Id
    variant_id: Id | None = None
    quantity: Annotated[StrictInt, Field(ge=1, le=100)] = 1


class Alternative(Model):
    alternative_id: Id
    label: ShortText
    items: Annotated[list[ProductItem], Field(min_length=1, max_length=20)]


class Budget(Model):
    amount: Amount
    currency: Currency
    basis: Literal["total_purchase", "incremental_spend", "unspecified"] = "unspecified"


class Constraints(Model):
    budget: Budget | None = None
    use_cases: Annotated[list[ShortText], Field(max_length=10)] = Field(default_factory=list)
    priorities: Annotated[list[Key], Field(max_length=20)] = Field(default_factory=list)
    owned_items: Annotated[list[ProductItem], Field(max_length=20)] = Field(default_factory=list)


class QueryPayload(Model):
    text: Text


class ProductPayload(Model):
    product_id: Id
    variant_id: Id | None = None


class LinkPayload(Model):
    url: HttpUrl
    shared_title: ShortText | None = None


class AssetPayload(Model):
    asset_id: Id
    ocr_revision: PositiveInt | None = None
    target_product_id: Id | None = None


class QueryInput(Model):
    kind: Literal["query"]
    entry: Literal["search"]
    payload: QueryPayload


class ProductInput(Model):
    kind: Literal["product_ref"]
    entry: Literal["search", "share"]
    payload: ProductPayload


class LinkInput(Model):
    kind: Literal["link"]
    entry: Literal["share", "upload"]
    payload: LinkPayload


class AssetInput(Model):
    kind: Literal["asset_ref"]
    entry: Literal["share", "upload", "screen"]
    payload: AssetPayload


class TextInput(Model):
    kind: Literal["text"]
    entry: Literal["upload"]
    payload: QueryPayload


Input = Annotated[QueryInput | ProductInput | LinkInput | AssetInput | TextInput, Field(discriminator="kind")]
Inputs = Annotated[list[Input], Field(min_length=1, max_length=20)]


class TaskCreate(Model):
    inputs: Inputs
    alternatives: Annotated[list[Alternative], Field(max_length=6)] = Field(default_factory=list)
    constraints: Constraints = Field(default_factory=Constraints)


class TaskPatch(Model):
    # Absent means preserve; a supplied object/array replaces the entire field.
    constraints: Constraints | None = None
    alternatives: Annotated[list[Alternative], Field(max_length=6)] | None = None

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("Supply constraints or alternatives; explicit null is not allowed")
        return self

    model_config = ConfigDict(extra="forbid", json_schema_extra={
        "anyOf": [{"required": ["constraints"]}, {"required": ["alternatives"]}],
        "allOf": [
            {"if": {"required": [k]}, "then": {"properties": {k: {"not": {"type": "null"}}}}}
            for k in ("constraints", "alternatives")
        ],
    })


class InputsAppend(Model):
    inputs: Inputs
    add_to_comparison: StrictBool = False


class RunCreate(Model):
    reason: Literal["retry", "refresh"]


class Asset(Model):
    asset_id: Id
    mime_type: Literal["image/png", "image/jpeg", "image/webp"]
    size_bytes: Annotated[StrictInt, Field(ge=1, le=10485760)]
    state: Literal["stored"]
    created_at: AwareDatetime


class EvidenceRef(Model):
    evidence_id: Id
    version: PositiveInt


class EvidenceBasis(Model):
    kind: Literal["evidence"]
    refs: Annotated[list[EvidenceRef], Field(min_length=1)]


class CalculationBasis(Model):
    kind: Literal["calculation"]
    method_id: Key
    method_version: ShortText
    input_refs: Annotated[list[EvidenceRef], Field(min_length=1)]


class UnavailableBasis(Model):
    kind: Literal["unavailable"]
    explanation: ShortText


Basis = Annotated[EvidenceBasis | CalculationBasis | UnavailableBasis, Field(discriminator="kind")]


class Datum(Model):
    alternative_id: Id
    value: Value
    value_type: ValueType
    basis: Basis

    @model_validator(mode="after")
    def check_missing(self):
        if (self.value.kind == "missing") != (self.basis.kind == "unavailable"):
            raise ValueError("Missing values require unavailable basis, and vice versa")
        if self.value_type == "calculated" and self.value.kind != "missing" and self.basis.kind != "calculation":
            raise ValueError("Calculated values require calculation provenance")
        return self

    model_config = ConfigDict(extra="forbid", json_schema_extra={"allOf": [
        {
            "if": {"properties": {"value": {"properties": {"kind": {"const": "missing"}}}}},
            "then": {"properties": {"basis": {"properties": {"kind": {"const": "unavailable"}}}}},
            "else": {"properties": {"basis": {"properties": {"kind": {"not": {"const": "unavailable"}}}}}},
        },
        {
            "if": {"properties": {"value_type": {"const": "calculated"}, "value": {"properties": {"kind": {"not": {"const": "missing"}}}}}},
            "then": {"properties": {"basis": {"properties": {"kind": {"const": "calculation"}}}}},
        },
    ]})


class WebLocator(Model):
    kind: Literal["web"]
    section: ShortText


class ImageLocator(Model):
    kind: Literal["image"]
    page: PositiveInt = 1
    # Normalized [left, top, right, bottom]; semantic order checked at runtime.
    bbox: Annotated[list[Annotated[StrictFloat, Field(ge=0, le=1)]], Field(min_length=4, max_length=4)]

    @model_validator(mode="after")
    def ordered_box(self):
        left, top, right, bottom = self.bbox
        if not (left < right and top < bottom):
            raise ValueError("Bounding box must have positive area")
        return self


class VideoLocator(Model):
    kind: Literal["video"]
    timestamp_ms: Annotated[StrictInt, Field(ge=0)]


Locator = Annotated[WebLocator | ImageLocator | VideoLocator, Field(discriminator="kind")]


class WebSource(Model):
    kind: Literal["web"]
    source_id: Id
    title: ShortText
    url: HttpUrl
    published_at: AwareDatetime | None = None
    collected_at: AwareDatetime
    locator: Locator


class AssetSource(Model):
    kind: Literal["asset"]
    asset_id: Id
    locator: ImageLocator
    collected_at: AwareDatetime


class TextSource(Model):
    kind: Literal["user_text"]
    input_index: Annotated[StrictInt, Field(ge=0)]
    excerpt: Text
    collected_at: AwareDatetime


Source = Annotated[WebSource | AssetSource | TextSource, Field(discriminator="kind")]


class Evidence(Model):
    evidence_id: Id
    version: PositiveInt
    product_id: Id
    variant_id: Id | None = None
    metric_id: Key
    value: EvidenceValue
    conditions: list[Attribute]
    evidence_type: ValueType
    source: Source
    extraction_status: Literal["unverified", "reviewed", "needs_review"]


class CorrectionChanges(Model):
    value: EvidenceValue | None = None
    conditions: list[Attribute] | None = None

    @model_validator(mode="after")
    def nonempty(self):
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("Supply value or conditions, without explicit null")
        return self

    model_config = ConfigDict(extra="forbid", json_schema_extra={
        "anyOf": [{"required": ["value"]}, {"required": ["conditions"]}],
        "allOf": [
            {"if": {"required": [k]}, "then": {"properties": {k: {"not": {"type": "null"}}}}}
            for k in ("value", "conditions")
        ],
    })


class CorrectionCreate(Model):
    base_evidence_version: PositiveInt
    changes: CorrectionChanges
    reason: ShortText


class Issue(Model):
    code: Key
    message: ShortText
    source_id: Id | None = None
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    retryable: StrictBool


class Confirmation(Model):
    code: Literal["ambiguous_product", "ambiguous_variant", "budget_basis"]
    message: ShortText
    candidate_product_ids: list[Id]
    resolve_via: Literal["patch_task"] = "patch_task"


RunState = Literal["queued", "running", "needs_confirmation", "succeeded", "failed", "superseded"]


class Run(Model):
    run_id: Id
    task_id: Id
    task_revision: PositiveInt
    state: RunState
    stage: Literal["resolve", "acquire", "extract", "analyze", "complete"]
    reason: Literal["initial", "inputs_changed", "conditions_changed", "correction", "retry", "refresh"]
    result_id: Id | None
    issues: list[Issue]
    confirmations: list[Confirmation]
    created_at: AwareDatetime
    updated_at: AwareDatetime
    poll_after_ms: Annotated[StrictInt, Field(ge=0, le=60000)]


class Task(Model):
    task_id: Id
    revision: PositiveInt
    inputs: list[Input]
    alternatives: list[Alternative]
    constraints: Constraints
    active_run: Run
    latest_result_id: Id | None
    result_is_current: StrictBool
    created_at: AwareDatetime
    updated_at: AwareDatetime


class Claim(Model):
    text: Text
    evidence_refs: list[EvidenceRef]
    scope: ShortText


class SummaryBlock(Model):
    block_id: Id
    type: Literal["summary"]
    title: ShortText
    claims: Annotated[list[Claim], Field(min_length=1)]


class MetricBlock(Model):
    block_id: Id
    type: Literal["metric_comparison"]
    title: ShortText
    metric_id: Key
    unit: ShortText
    comparability: Literal["comparable", "not_comparable", "unknown"]
    conditions_note: ShortText
    data: Annotated[list[Datum], Field(min_length=1)]

    @model_validator(mode="after")
    def check_units(self):
        for datum in self.data:
            value = datum.value
            if value.kind not in ("number", "money", "missing"):
                raise ValueError("Metric charts accept number/money/missing; text belongs in a matrix")
            unit = value.unit if value.kind == "number" else value.currency if value.kind == "money" else self.unit
            if unit != self.unit:
                raise ValueError("Datum unit must match the metric block unit")
        return self


class Series(Model):
    alternative_id: Id
    points: Annotated[list[SeriesPoint], Field(min_length=2)]
    value_type: ValueType
    basis: EvidenceBasis | CalculationBasis

    @model_validator(mode="after")
    def check_points(self):
        if any(a.x >= b.x for a, b in zip(self.points, self.points[1:])):
            raise ValueError("Series x coordinates must be strictly increasing")
        if self.value_type == "calculated" and self.basis.kind != "calculation":
            raise ValueError("Calculated series require calculation provenance")
        return self


class Axis(Model):
    label: ShortText
    unit: ShortText


class SeriesBlock(Model):
    block_id: Id
    type: Literal["series_chart"]
    title: ShortText
    metric_id: Key
    x_axis: Axis
    y_axis: Axis
    comparability: Literal["comparable", "not_comparable", "unknown"]
    conditions_note: ShortText
    series: Annotated[list[Series], Field(min_length=1)]


class MatrixRow(Model):
    capability_id: Key
    label: ShortText
    cells: Annotated[list[Datum], Field(min_length=1)]


class MatrixBlock(Model):
    block_id: Id
    type: Literal["capability_matrix"]
    title: ShortText
    rows: Annotated[list[MatrixRow], Field(min_length=1)]


class IssuesBlock(Model):
    block_id: Id
    type: Literal["evidence_issues"]
    title: ShortText
    issues: Annotated[list[Issue], Field(min_length=1)]


Block = Annotated[SummaryBlock | MetricBlock | SeriesBlock | MatrixBlock | IssuesBlock, Field(discriminator="type")]


class Result(Model):
    result_id: Id
    task_id: Id
    task_revision: PositiveInt
    run_id: Id
    schema_version: Literal[1]
    quality: Literal["complete", "partial"]
    alternatives: list[Alternative]
    blocks: Annotated[list[Block], Field(min_length=1)]
    evidence_refs: list[EvidenceRef]
    model_version: ShortText
    rules_version: ShortText
    created_at: AwareDatetime

    @model_validator(mode="after")
    def check_references(self):
        ids = [alt.alternative_id for alt in self.alternatives]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate alternative IDs")
        declared = {(r.evidence_id, r.version) for r in self.evidence_refs}
        block_ids = [b.block_id for b in self.blocks]
        if len(block_ids) != len(set(block_ids)):
            raise ValueError("Duplicate block IDs")

        def check_refs(refs):
            if any((r.evidence_id, r.version) not in declared for r in refs):
                raise ValueError("Block evidence reference is not declared by Result")

        for block in self.blocks:
            if block.type == "summary":
                for claim in block.claims:
                    check_refs(claim.evidence_refs)
            if block.type == "evidence_issues":
                for issue in block.issues:
                    check_refs(issue.evidence_refs)
            data = block.data if block.type == "metric_comparison" else block.series if block.type == "series_chart" else [c for row in block.rows for c in row.cells] if block.type == "capability_matrix" else []
            for datum in data:
                if datum.alternative_id not in ids:
                    raise ValueError("Block refers to unknown alternative")
                if datum.basis.kind == "evidence":
                    check_refs(datum.basis.refs)
                elif datum.basis.kind == "calculation":
                    check_refs(datum.basis.input_refs)
        return self


class MetricDefinition(Model):
    metric_id: Key
    label: ShortText
    unit: ShortText
    category_ids: list[Category]
    required_condition_keys: list[Key]


class CategoryCapability(Model):
    category_id: Category
    label: ShortText
    metric_ids: list[Key]
    supported_block_types: list[Literal["summary", "metric_comparison", "series_chart", "capability_matrix", "evidence_issues"]]


class SourceCapability(Model):
    source_id: Id
    label: ShortText
    status: Literal["mock_only", "available", "unavailable"]


class Capabilities(Model):
    categories: list[CategoryCapability]
    metrics: list[MetricDefinition]
    sources: list[SourceCapability]
    input_kinds: list[Literal["query", "product_ref", "link", "asset_ref", "text"]]
    upload_max_bytes: Literal[10485760] = 10485760
    upload_mime_types: list[Literal["image/png", "image/jpeg", "image/webp"]]
    search_limit_max: Literal[50] = 50
    idempotency_ttl_seconds: Literal[86400] = 86400


class SearchResult(Model):
    items: list[Product]
    next_cursor: str | None
    coverage: Literal["mock_catalog", "indexed_sources"]


class InputMutation(Model):
    added_input_indexes: list[Annotated[StrictInt, Field(ge=0)]]
    task: Task


class CorrectionMutation(Model):
    correction_id: Id
    corrected_evidence: Evidence
    task: Task


class Meta(Model):
    data_mode: Literal["mock", "live"]
    request_id: Id


T = TypeVar("T")


class Envelope(Model, Generic[T]):
    data: T
    meta: Meta


class ErrorDetails(Model):
    current_revision: PositiveInt | None = None
    fields: list[str] = Field(default_factory=list)


class ErrorInfo(Model):
    code: ShortText
    message: Text
    retryable: StrictBool
    details: ErrorDetails


class ErrorResponse(Model):
    error: ErrorInfo
    meta: Meta
