"""Independent durable Agent worker; analysis worker remains available during waits."""
import logging
import threading
import time
from .agent import AgentExecutor
from .service import Backend

LOG=logging.getLogger('agent-worker')


def run_once(backend,model=None):
    executor=AgentExecutor(backend,model);report=executor.store.claim()
    if not report:return False
    stop=threading.Event()
    def renew():
        while not stop.wait(10):
            try:
                if not executor.store.heartbeat(report['job_id']):return
            except Exception:LOG.warning('Agent lease renewal unavailable; commit remains fenced')
    heartbeat=threading.Thread(target=renew,daemon=True);heartbeat.start()
    try:executor.run(report)
    except Exception as exc:
        LOG.error('Agent %s failed: %s',report['job_id'],type(exc).__name__)
        report.update(state='failed',shopping=None,continuation=None,requests=[],stop_reason='执行器暂时不可用；记录已保留，未编造补查结果。')
        executor.store.save(report)
    finally:stop.set();heartbeat.join(timeout=2)
    return True


def main():
    logging.basicConfig(level=logging.INFO,format='%(levelname)s %(message)s');backend=Backend()
    try:
        if not backend.repo.schema_ready():raise RuntimeError('Run init_database.py first')
        LOG.info('Agent worker ready; local model decisions, restricted tools')
        while True:
            try:
                if not run_once(backend):time.sleep(1)
            except Exception as exc:LOG.warning('Agent queue unavailable: %s',type(exc).__name__);time.sleep(2)
    except KeyboardInterrupt:pass
    finally:backend.close()


if __name__=='__main__':main()
