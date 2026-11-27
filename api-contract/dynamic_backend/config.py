from dataclasses import dataclass, field
import os
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    redis_url: str = field(repr=False)
    data_dir: Path
    namespace: str = 'digitalselection'
    lease_seconds: int = 180
    retry_seconds: int = 10
    dispatch_seconds: int = 30
    max_attempts: int = 3

    @classmethod
    def load(cls):
        values = {}
        envfile = ROOT/'deploy/.env'
        if envfile.exists():
            values.update(line.split('=', 1) for line in envfile.read_text(encoding='utf-8').splitlines() if line and not line.startswith('#'))
        values.update(os.environ)
        db, cache = values.get('DATABASE_URL', ''), values.get('REDIS_URL', '')
        if urlsplit(db).scheme != 'mysql+pymysql' or urlsplit(cache).scheme not in ('redis', 'rediss'):
            raise ValueError('Configure MySQL DATABASE_URL and Redis REDIS_URL; no SQLite fallback is supported.')
        namespace = values.get('BACKEND_NAMESPACE', 'digitalselection')
        if not namespace.replace('_','').replace('-','').isalnum():
            raise ValueError('Invalid backend namespace')
        return cls(db, cache, Path(values.get('BACKEND_DATA_DIR', ROOT/'api-contract/var/dynamic')), namespace)
