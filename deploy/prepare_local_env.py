"""Create fresh local-only service credentials without printing them. Never overwrite."""
from pathlib import Path
import secrets

root = Path(__file__).resolve().parent
target = root/'.env'
if target.exists():
    print('Existing local credentials preserved.')
else:
    db = secrets.token_urlsafe(24)
    admin = secrets.token_urlsafe(24)
    redis = secrets.token_urlsafe(24)
    with target.open('x', encoding='utf-8', newline='\n') as output:
        output.write(f'MYSQL_PASSWORD={db}\nMYSQL_ROOT_PASSWORD={admin}\nREDIS_PASSWORD={redis}\n')
        output.write(f'DATABASE_URL=mysql+pymysql://digital_selection:{db}@127.0.0.1:3307/digital_selection?charset=utf8mb4\n')
        output.write('REDIS_HOST_PORT=16380\n')
        output.write(f'REDIS_URL=redis://:{redis}@127.0.0.1:16380/0\n')
    print('Created deploy/.env; credentials were not printed. Do not commit this file.')
