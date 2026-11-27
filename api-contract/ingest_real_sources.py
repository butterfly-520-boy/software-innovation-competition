"""Explicit operator import/refresh of registered public specs; never imported on app startup."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from real_api import LiveStore
from real_sources import CATALOG, fetch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--verified-snapshots', type=Path, help='Import previously downloaded raw HTML; no fabricated metrics')
    parser.add_argument('--data-dir', type=Path)
    args = parser.parse_args()
    store = LiveStore(args.data_dir)
    names = ['iphone16pro', 'iphone16promax', 'ipadpro13m4', 'macbookair13m4', 'watchseries10', 'sony6700', 'sonywh1000xm5']
    report = []
    for p, name in zip(CATALOG, names):
        try:
            raw = (args.verified_snapshots/(name+'.html')).read_bytes() if args.verified_snapshots else fetch(p)
            if args.verified_snapshots:
                # Preserve original collection date; local re-import is not a new network collection.
                checked = json.loads((args.verified_snapshots/'probe-report.json').read_text(encoding='utf-8'))
                record = next(r for r in checked if r['source'] == name)
                # The initial Windows probe wrote text files with CRLF. Recover exact
                # original bytes only when their hash matches the network record.
                if hashlib.sha256(raw).hexdigest() != record['sha256']:
                    raw = raw.replace(b'\r\n', b'\n')
                if record['url'] != p.url or record['sha256'] != hashlib.sha256(raw).hexdigest():
                    raise ValueError('Snapshot provenance does not match probe record')
            snapshot = store.snapshot(p, raw)
            if args.verified_snapshots:
                snapshot['collected_at'] = datetime.fromtimestamp((args.verified_snapshots/(name+'.html')).stat().st_mtime, timezone.utc).isoformat()
                snapshot['timestamp_basis'] = 'original probe file creation; approximate collection time'
                store.put('source', p.id, snapshot)
            report.append(dict(product_id=p.id, category=p.category, facts=len(snapshot['facts']), snapshot=snapshot))
        except Exception as exc:
            report.append(dict(product_id=p.id, error=type(exc).__name__+': '+str(exc)))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
