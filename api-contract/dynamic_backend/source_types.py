"""Source data contracts shared by parsers, discovery and ingestion."""
from __future__ import annotations

from dataclasses import dataclass, field
import re


@dataclass
class Fact:
    key: str
    label: str
    value: dict
    excerpt: str
    conditions: list[dict] = field(default_factory=list)


@dataclass
class ParsedSource:
    url: str
    platform: str | None
    source_kind: str
    status: str
    message: str
    title: str | None = None
    brand: str | None = None
    category: str | None = None
    external_id: str | None = None
    identity_status: str = 'unresolved'
    facts: list[Fact] = field(default_factory=list)
    raw: bytes | None = field(default=None, repr=False)
    collected_at: str | None = None
    model_hint: str | None = None
    origin: str = 'user_input'
    for_records: list[int] = field(default_factory=list)
    price_quotes: list[dict] = field(default_factory=list)
    related_videos: list[str] = field(default_factory=list)
    video_metadata: dict | None = None


class SourceFailure(Exception):
    def __init__(self,status,message):
        self.status,self.message=status,message
        super().__init__(message)


def clean(text):
    return re.sub(r'\s+',' ',str(text)).strip()[:300]
