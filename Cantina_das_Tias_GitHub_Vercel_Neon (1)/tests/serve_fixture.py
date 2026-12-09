"""Servidor de homologação visual com banco temporário e contas fictícias."""
import contextlib, importlib.util, os, sqlite3, sys, types
from pathlib import Path
from http.server import HTTPServer
ROOT=Path(__file__).resolve().parents[1]
sys.modules['psycopg']=types.ModuleType('psycopg')
spec=importlib.util.spec_from_file_location('cantina_api',ROOT/'api/index.py')
app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)
db=sqlite3.connect(':memory:',check_same_thread=False);db.row_factory=sqlite3.Row
def adapt(text):
 return '\n'.join(x.replace('cantina_app.','') for x in text.splitlines() if not x.startswith(('CREATE SCHEMA','REVOKE','SET LOCAL','BEGIN;','COMMIT;')) and not x.startswith('--')).replace('ADD COLUMN IF NOT EXISTS','ADD COLUMN').replace('char_length(','length(').replace('gen_random_uuid()::text||gen_random_uuid()::text',"'fixture-only-secret'")
db.executescript(adapt((ROOT/'NEON_SETUP.sql').read_text()))
for p in sorted((ROOT/'migrations').glob('*.sql')):db.executescript(adapt(p.read_text()))
pw=os.environ['QA_PASSWORD']
if len(pw)<16:raise RuntimeError('Use senha aleatória de teste.')
db.execute('INSERT INTO accounts(id,email,name,password_hash,role,active,created,can_manage_staff) VALUES(?,?,?,?,?,?,?,?)',('staff-qa','staff@example.invalid','Equipe QA',app.PH.hash(pw),'staff',True,app.now(),True));db.commit()
class Adapter:
 def execute(self,sql,args=()):
  if sql=='BEGIN IMMEDIATE':return db.execute('SELECT 1')
  return db.execute(sql,args)
 def commit(self):db.commit()
@contextlib.contextmanager
def connect():
 try:yield Adapter()
 except:db.rollback();raise
 else:db.commit()
app.db=connect
HTTPServer(('127.0.0.1',8765),app.API).serve_forever()
