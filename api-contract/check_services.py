"""Read-only MySQL/Redis readiness check. This is not a runtime migration."""
from pathlib import Path
import os


def main():
    path = Path(__file__).resolve().parents[1]/'deploy/.env'
    values = {}
    if path.exists():
        values = dict(line.split('=',1) for line in path.read_text(encoding='utf-8').splitlines() if line and not line.startswith('#'))
    values.update({key:os.environ[key] for key in ('DATABASE_URL','REDIS_URL') if key in os.environ})
    if not all(values.get(key) for key in ('DATABASE_URL','REDIS_URL')):
        print('NOT READY: configure DATABASE_URL and REDIS_URL first'); return 1
    try:
        from sqlalchemy import create_engine, text
        import redis
    except ImportError:
        print('NOT READY: install requirements-services.txt first'); return 1
    passed = True
    try:
        engine=create_engine(values['DATABASE_URL'],pool_pre_ping=True,connect_args={'connect_timeout':3})
        try:
            with engine.connect() as connection:
                assert connection.execute(text('SELECT 1')).scalar()==1
                assert connection.execute(text("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='analysis_task'")).scalar()==1
        finally: engine.dispose()
        print('MySQL: PASS (connection and initial task table)')
    except Exception as exc:
        passed=False; print('MySQL: NOT READY ('+type(exc).__name__+')')
    try:
        client=redis.Redis.from_url(values['REDIS_URL'],socket_connect_timeout=3,socket_timeout=3)
        try: assert client.ping()
        finally: client.close()
        print('Redis: PASS')
    except Exception as exc:
        passed=False; print('Redis: NOT READY ('+type(exc).__name__+')')
    return 0 if passed else 1


if __name__=='__main__':
    raise SystemExit(main())
