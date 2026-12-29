"""MySQL run leases and transactional outbox. Redis wakeups can be delivered more than once."""
from datetime import timedelta

from sqlalchemy import and_, delete, or_, select, update

from . import schema as s
from .common import issue, uid, utcnow


class RunQueue:
    def __init__(self, engine, settings):
        self.engine = engine
        self.settings = settings

    @staticmethod
    def _lock_task(c, run_id):
        # All multi-row operations acquire task -> run to match the API mutation path.
        task_id = c.execute(select(s.run.c.task_id).where(s.run.c.run_id == run_id)).scalar()
        if task_id is None:
            return None
        return c.execute(select(s.task).where(s.task.c.task_id == task_id)
                         .with_for_update()).mappings().one()

    def claim(self, runid):
        with self.engine.begin() as c:
            task = self._lock_task(c, runid)
            if task is None or task["active_run_id"] != runid:
                return None
            row = c.execute(select(s.run).where(s.run.c.run_id == runid)
                            .with_for_update()).mappings().first()
            now = utcnow()
            if not row or row["state"] not in ("queued", "running"):
                return None
            if row["state"] == "running" and row["lease_until"] and row["lease_until"] > now:
                return None
            if row["attempts"] >= self.settings.max_attempts:
                c.execute(update(s.run).where(s.run.c.run_id == runid).values(
                    state="failed", issues=[issue("retry_limit", "任务多次中断，已停止自动重试。", True)],
                    lease_token=None, lease_until=None, updated_at=now))
                c.execute(update(s.task).where(s.task.c.task_id == task["task_id"])
                          .values(state="failed", updated_at=now))
                c.execute(delete(s.outbox).where(s.outbox.c.run_id == runid))
                return None
            token = uid("lease")
            c.execute(update(s.run).where(s.run.c.run_id == runid).values(
                state="running", stage="acquire", lease_token=token, attempts=row["attempts"] + 1,
                lease_until=now + timedelta(seconds=self.settings.lease_seconds), updated_at=now))
            c.execute(update(s.task).where(s.task.c.task_id == task["task_id"])
                      .values(state="running", stage="acquire", updated_at=now))
            return dict(task, run_id=runid, lease_token=token, reason=row["reason"])

    def heartbeat(self, runid, token):
        with self.engine.begin() as c:
            now = utcnow()
            changed = c.execute(update(s.run).where(
                s.run.c.run_id == runid, s.run.c.lease_token == token, s.run.c.state == "running",
            ).values(lease_until=now + timedelta(seconds=self.settings.lease_seconds)))
            return changed.rowcount == 1

    def dispatch(self, enqueue, limit=20):
        now = utcnow()
        due = or_(s.run.c.state == "queued", and_(
            s.run.c.state == "running", or_(s.run.c.lease_until <= now, s.run.c.lease_until.is_(None))))
        with self.engine.begin() as c:
            rows = c.execute(select(s.outbox).join(s.run).where(
                s.outbox.c.next_delivery_at <= now, due,
            ).limit(limit).with_for_update(skip_locked=True)).mappings().all()
            for row in rows:
                enqueue(row["run_id"])
                c.execute(update(s.outbox).where(s.outbox.c.run_id == row["run_id"]).values(
                    next_delivery_at=now + timedelta(seconds=self.settings.dispatch_seconds)))
            return len(rows)

    def retry(self, runid, token):
        with self.engine.begin() as c:
            task = self._lock_task(c, runid)
            if task is None or task["active_run_id"] != runid:
                return
            row = c.execute(select(s.run).where(s.run.c.run_id == runid, s.run.c.lease_token == token,
                                                s.run.c.state == "running").with_for_update()).mappings().first()
            if not row:
                return
            now = utcnow()
            state = "failed" if row["attempts"] >= self.settings.max_attempts else "queued"
            c.execute(update(s.run).where(s.run.c.run_id == runid).values(
                state=state, lease_token=None, lease_until=None,
                issues=[issue("worker_error", "后台处理暂时失败；任务已记录，可重试。", True)], updated_at=now))
            c.execute(update(s.task).where(s.task.c.task_id == row["task_id"], s.task.c.active_run_id == runid)
                      .values(state=state, updated_at=now))
            if state == "queued":
                c.execute(update(s.outbox).where(s.outbox.c.run_id == runid)
                          .values(next_delivery_at=now + timedelta(seconds=self.settings.retry_seconds)))
            else:
                c.execute(delete(s.outbox).where(s.outbox.c.run_id == runid))
