"""Observed public artifacts and auditable provider bundles (no session credentials)."""
from dataclasses import dataclass
import hashlib
import json


@dataclass
class PublicArtifact:
    url: str
    raw: bytes
    sha256: str
    storage_key: str
    collected_at: str

    def step(self):
        return dict(url=self.url,snapshot_sha256=self.sha256,storage_key=self.storage_key,collected_at=self.collected_at)


def bundle_artifacts(artifacts):
    return json.dumps(dict(bundle_version=1,artifacts=[dict(**a.step(),payload=json.loads(a.raw)) for a in artifacts]),ensure_ascii=False,separators=(',',':')).encode('utf-8')
