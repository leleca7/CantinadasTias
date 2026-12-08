"""Serve the actual application using an isolated SQLite test adapter.
No real database, credentials or payment. Only for local browser QA.
"""
import contextlib, importlib.util, os, sqlite3, sys, types
from pathlib import Path
from http.server import HTTPServer
ROOT=Path(__file__).resolve().parents[1]
os.environ['CANTINA_ADMIN_PASSWORD']=os.environ.get('QA_PASSWORD','')
if len(os.environ['CANTINA_ADMIN_PASSWORD'])<16: raise RuntimeError('Set a temporary QA_PASSWORD.')
sys.modules['psycopg']=types.ModuleType('psycopg')
spec=importlib.util.spec_from_file_location('cantina_api',ROOT/'api/index.py')
app=importlib.util.module_from_spec(spec); spec.loader.exec_module(app)
db=sqlite3.connect(':memory:',check_same_thread=False); db.row_factory=sqlite3.Row
def adapt(text):
 return '\n'.join(x.replace('cantina_app.','') for x in text.splitlines() if not x.startswith(('CREATE SCHEMA','REVOKE','SET LOCAL','BEGIN;','COMMIT;')) and not x.startswith('--'))
db.executescript(adapt((ROOT/'NEON_SETUP.sql').read_text()))
db.executescript(adapt((ROOT/'migrations/012_validation.sql').read_text()).replace('ADD COLUMN IF NOT EXISTS','ADD COLUMN').replace('char_length(','length('))
db.commit()
class Adapter:
 def execute(self,sql,args=()):
  if sql=='BEGIN IMMEDIATE': return db.execute('SELECT 1')
  if sql.startswith('INSERT OR REPLACE INTO promotions'): pass
  return db.execute(sql,args)
 def commit(self): db.commit()
@contextlib.contextmanager
def connect():
 try: yield Adapter()
 except: db.rollback(); raise
 else: db.commit()
app.db=connect
class Fixture(app.API):
 def do_GET(self):
  if self.path.split('?')[0]=='/avaliacao': self.path='/'
  elif self.path.startswith('/assets/uploads/'): self.path='/api/image?file='+self.path.rsplit('/',1)[-1]
  super().do_GET()
HTTPServer(('127.0.0.1',8765),Fixture).serve_forever()
