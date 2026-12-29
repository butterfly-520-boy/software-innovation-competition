"""Shared primitives with no database, transport or application imports."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4


def utcnow() -> datetime:
    """MySQL stores naive UTC. Convert to an aware timestamp at the wire boundary."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def stamp(value: datetime | None) -> str | None:
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def uid(prefix: str) -> str:
    return prefix + "_" + uuid4().hex


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def payload_hash(value) -> str:
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def issue(code: str, message: str, retryable: bool = False) -> dict:
    return dict(code=code, message=message[:300], retryable=retryable, evidence_refs=[])


class BackendError(Exception):
    def __init__(self, status, code, message, **details):
        self.status = status
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)
