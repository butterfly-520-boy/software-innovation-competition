"""Non-destructive v2 precision widening for databases initialized during development."""
import argparse
from dataclasses import replace
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from dynamic_backend.config import Settings
from dynamic_backend.repository import Repository
from dynamic_backend import schema

if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--test',action='store_true'); args=parser.parse_args()
    settings=Settings.load()
    if args.test:
        settings=replace(settings,database_url=make_url(settings.database_url).set(database='digital_selection_test').render_as_string(hide_password=False))
    repo=Repository(settings)
    if repo.engine.url.database not in ('digital_selection','digital_selection_test'): raise RuntimeError('Unexpected database')
    inspector=inspect(repo.engine); changed=0
    for name in schema.metadata.tables:
        for column in inspector.get_columns(name):
            if hasattr(column['type'],'fsp') and (column['type'].fsp or 0)<6:
                nullable='NULL' if column['nullable'] else 'NOT NULL'
                with repo.engine.begin() as c:
                    c.execute(text(f"ALTER TABLE `{name}` MODIFY `{column['name']}` DATETIME(6) {nullable}"))
                changed+=1
    repo.engine.dispose()
    print('PASS:',changed,'timestamp columns widened to microseconds; no rows deleted')
