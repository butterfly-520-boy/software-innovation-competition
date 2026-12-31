"""Durable bounded agent jobs. A restarted in-flight decision fails closed."""
from datetime import timedelta
from sqlalchemy import select,insert,update
from . import schema as s
from .common import BackendError, uid, utcnow, stamp
from .jd_observations import validate_bindings
from .contracts import ShoppingIntent
from .agent_publication import checked_shopping,turn_context

TERMINAL={'completed','needs_input','cancelled','superseded','budget_exhausted','failed'}


class AgentStore:
    def __init__(self,repo):self.repo=repo
    def create(self,owner,taskid,key,body,model):
        with self.repo.engine.begin() as c:
            sk,kk,replay=self.repo._replay(c,owner+'|agent '+taskid,key,body)
            if replay:return replay
            task=self.repo._task(c,owner,taskid,lock=True)
            if task['state']!='succeeded' or not task['latest_result_id']:raise BackendError(409,'AGENT_NEEDS_RESULT','请先完成一次商品分析，再开始Agent补查。')
            if body['result_id']!=task['latest_result_id']:raise BackendError(412,'AGENT_STALE_RESULT','当前分析版本已变化，请先刷新页面。')
            active=c.execute(select(s.agent_job.c.job_id).where(s.agent_job.c.task_id==taskid,s.agent_job.c.state.not_in(list(TERMINAL)))).first()
            if active:raise BackendError(409,'AGENT_ALREADY_RUNNING','该分析已有Agent任务，请先查看或停止它。')
            result=c.execute(select(s.result.c.result_json).where(s.result.c.result_id==task['latest_result_id'])).scalar()
            if result['run_id']!=task['active_run_id']:raise BackendError(409,'AGENT_NEEDS_RESULT','当前分析版本尚未完成。')
            if body.get('mode') == 'purchase' and not result.get('alternatives'):
                raise BackendError(409, 'AGENT_EMPTY_COMPARE', '请先从货架选择商品，再按需求选购。')
            if body.get("jd_quotes"):
                validate_bindings(result, body["jd_quotes"])
            parent = None
            if body.get("previous_job_id"):
                parent = c.execute(select(s.agent_job.c.report_json).where(
                    s.agent_job.c.task_id == taskid,
                    s.agent_job.c.job_id == body["previous_job_id"])).scalar()
                # Check ownership through the locked task; a previous row must also
                # be a completed decision for precisely this analysis snapshot.
                if not parent or parent["mode"] != "purchase" or parent["state"] not in {"completed","needs_input","budget_exhausted"} or not parent.get("shopping"):
                    raise BackendError(422,"AGENT_BAD_PARENT","只能继续当前任务中已完成的一轮选购。")
                if (parent["task_id"] != taskid or parent["current_result_id"] != result["result_id"] or parent["expected_revision"] != task["revision"]
                        or parent["expected_run_id"] != task["active_run_id"]):
                    raise BackendError(412,"AGENT_STALE_PARENT","上一轮结果已变化，请按当前资料重新提交完整需求。")
                latest = c.execute(select(s.agent_job.c.job_id).where(s.agent_job.c.task_id == taskid).order_by(
                    s.agent_job.c.created_at.desc()).limit(1)).scalar()
                if latest != parent["job_id"]:
                    raise BackendError(409,"AGENT_PARENT_NOT_LATEST","请先读取最新一轮选购，再继续追问。")
            audit=c.execute(select(s.audit.c.report_json).where(s.audit.c.result_id==result['result_id'])).scalar()
            if not audit:raise BackendError(409,'AGENT_NEEDS_AUDIT','请刷新分析，先生成当前版本的证据核对记录。')
            jobid=uid('agent');now=utcnow()
            report=dict(job_id=jobid,task_id=taskid,state='queued',goal=body['goal'],model=model,base_result_id=result['result_id'],current_result_id=result['result_id'],expected_revision=task['revision'],expected_run_id=task['active_run_id'],
                limits=body['limits'],usage=dict(model_calls=0,tool_calls=0,analysis_updates=0,source_reads=0,input_tokens=0,output_tokens=0),events=[],requests=[],candidates={},executed=[],stop_reason=None,created_at=stamp(now),updated_at=stamp(now),started_at=None)
            report.update(mode=body.get('mode', 'audit'), shopping=None)
            if parent:
                report["previous_job_id"] = parent["job_id"]
                report["previous_intent"] = ShoppingIntent.model_validate(parent.get("committed_intent",parent["shopping"]["intent"])).model_dump(mode="json")
                if parent["shopping"]["status"]=="clarify" and not parent.get("committed_intent"):
                    raise BackendError(422,"AGENT_OLD_CLARIFICATION","旧版本澄清轮没有可验证的确认状态，请重新提交完整需求。")
                report["previous_status"] = parent["shopping"]["status"]
                report["previous_outcome"] = parent["shopping"]["status"]
            if body.get("jd_quotes"):
                report["jd_quotes"] = body["jd_quotes"]
            c.execute(insert(s.agent_job).values(job_id=jobid,task_id=taskid,state='queued',report_json=report,lease_until=None,created_at=now,updated_at=now))
            self.repo._save_replay(c,sk,kk,report);return report
    def get(self,owner,taskid,jobid=None):
        with self.repo.engine.connect() as c:
            self.repo._task(c,owner,taskid)
            q=select(s.agent_job.c.report_json).where(s.agent_job.c.task_id==taskid)
            if jobid:q=q.where(s.agent_job.c.job_id==jobid)
            report=c.execute(q.order_by(s.agent_job.c.created_at.desc()).limit(1)).scalar()
            if report is None:raise BackendError(404,'AGENT_NOT_FOUND','没有这条Agent任务。')
            return report
    def cancel(self,owner,taskid,jobid):
        with self.repo.engine.begin() as c:
            self.repo._task(c,owner,taskid,lock=True)
            row=c.execute(select(s.agent_job).where(s.agent_job.c.job_id==jobid,s.agent_job.c.task_id==taskid).with_for_update()).mappings().first()
            if not row:raise BackendError(404,'AGENT_NOT_FOUND','没有这条Agent任务。')
            report=dict(row['report_json'])
            if row['state'] not in TERMINAL:
                report.update(state='cancelled',stop_reason='用户停止；已经提交的资料分析可能继续完成。',updated_at=stamp(utcnow()))
                c.execute(update(s.agent_job).where(s.agent_job.c.job_id==jobid).values(state='cancelled',report_json=report,lease_until=None,updated_at=utcnow()))
            return report
    def claim(self):
        with self.repo.engine.begin() as c:
            expired=c.execute(select(s.agent_job).where(s.agent_job.c.state=='running',s.agent_job.c.lease_until<utcnow()).with_for_update(skip_locked=True)).mappings().all()
            for row in expired:
                report=dict(row['report_json']);report.update(state='failed',stop_reason='执行器中断；记录已保留，请手动重新开始，未自动重复模型请求。',updated_at=stamp(utcnow()))
                c.execute(update(s.agent_job).where(s.agent_job.c.job_id==row['job_id']).values(state='failed',report_json=report,lease_until=None,updated_at=utcnow()))
            row=c.execute(select(s.agent_job).where(s.agent_job.c.state=='queued').order_by(s.agent_job.c.created_at).limit(1).with_for_update(skip_locked=True)).mappings().first()
            if not row:return None
            report=dict(row['report_json']);report.update(state='running',started_at=stamp(utcnow()),updated_at=stamp(utcnow()))
            c.execute(update(s.agent_job).where(s.agent_job.c.job_id==row['job_id']).values(state='running',report_json=report,lease_until=utcnow()+timedelta(seconds=45),updated_at=utcnow()))
            return report
    def save(self,report):
        with self.repo.engine.begin() as c:
            # Publishing must be fenced in this transaction, not only in the last
            # preflight read. Keep the task -> job lock order used by mutate/cancel.
            if report.get("shopping") is not None:
                task = c.execute(select(s.task).where(
                    s.task.c.task_id == report["task_id"]).with_for_update()).mappings().one()
                if (task["revision"] != report["expected_revision"]
                        or task["active_run_id"] != report["expected_run_id"]
                        or task["latest_result_id"] != report["current_result_id"]):
                    report.update(state="superseded", shopping=None, continuation=None, requests=[],
                                  stop_reason="保存前分析已更新，请按新结果重新核查。")
                elif report["state"] not in {"completed","needs_input","budget_exhausted"}:
                    report.update(shopping=None,continuation=None,requests=[])
                else:
                    try:
                        current=c.execute(select(s.result.c.result_json).where(s.result.c.result_id==task["latest_result_id"])).scalar_one()
                        audit=c.execute(select(s.audit.c.report_json).where(s.audit.c.result_id==task["latest_result_id"])).scalar_one()
                        report["shopping"]=checked_shopping(report,current,audit)
                        report["continuation"]=turn_context(report)
                        # Intent from the parser is a committed state; its clarification list describes unresolved questions.
                        report["committed_intent"]=report["shopping"]["intent"]
                    except (ValueError,KeyError,TypeError,BackendError):
                        report.update(state="failed",shopping=None,continuation=None,requests=[],
                                      stop_reason="建议的资料版本或候选依据未通过发布核对；没有展示未经核验的建议。")
            row=c.execute(select(s.agent_job).where(s.agent_job.c.job_id==report["job_id"]).with_for_update()).mappings().first()
            if not row or row["task_id"]!=report["task_id"] or row["state"]!="running":return False
            if row["lease_until"] is None or row["lease_until"]<utcnow():
                original=dict(row["report_json"])
                original.update(state="failed",shopping=None,continuation=None,requests=[],updated_at=stamp(utcnow()),
                                stop_reason="执行器租约已过期；没有发布过期建议。")
                c.execute(update(s.agent_job).where(s.agent_job.c.job_id==report["job_id"]).values(
                    state="failed",report_json=original,lease_until=None,updated_at=utcnow()))
                return False
            report['updated_at']=stamp(utcnow())
            c.execute(update(s.agent_job).where(s.agent_job.c.job_id==report['job_id']).values(state=report['state'],report_json=report,lease_until=utcnow()+timedelta(seconds=45) if report['state']=='running' else None,updated_at=utcnow()))
            return True
    def heartbeat(self,jobid):
        with self.repo.engine.begin() as c:
            return c.execute(update(s.agent_job).where(s.agent_job.c.job_id==jobid,s.agent_job.c.state=='running',s.agent_job.c.lease_until>=utcnow()).values(lease_until=utcnow()+timedelta(seconds=45))).rowcount==1
