"""Integration of actual API handlers against an isolated SQLite test adapter.
This is NOT a PostgreSQL or production E2E test. No external network or real payments.
Run: python3 tests/test_api_isolated.py
"""
import base64, contextlib, hashlib, http.client, importlib.util, json, os, secrets, sqlite3, sys, threading, types
from pathlib import Path
from http.server import HTTPServer
ROOT=Path(__file__).resolve().parents[1]
password=secrets.token_urlsafe(32)
os.environ['CANTINA_ADMIN_PASSWORD']=password
sys.modules['psycopg']=types.ModuleType('psycopg')
spec=importlib.util.spec_from_file_location('cantina_api',ROOT/'api/index.py')
app=importlib.util.module_from_spec(spec); spec.loader.exec_module(app)
db=sqlite3.connect(':memory:',check_same_thread=False); db.row_factory=sqlite3.Row
schema=(ROOT/'NEON_SETUP.sql').read_text()
def adapt(text):
 return '\n'.join(x.replace('cantina_app.','') for x in text.splitlines() if not x.startswith(('CREATE SCHEMA','REVOKE','SET LOCAL','BEGIN;','COMMIT;')) and not x.startswith('--'))
db.executescript(adapt(schema))
db.executescript(adapt((ROOT/'migrations/012_validation.sql').read_text()).replace('ADD COLUMN IF NOT EXISTS','ADD COLUMN').replace('char_length(','length('))
db.executescript(adapt((ROOT/'migrations/013_review_fields.sql').read_text()).replace('ADD COLUMN IF NOT EXISTS','ADD COLUMN'))
db.commit()
class Adapter:
 def execute(self,sql,args=()):
  if sql=='BEGIN IMMEDIATE': return db.execute('SELECT 1')
  return db.execute(sql,args)
 def commit(self): db.commit()
@contextlib.contextmanager
def connect():
 try: yield Adapter()
 except: db.rollback(); raise
 else: db.commit()
app.db=connect
server=HTTPServer(('127.0.0.1',0),app.API);threading.Thread(target=server.serve_forever,daemon=True).start()
def request(path,data=None,token=None):
 c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
 h={'Content-Type':'application/json'}
 if token:h['Authorization']='Bearer '+token
 c.request('GET' if data is None else 'POST','/api/'+path,None if data is None else json.dumps(data),h)
 r=c.getresponse(); b=r.read(); status=r.status;headers=dict(r.getheaders());c.close()
 return status,json.loads(b),headers
def review(rating=5,**extra): return dict(quality=5,prices=4,speed=3,hygiene=None,return_intent='sim',rating=rating,**extra)
def ck(name,cond):
 assert cond,name
 print('PASS',name)
try:
 code,menu,h=request('menu');ck('menu e 11 produtos',code==200 and len(menu['products'])==11 and h['Cache-Control']=='no-store')
 ck('admin sem sessão',request('admin')[0]==401)
 ck('alteração sem sessão',request('product',{'id':'demo-1'})[0]==401)
 ck('login incorreto',request('login',{'password':'invalida'})[0]==401)
 token=request('login',{'password':password})[1]['token']
 ck('login e painel',request('admin',token=token)[0]==200)
 item=next(p for p in menu['products'] if p['id']=='demo-1')
 payload={'client':'Cliente QA fictício','slot':menu['settings']['slots'][0],'payment':menu['settings']['payment'][0],'items':[{'id':item['id'],'qty':2,'price':1}],'total':1,'idem':secrets.token_hex(24)}
 status,v,_=request('order',payload);ck('pedido, total servidor',status==201 and v['order']['total']==2*item['price']); oid=v['order']['id']; track=v['token']
 ck('idempotência',request('order',payload)[1]['order']['id']==oid and db.execute('SELECT count(*) FROM orders').fetchone()[0]==1)
 ck('estoque reservado',db.execute('SELECT stock FROM products WHERE id=?',(item['id'],)).fetchone()[0]==item['stock']-2)
 ck('token de consulta inválido',request('track',{'token':'x'*43})[0]==404)
 ck('consulta por POST e sem cache',request('track',{'token':track})[1]['id']==oid and request('track',{'token':track})[2]['Cache-Control']=='no-store')
 ck('consulta por GET desativada',request('order')[0]==405)
 ck('avaliação pré-retirada impedida',request('review',review(token=track))[0]==400)
 ck('confirmação de pedido',request('status',{'id':oid,'status':'confirmado'},token)[0]==200)
 ck('preparação sem pagamento bloqueada',request('status',{'id':oid,'status':'preparacao'},token)[0]==400)
 ck('pagamento simulado',request('payment-confirm',{'id':oid},token)[0]==200 and request('track',{'token':track})[1]['payment_confirmed'])
 for status in ('preparacao','pronto','retirado'):
  ck('transição '+status,request('status',{'id':oid,'status':status},token)[0]==200 and request('track',{'token':track})[1]['status']==status)
 ck('avaliação espontânea',request('review',review(4,comment='Teste QA'))[0]==201)
 ck('avaliação pós-pedido',request('review',review(token=track))[0]==201)
 ck('avaliação duplicada',request('review',review(token=track))[0]==409)
 ck('nota inválida',request('review',review(6))[0]==400)
 ck('campos obrigatórios',request('review',{'rating':5})[0]==400)
 ck('resposta inválida',request('review',dict(review(),quality=6))[0]==400)
 ck('respostas detalhadas',all(r['quality']==5 and r['prices']==4 and r['hygiene'] is None and r['return_intent']=='sim' for r in request('admin',token=token)[1]['reviews']))
 ck('privacidade avaliações',request('admin')[0]==401 and len(request('admin',token=token)[1]['reviews'])==2 and all(r['is_test'] for r in request('admin',token=token)[1]['reviews']))
 p=dict(item,available=False)
 ck('desativação administrativa',request('product',p,token)[0]==200)
 ck('compra indisponível',request('order',dict(payload,idem=secrets.token_hex(24)))[0]==400)
 ck('upload inválido',request('upload',{'name':'QA','mime':'image/png','data':base64.b64encode(b'invalid'*10).decode()},token)[0]==400)
 ck('logout e invalidação',request('logout',{},token)[0]==200 and request('admin',token=token)[0]==401)
finally: server.shutdown(); server.server_close(); db.close()
