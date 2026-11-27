"""Worker process: MySQL outbox recovery + Redis queue + fenced renewable leases."""
import argparse
import logging
import threading
import time
import redis
from sqlalchemy.exc import SQLAlchemyError

from .service import Backend

LOG=logging.getLogger('dynamic-worker')


def run_once(backend,block=False):
    backend.dispatch()
    item=backend.redis.brpop(backend.queue,timeout=1) if block else None
    runid=item[1] if item else backend.redis.rpop(backend.queue)
    if not runid: return False
    task=backend.repo.claim(runid)
    if not task: return True # At-least-once deliveries are harmless.
    stop=threading.Event()
    def renew():
        while not stop.wait(max(1,backend.settings.lease_seconds/3)):
            try:
                if not backend.repo.heartbeat(runid,task['lease_token']): return
            except SQLAlchemyError:
                LOG.warning('Lease renewal failed; commit remains fenced')
    heartbeat=threading.Thread(target=renew,daemon=True)
    heartbeat.start()
    try:
        backend.process(task)
    except Exception as exc:
        # Log type and opaque job ID only; do not expose URLs, credentials or HTML.
        LOG.error('Job %s failed: %s',runid,type(exc).__name__)
        backend.repo.retry(runid,task['lease_token'])
    finally:
        stop.set(); heartbeat.join(timeout=3)
    return True


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--once',action='store_true'); args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format='%(levelname)s %(message)s')
    backend=Backend()
    try:
        if not backend.repo.schema_ready(): raise RuntimeError('Run init_database.py first')
        if args.once: run_once(backend); return
        from .comparison import RULES_VERSION
        LOG.info('Worker ready; rules=%s; MySQL persistence and Redis queue',RULES_VERSION)
        while True:
            try: run_once(backend,block=True)
            except (redis.RedisError,SQLAlchemyError) as exc:
                LOG.warning('Service temporarily unavailable: %s; retrying',type(exc).__name__); time.sleep(2)
    except KeyboardInterrupt: pass
    finally: backend.close()


if __name__=='__main__': main()
