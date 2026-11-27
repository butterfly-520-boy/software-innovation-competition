"""Create isolated test schema in THIS project's MySQL container; no data removal."""
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]
if __name__=='__main__':
    command='MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql --user=root --batch --execute="CREATE DATABASE IF NOT EXISTS digital_selection_test CHARACTER SET utf8mb4; GRANT ALL PRIVILEGES ON digital_selection_test.* TO \'digital_selection\'@\'%\';"'
    subprocess.run(['docker','compose','--env-file',str(ROOT/'deploy/.env'),'-f',str(ROOT/'deploy/compose.yaml'),'exec','-T','mysql','sh','-c',command],check=True)
    print('Isolated digital_selection_test schema ready; production rows were not touched')
