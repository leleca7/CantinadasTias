"""Servidor de demonstração da Cantina das Tias. Python 3.10+, biblioteca padrão."""
import os, json, secrets, hashlib, hmac, time, re, base64, mimetypes, datetime, threading, csv, io
import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from http.cookies import SimpleCookie
from urllib.request import Request, urlopen
from urllib.parse import urlsplit as parse_url
PH=PasswordHasher(time_cost=3,memory_cost=65536,parallelism=2)
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs, unquote
ROOT=Path(__file__).resolve().parent.parent; PUBLIC=ROOT/'public'; LOCK=threading.RLock()
DEMO=True
COOKIE='cantina_session'
SESSION_TTL=14400
STATUSES=['recebido','confirmado','preparacao','pronto','retirado']; CATS=['Salgados fritos','Salgados assados','Lanches','Bebidas']
SEEDS=[('Coxinha','Salgados fritos',500,'food-coxinha.png'),('Pastel','Salgados fritos',600,'food-pastel.png'),('Empada','Salgados assados',550,'food-empada.png'),('Torta salgada quadrada','Salgados assados',700,'food-torta.png'),('Quiche','Salgados assados',650,'food-quiche.png'),('Enroladinho de salsicha','Salgados assados',500,'food-enroladinho.png'),('Pizza brotinho','Salgados assados',800,'food-pizza.png'),('Cachorro-quente','Lanches',800,'food-cachorro-quente.png'),('Hambúrguer','Lanches',1000,'food-hamburguer.png'),('Sanduíche natural','Lanches',900,'food-sanduiche-natural.png'),('Refrigerantes','Bebidas',400,'food-refrigerante.png')]
DEFAULT={'accepting':True,'capacity':5,'slots':['10:00','10:30','11:00','11:30','12:00','14:00','14:30','15:00','15:30','16:00'],'payment':['Pix presencial','Dinheiro','Cartão presencial'],'whatsapp':'','pickup':'Apresente o número do pedido na cantina.','sound':False,'demo':True}
class Record(dict):
 def __getitem__(self,key):
  return list(self.values())[key] if isinstance(key,int) else super().__getitem__(key)
def record_factory(cursor):
 names=[col.name for col in cursor.description] if cursor.description else []
 return lambda values: Record(zip(names,values))
class Connection:
 def __enter__(self):
  self.c=psycopg.connect(os.environ['DATABASE_URL'],prepare_threshold=None,connect_timeout=8,row_factory=record_factory,sslmode='require')
  self.c.execute('SET LOCAL search_path TO cantina_app, pg_catalog')
  return self
 def __exit__(self,t,v,tb):
  try:
   if t:self.c.rollback()
   else:self.c.commit()
  finally:self.c.close()
 def execute(self,sql,args=()):
  if sql=='BEGIN IMMEDIATE':return self.c.execute('SELECT pg_advisory_xact_lock(9137062026)')
  if sql.startswith('INSERT OR REPLACE INTO promotions'):sql='INSERT INTO promotions VALUES(?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data'
  if sql.startswith('INSERT OR REPLACE INTO schedule'):sql='INSERT INTO schedule VALUES(?,?) ON CONFLICT(day) DO UPDATE SET data=excluded.data'
  return self.c.execute(sql.replace('?','%s'),args)
 def commit(self):
  self.c.commit(); self.c.execute('SET LOCAL search_path TO cantina_app, pg_catalog')
def db():return Connection()
def token_value(v):
 return v if isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9_-]{43}',v) else ''
def valid_order_key(v):
 return isinstance(v,str) and bool(re.fullmatch(r'(?:[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}|[0-9a-f]{48})',v))
def payment_allowed(order,status):
 return status not in ('preparacao','pronto','retirado') or bool(order['payment_confirmed'])
def digest(v): return hashlib.sha256(v.encode()).hexdigest()
def email_value(v):
 if not isinstance(v,str): raise ValueError('Informe um e-mail válido.')
 v=v.strip().lower()
 if len(v)>254 or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}",v): raise ValueError('Informe um e-mail válido.')
 return v
def password_value(v):
 if not isinstance(v,str) or not 12<=len(v)<=128 or len(v.encode())>512: raise ValueError('Use uma senha com 12 a 128 caracteres.')
 return v
def review_range(q):
 args=[]; clauses=[]
 for k,op in (('from','>='),('to','<=')):
  v=q.get(k,[''])[0]
  if v:
   if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',v):raise ValueError('Período inválido.')
   datetime.date.fromisoformat(v);clauses.append('substr(created,1,10)'+op+'?');args.append(v)
 if len(args)==2 and args[0]>args[1]:raise ValueError('Período inválido.')
 k=q.get('kind',['all'])[0]
 if k not in ('all','test','real'):raise ValueError('Filtro inválido.')
 if k!='all':clauses.append('is_test=?');args.append(k=='test')
 return (' WHERE '+' AND '.join(clauses) if clauses else ''),tuple(args)
def review_summary(c,where,args):
 fields='count(*) AS total, avg(rating) AS general, avg(quality) AS quality, avg(prices) AS prices, avg(speed) AS speed, avg(hygiene) AS hygiene, sum(CASE WHEN return_intent=\'sim\' THEN 1 ELSE 0 END) AS return_yes, count(return_intent) AS return_valid'
 # Convert database decimal aggregates into JSON-safe values.
 data=rows(c,'SELECT is_test,'+fields+' FROM reviews'+where+' GROUP BY is_test ORDER BY is_test',args)
 return [{k:float(v) if k in ('general','quality','prices','speed','hygiene') and v is not None else v for k,v in r.items()} for r in data]
def csv_cell(v):
 s='' if v is None else str(v)
 return "'"+s if re.match(r'^\s*[=+@-]|^[\t\r\n]',s) else s
def account_public(r): return {'id':r['id'],'name':r['name'],'role':r['role'],'can_manage_staff':bool(r['can_manage_staff'])}
def minute(v):
 if not isinstance(v,str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',v):raise ValueError('Informe um horário válido no formato HH:MM.')
 h,m=map(int,v.split(':'));return h*60+m
def time_label(m): return f'{m//60:02d}:{m%60:02d}'
def pickup_windows(cfg):
 starts=sorted(set(minute(x) for x in cfg['slots']));return [(time_label(n),time_label(min(n+29,1439,starts[i+1]-1 if i+1<len(starts) else 1439))) for i,n in enumerate(starts)]
def pickup_count(c,start,end,day):
 return c.execute("SELECT count(*) FROM orders WHERE slot>=? AND slot<=? AND substr(created,1,10)=? AND status != 'cancelado'",(start,end,day)).fetchone()[0]
def new_session(c,uid):
 t=secrets.token_urlsafe(32); ts=int(time.time()); c.execute('DELETE FROM account_sessions WHERE expires<=?',(ts,)); c.execute('INSERT INTO account_sessions(digest,account_id,expires) VALUES(?,?,?)',(digest(t),uid,ts+SESSION_TTL)); return t
def cookie_header(t='',expire=False):
 return COOKIE+'='+t+'; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age='+('0' if expire else str(SESSION_TTL))
def rate(c,scope,key,limit,window=900):
 ts=int(time.time()); secret=c.execute('SELECT secret FROM security_config WHERE id=1').fetchone()[0]; k=hmac.new(secret.encode(),key.encode(),hashlib.sha256).hexdigest()
 c.execute('DELETE FROM abuse_events WHERE attempted_at<?',(ts-86400,))
 n=c.execute('SELECT count(*) FROM abuse_events WHERE scope=? AND subject=? AND attempted_at>?',(scope,k,ts-window)).fetchone()[0]
 if n>=limit:return False
 c.execute('INSERT INTO abuse_events(id,scope,subject,attempted_at) VALUES(?,?,?,?)',(secrets.token_hex(16),scope,k,ts));return True
def recovery_ready():
 origin=os.environ.get('CANTINA_PUBLIC_ORIGIN',''); u=parse_url(origin)
 return bool(os.environ.get('RESEND_API_KEY') and os.environ.get('CANTINA_EMAIL_FROM') and u.scheme=='https' and u.netloc and not u.path.rstrip('/') and not u.query and not u.fragment)
def send_recovery(email,token):
 origin=os.environ['CANTINA_PUBLIC_ORIGIN'].rstrip('/')
 link=origin+'/#reset/'+token
 req=Request('https://api.resend.com/emails',data=json.dumps({'from':os.environ['CANTINA_EMAIL_FROM'],'to':[email],'subject':'Recuperação de acesso — Cantina das Tias','text':'Use este link em até 30 minutos. Se não solicitou, ignore esta mensagem. '+link}).encode(),headers={'Authorization':'Bearer '+os.environ['RESEND_API_KEY'],'Content-Type':'application/json','User-Agent':'Cantina/1.0'},method='POST')
 with urlopen(req,timeout=8) as response: response.read(4096)
def rows(c,sql,args=()): return [dict(x) for x in c.execute(sql,args)]
def settings(c): return json.loads(c.execute('SELECT data FROM config WHERE id=1').fetchone()[0])
def active_promos(c):
 today=local_day()
 return [dict(json.loads(r['data']),id=r['id']) for r in rows(c,'SELECT * FROM promotions') if (lambda p:p.get('active') and p.get('start','')<=today<=p.get('end',''))(json.loads(r['data']))]
def effective_price(p,promos):
 return min([p['price']]+[q['price'] for q in promos if q.get('product_id')==p['id']])
def order_dict(r,admin=False):
 d=dict(r); d['items']=json.loads(d['items']); d['history']=json.loads(d['history']); d.pop('idem',None); d.pop('token',None); d.pop('account_id',None); return d
def required(v,n,maxlen=120):
 if not isinstance(v,str) or not v.strip() or len(v)>maxlen: raise ValueError('Informe '+n+' corretamente.')
 return v.strip()
def bounded(v,lo,hi):
 if isinstance(v,bool) or not isinstance(v,int) or not lo<=v<=hi: raise ValueError('Valor numérico inválido.')
 return v
def clean_url(s):
 if not isinstance(s,str): raise ValueError('URL inválida.')
 if s and not s.startswith(('https://','/assets/')): raise ValueError('URL inválida.')
 return s[:300]
def local_day(): return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-3))).date().isoformat()
def now(): return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-3))).isoformat()
class API(BaseHTTPRequestHandler):
 def log_message(self,*a): pass
 def reply(self,data,status=200,headers=None):
  b=json.dumps(data,ensure_ascii=False).encode(); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Content-Length',str(len(b))); 
  for k,v in (headers or {}).items(): self.send_header(k,v)
  self.end_headers(); self.wfile.write(b)
 def session_token(self):
  try:
   cookies=SimpleCookie(); cookies.load(self.headers.get('Cookie','')); return token_value(cookies[COOKIE].value) if COOKIE in cookies else ''
  except Exception:return ''
 def account(self,c):
  t=self.session_token()
  if not t:return None
  return c.execute('SELECT a.id,a.name,a.role,a.can_manage_staff FROM accounts a JOIN account_sessions s ON s.account_id=a.id WHERE s.digest=? AND s.expires>? AND a.active=TRUE',(digest(t),int(time.time()))).fetchone()
 def auth(self):
  with db() as c:
   a=self.account(c);return bool(a and a['role']=='staff')
 def subject(self):
  return (self.headers.get('x-vercel-forwarded-for','').split(',')[0].strip() if os.environ.get('VERCEL') else '') or self.client_address[0]
 def same_origin(self):
  origin=self.headers.get('Origin')
  if not origin:return self.headers.get('Sec-Fetch-Site','') not in ('cross-site',)
  u=parse_url(origin); host=self.headers.get('Host','').lower()
  return u.scheme in ('http','https') and u.netloc.lower()==host and not u.path and not u.query and not u.fragment
 def read(self):
  n=int(self.headers.get('Content-Length',0));
  if n<0 or n>8_000_000: raise ValueError('Arquivo muito grande.')
  if self.headers.get('Content-Type','').split(';')[0].strip().lower()!='application/json': raise ValueError('Utilize JSON.')
  d=json.loads(self.rfile.read(n) or b'{}')
  if not isinstance(d,dict): raise ValueError('Dados inválidos.')
  return d
 def do_GET(self):
  u=urlsplit(self.path); path=u.path; q=parse_qs(u.query)
  if path=='/api/index':path='/api/'+q.get('route',[''])[0]
  if path.startswith('/assets/uploads/'):
   q['file']=[path.rsplit('/',1)[-1]]; path='/api/image'
  try:
   if path=='/api/image':
    file=q.get('file',[''])[0]; iid=file.split('.')[0]
    if not re.fullmatch(r'[0-9a-f]{32}',iid):return self.reply({'error':'Imagem não encontrada'},404)
    with db() as c:r=c.execute('SELECT mime,content FROM uploads WHERE id=?',(iid,)).fetchone()
    if not r:return self.reply({'error':'Imagem não encontrada'},404)
    b=bytes(r['content']); self.send_response(200); self.send_header('Cache-Control','public, max-age=86400, immutable'); self.send_header('Content-Type',r['mime']); self.send_header('Content-Length',str(len(b))); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(b); return
   if not path.startswith('/api/'):
    target=(PUBLIC/unquote('index.html' if path in ('/avaliacao','/equipe') else path.lstrip('/') or 'index.html')).resolve()
    if not target.is_relative_to(PUBLIC) or not target.is_file(): return self.reply({'error':'Não encontrado'},404)
    b=target.read_bytes(); self.send_response(200); self.send_header('Content-Type',mimetypes.guess_type(target)[0] or 'application/octet-stream'); self.send_header('Content-Length',str(len(b))); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(b); return
   with db() as c:
    if path=='/api/menu':
     cfg=settings(c); products=rows(c,'SELECT * FROM products WHERE archived=0 ORDER BY category,name'); promos=active_promos(c); today=local_day(); windows=[(a,b) for a,b in pickup_windows(cfg) if pickup_count(c,a,b,today)<cfg['capacity']]; cfg={k:cfg[k] for k in ('accepting','capacity','payment','whatsapp','pickup','demo') if k in cfg}; cfg['slots']=[a for a,b in windows]; cfg['pickup_windows']=[{'start':a,'end':b} for a,b in windows]; products=[dict(p,price=effective_price(p,promos)) for p in products]; return self.reply({'products':products,'settings':cfg,'promotions':promos,'demo':True})
    if path=='/api/me':
     a=self.account(c);return self.reply({'account':account_public(a) if a else None,'recovery_available':recovery_ready()})
    if path=='/api/my-orders':
     a=self.account(c)
     if not a or a['role']!='student':return self.reply({'error':'Entre na sua conta.'},401)
     return self.reply({'orders':[dict(order_dict(r),reviewed=bool(r['reviewed'])) for r in rows(c,'SELECT o.*, EXISTS(SELECT 1 FROM reviews r WHERE r.order_id=o.id) AS reviewed FROM orders o WHERE o.account_id=? ORDER BY o.number DESC LIMIT 100',(a['id'],))]})
    if path=='/api/order':
     return self.reply({'error':'Consulte o pedido pelo portal atualizado.'},405)
    if not self.auth(): return self.reply({'error':'Acesso administrativo necessário.'},401)
    if path=='/api/team-accounts':
     a=self.account(c)
     if not a or not a['can_manage_staff']:return self.reply({'error':'Somente a responsável pela gestão de acessos.'},403)
     return self.reply({'accounts':rows(c,"SELECT id,name,email,active,can_manage_staff,created FROM accounts WHERE role='staff' ORDER BY name,email")})
    if path in ('/api/reviews','/api/reviews-csv'):
     where,args=review_range(q); cols='id,source,rating,quality,prices,speed,hygiene,return_intent,comment,created,is_test'
     if path=='/api/reviews':
      stats=review_summary(c,where,args); trend=rows(c,'SELECT substr(created,1,10) AS day,is_test,count(*) AS total,avg(rating) AS general FROM reviews'+where+' GROUP BY substr(created,1,10),is_test ORDER BY day',args)
      for r in trend:r['general']=float(r['general'])
      return self.reply({'stats':stats,'trend':trend,'rows':rows(c,'SELECT '+cols+' FROM reviews'+where+' ORDER BY created DESC LIMIT 500',args)})
     count=c.execute('SELECT count(*) FROM reviews'+where,args).fetchone()[0]
     if count>10000:return self.reply({'error':'Escolha um período menor para exportar.'},400)
     f=io.StringIO();w=csv.writer(f,delimiter=';',quoting=csv.QUOTE_ALL);w.writerow(['data','origem','nota','qualidade','precos','atendimento','higiene','retorno','comentario','teste'])
     for r in rows(c,'SELECT '+cols+' FROM reviews'+where+' ORDER BY created DESC',args):w.writerow([csv_cell(r[k]) for k in ('created','source','rating','quality','prices','speed','hygiene','return_intent','comment')]+['sim' if r['is_test'] else 'nao'])
     b=('\ufeff'+f.getvalue()).encode('utf-8');self.send_response(200);self.send_header('Content-Type','text/csv; charset=utf-8');self.send_header('Content-Disposition','attachment; filename="avaliacoes-cantina.csv"');self.send_header('Cache-Control','no-store, private');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b);return
    if path=='/api/admin': return self.reply({'products':rows(c,'SELECT * FROM products ORDER BY category,name'),'orders':[order_dict(r,True) for r in rows(c,'SELECT * FROM orders ORDER BY number DESC')],'settings':settings(c),'images':rows(c,'SELECT * FROM images'),'promotions':[dict(json.loads(r['data']),id=r['id']) for r in rows(c,'SELECT * FROM promotions')],'arts':[dict(json.loads(r['data']),id=r['id']) for r in rows(c,'SELECT * FROM arts')],'schedule':{r['day']:json.loads(r['data']) for r in rows(c,'SELECT * FROM schedule')},'reviews':[]})
    return self.reply({'error':'Não encontrado'},404)
  except ValueError as e: return self.reply({'error':str(e) or 'Dados inválidos.'},400)
  except Exception as e: return self.reply({'error':'Falha ao consultar dados.'},500)
 def do_POST(self):
  u=urlsplit(self.path); path=u.path
  if path=='/api/index':path='/api/'+parse_qs(u.query).get('route',[''])[0]
  try:
   if not self.same_origin():return self.reply({'error':'Origem não autorizada.'},403)
   d=self.read()
   if path in ('/api/account-register','/api/account-login','/api/account-recover','/api/account-reset','/api/review','/api/order'):
    with db() as c:
     c.execute('BEGIN IMMEDIATE')
     limit,window=(30,600) if path=='/api/review' else (40,900)
     if not rate(c,path,self.subject(),limit,window) or not rate(c,path+'-global','all',400,window):return self.reply({'error':'Muitas tentativas. Tente mais tarde.'},429)
   if path in ('/api/login','/api/logout'):return self.reply({'error':'Utilize a nova página de acesso individual.'},410)
   if path=='/api/account-logout':
    t=self.session_token()
    with db() as c:
     if t:c.execute('DELETE FROM account_sessions WHERE digest=?',(digest(t),))
    return self.reply({'ok':True},headers={'Set-Cookie':cookie_header(expire=True)})
   if path in ('/api/account-register','/api/account-login','/api/account-recover','/api/account-reset'):
    with db() as c:
     c.execute('BEGIN IMMEDIATE')
     if path=='/api/account-reset':
      if not recovery_ready():return self.reply({'error':'Recuperação de acesso ainda não configurada.'},503)
      t=token_value(d.get('token')); new_password=password_value(d.get('password'))
      row=c.execute('SELECT account_id FROM account_resets WHERE digest=? AND expires>? AND used=FALSE',(digest(t),int(time.time()))).fetchone() if t else None
      if not row:return self.reply({'error':'Link inválido ou expirado.'},400)
      uid=row['account_id'];c.execute('UPDATE accounts SET password_hash=? WHERE id=? AND active=TRUE',(PH.hash(new_password),uid));c.execute('UPDATE account_resets SET used=TRUE WHERE account_id=?',(uid,));c.execute('DELETE FROM account_sessions WHERE account_id=?',(uid,));return self.reply({'ok':True},headers={'Set-Cookie':cookie_header(expire=True)})
     email=email_value(d.get('email'))
     if not rate(c,path+'-email',email,8,900):return self.reply({'error':'Muitas tentativas. Tente mais tarde.'},429)
     a=c.execute('SELECT * FROM accounts WHERE email=?',(email,)).fetchone()
     if path=='/api/account-register':
      name=required(d.get('name'),'seu nome',80);pw=password_value(d.get('password'))
      if a:return self.reply({'error':'Não foi possível criar a conta. Tente entrar ou recuperar o acesso.'},409)
      old=self.session_token()
      if old:c.execute('DELETE FROM account_sessions WHERE digest=?',(digest(old),))
      uid=secrets.token_hex(16);c.execute('INSERT INTO accounts(id,email,name,password_hash,role,active,created) VALUES(?,?,?,?,?,?,?)',(uid,email,name,PH.hash(pw),'student',True,now()));t=new_session(c,uid)
      return self.reply({'account':{'id':uid,'name':name,'role':'student','can_manage_staff':False}},201,{'Set-Cookie':cookie_header(t)})
     if path=='/api/account-login':
      pw=d.get('password','')
      if not isinstance(pw,str) or len(pw)>128:return self.reply({'error':'Credenciais inválidas.'},401)
      ok=False
      try:
       if a:ok=PH.verify(a['password_hash'],pw)
       else:PH.hash(pw)
      except (VerificationError,InvalidHashError):pass
      if not a or not a['active'] or not ok:return self.reply({'error':'Credenciais inválidas.'},401)
      expected='staff' if d.get('area')=='staff' else 'student'
      if a['role']!=expected:return self.reply({'error':'Credenciais inválidas para esta área.'},401)
      if PH.check_needs_rehash(a['password_hash']):c.execute('UPDATE accounts SET password_hash=? WHERE id=?',(PH.hash(pw),a['id']))
      old=self.session_token()
      if old:c.execute('DELETE FROM account_sessions WHERE digest=?',(digest(old),))
      t=new_session(c,a['id']);return self.reply({'account':account_public(a)},headers={'Set-Cookie':cookie_header(t)})
     if not recovery_ready():return self.reply({'error':'Recuperação de acesso ainda não configurada.'},503)
     if a and a['active']:
      t=secrets.token_urlsafe(32);c.execute('UPDATE account_resets SET used=TRUE WHERE account_id=?',(a['id'],));c.execute('INSERT INTO account_resets(digest,account_id,expires,used) VALUES(?,?,?,FALSE)',(digest(t),a['id'],int(time.time())+1800));c.commit()
      try:send_recovery(email,t)
      except Exception:print('Recovery delivery unavailable')
     return self.reply({'ok':True,'message':'Se o endereço estiver cadastrado, você receberá as instruções.'})
   if path not in ('/api/order','/api/track','/api/review') and not self.auth(): return self.reply({'error':'Acesso administrativo necessário.'},401)
   with LOCK,db() as c:
    c.execute('BEGIN IMMEDIATE')
    if path in ('/api/team-create','/api/team-update'):
     a=self.account(c)
     if not a or a['role']!='staff' or not a['can_manage_staff']:return self.reply({'error':'Somente a responsável pela gestão de acessos.'},403)
     if path=='/api/team-create':
      email=email_value(d.get('email'));name=required(d.get('name'),'nome',80);pw=password_value(d.get('password'))
      if c.execute('SELECT 1 FROM accounts WHERE email=?',(email,)).fetchone():return self.reply({'error':'Este e-mail já está cadastrado. Use outro endereço.'},409)
      uid=secrets.token_hex(16);c.execute('INSERT INTO accounts(id,email,name,password_hash,role,active,created,can_manage_staff) VALUES(?,?,?,?,?,?,?,?)',(uid,email,name,PH.hash(pw),'staff',True,now(),False));return self.reply({'ok':True},201)
     target=c.execute("SELECT id,can_manage_staff FROM accounts WHERE id=? AND role='staff'",(d.get('id'),)).fetchone()
     if not target or target['can_manage_staff']:return self.reply({'error':'Não é possível alterar uma conta gestora por aqui.'},403)
     action=d.get('action')
     if action=='reset':c.execute('UPDATE accounts SET password_hash=? WHERE id=?',(PH.hash(password_value(d.get('password'))),target['id']))
     elif action in ('disable','enable'):c.execute('UPDATE accounts SET active=? WHERE id=?',(action=='enable',target['id']))
     else:raise ValueError('Ação inválida.')
     c.execute('DELETE FROM account_sessions WHERE account_id=?',(target['id'],));c.execute('UPDATE account_resets SET used=TRUE WHERE account_id=?',(target['id'],));return self.reply({'ok':True})
    if path=='/api/track':
     a=self.account(c)
     if not a or a['role']!='student':return self.reply({'error':'Entre na sua conta.'},401)
     r=c.execute('SELECT * FROM orders WHERE id=? AND account_id=?',(d.get('id'),a['id'])).fetchone()
     return self.reply(order_dict(r) if r else {'error':'Pedido não encontrado'},200 if r else 404)
    if path=='/api/review':
     rating=bounded(d.get('rating'),1,5); comment=d.get('comment','')
     scores=[]
     for key in ('quality','prices','speed','hygiene'):
      if key not in d: raise ValueError('Responda todas as perguntas obrigatórias.')
      v=d[key]; scores.append(None if v is None else bounded(v,1,5))
     intent=d.get('return_intent')
     if intent not in ('sim','talvez','nao'): raise ValueError('Informe se voltaria a comprar.')
     if not isinstance(comment,str) or len(comment)>500: raise ValueError('Comentário inválido.')
     oid=None; source='espontanea'
     if d.get('order_id'):
      a=self.account(c)
      if not a or a['role']!='student':return self.reply({'error':'Entre na sua conta.'},401)
      r=c.execute("SELECT id FROM orders WHERE id=? AND account_id=? AND status='retirado'",(d['order_id'],a['id'])).fetchone()
      if not r: return self.reply({'error':'Avaliação disponível após a retirada.'},400)
      oid=r['id']; source='pos-pedido'
      if c.execute('SELECT 1 FROM reviews WHERE order_id=?',(oid,)).fetchone(): return self.reply({'error':'Pedido já avaliado.'},409)
     c.execute('INSERT INTO reviews(id,order_id,source,rating,quality,prices,speed,hygiene,return_intent,comment,created,is_test) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(secrets.token_hex(16),oid,source,rating,*scores,intent,comment.strip(),now(),True)); c.commit(); return self.reply({'ok':True},201)
    if path=='/api/payment-confirm':
     r=c.execute('SELECT * FROM orders WHERE id=?',(d.get('id'),)).fetchone()
     if not r or r['status'] in ('cancelado','retirado'): raise ValueError('Pedido encerrado ou inexistente.')
     if r['payment_confirmed']: return self.reply({'ok':True})
     hist=json.loads(r['history']); hist.append({'event':'pagamento_confirmado_manualmente','at':now(),'test':True}); c.execute('UPDATE orders SET payment_confirmed=TRUE,history=? WHERE id=?',(json.dumps(hist),r['id'])); c.commit(); return self.reply({'ok':True})
    if path=='/api/order':
     a=self.account(c)
     if not a or a['role']!='student':return self.reply({'error':'Entre na sua conta para pedir.'},401)
     if not rate(c,'order',a['id'],30,600):return self.reply({'error':'Muitos pedidos. Tente mais tarde.'},429)
     idem=required(d.get('idem'),'identificador',100);
     if not valid_order_key(idem): raise ValueError('Identificador inválido.')
     previous=c.execute('SELECT * FROM orders WHERE idem=?',(idem,)).fetchone()
     if previous:
      if previous['account_id']!=a['id']:return self.reply({'error':'Identificador de envio indisponível.'},409)
      return self.reply({'order':order_dict(previous)})
     cfg=settings(c)
     if not cfg['accepting']: raise ValueError('Pedidos temporariamente suspensos.')
     client=a['name']; slot=d.get('slot'); payment=d.get('payment')
     minute(slot); window=next(((a,b) for a,b in pickup_windows(cfg) if a<=slot<=b),None)
     if not window or payment not in cfg['payment']: raise ValueError('Escolha um horário dentro do atendimento e uma forma de pagamento disponível.')
     today=local_day(); count=pickup_count(c,*window,today)
     if count>=cfg['capacity']: raise ValueError('Horário lotado. Escolha outro.')
     lines=d.get('items');
     if not isinstance(lines,list) or not lines or len(lines)>50: raise ValueError('Carrinho vazio ou inválido.')
     quantities={}
     for item in lines:
      pid=required(item.get('id'),'produto',60); quantities[pid]=quantities.get(pid,0)+bounded(item.get('qty'),1,99)
     items=[]; total=0; promos=active_promos(c)
     for pid,qty in quantities.items():
      if qty>99: raise ValueError('Quantidade excessiva.')
      p=c.execute('SELECT * FROM products WHERE id=? AND archived=0',(pid,)).fetchone()
      if not p or not p['available'] or p['stock'] is not None and p['stock']<qty: raise ValueError('Um produto não está disponível na quantidade escolhida.')
      price=effective_price(p,promos); items.append({'id':pid,'name':p['name'],'qty':qty,'price':price}); total+=qty*price
      if p['stock'] is not None: c.execute('UPDATE products SET stock=stock-? WHERE id=?',(qty,pid))
     token=secrets.token_urlsafe(32); oid=secrets.token_hex(16); number=c.execute('SELECT COALESCE(max(number),100)+1 FROM orders').fetchone()[0]; created=now(); hist=json.dumps([{'status':'recebido','at':created}]); c.execute('INSERT INTO orders(id,number,token,client,items,total,slot,payment,note,status,created,history,reason,idem,account_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(oid,number,token,client,json.dumps(items),total,slot,payment,str(d.get('note',''))[:250],'recebido',created,hist,'',idem,a['id'])); c.commit(); r=c.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone(); return self.reply({'order':order_dict(r)},201)
    if path=='/api/product':
     pid=d.get('id') or secrets.token_hex(8);
     if not isinstance(pid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,60}',pid): raise ValueError('Identificador de produto inválido.')
     name=required(d.get('name'),'nome',90); cat=d.get('category'); price=bounded(d.get('price'),1,1000000)
     if cat not in CATS: raise ValueError('Categoria inválida.')
     stock=d.get('stock'); stock=None if stock is None else bounded(stock,0,100000)
     image=clean_url(d.get('image','')); 
     if image and not image.startswith('/assets/'): raise ValueError('Selecione uma imagem do banco.')
     c.execute('INSERT INTO products(id,name,category,price,description,image,available,stock,archived,allergens,photo_type) VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,category=excluded.category,price=excluded.price,description=excluded.description,image=excluded.image,available=excluded.available,stock=excluded.stock,archived=excluded.archived,allergens=excluded.allergens,photo_type=excluded.photo_type',(pid,name,cat,price,str(d.get('description',''))[:280],image,int(bool(d.get('available'))),stock,int(bool(d.get('archived'))),str(d.get('allergens',''))[:250],str(d.get('photo_type','ilustrativa'))[:30])); c.commit(); return self.reply({'ok':True,'id':pid})
    if path=='/api/status':
     r=c.execute('SELECT * FROM orders WHERE id=?',(d.get('id'),)).fetchone(); status=d.get('status');
     if not r: raise ValueError('Pedido não encontrado.')
     old=r['status']; reason=''
     if status==old: return self.reply({'ok':True})
     if old in ('retirado','cancelado'): raise ValueError('Pedido encerrado.')
     if status=='cancelado':
      reason=required(d.get('reason'),'motivo',200)
      for item in json.loads(r['items']): c.execute('UPDATE products SET stock=stock+? WHERE id=? AND stock IS NOT NULL',(item['qty'],item['id']))
     elif status!=STATUSES[STATUSES.index(old)+1]: raise ValueError('Transição inválida.')
     elif not payment_allowed(r,status): raise ValueError('Confirme o pagamento antes da preparação.')
     hist=json.loads(r['history']); hist.append({'status':status,'at':now(),'reason':reason}); c.execute('UPDATE orders SET status=?,history=?,reason=? WHERE id=?',(status,json.dumps(hist),reason,r['id'])); c.commit(); return self.reply({'ok':True})
    if path=='/api/settings':
     cfg=settings(c); cfg['accepting']=bool(d.get('accepting')); cfg['capacity']=bounded(d.get('capacity'),1,100); slots=d.get('slots',[]); payment=d.get('payment',[])
     if not slots or len(slots)>100 or any(not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',str(s)) for s in slots): raise ValueError('Horários inválidos.')
     if not payment or len(payment)>8: raise ValueError('Informe formas de pagamento.')
     cfg['slots']=sorted(set(slots)); cfg['payment']=[required(x,'pagamento',40) for x in payment]; cfg['whatsapp']=clean_url(d.get('whatsapp','')); cfg['pickup']=required(d.get('pickup'),'orientação',200); cfg['sound']=bool(d.get('sound')); c.execute('UPDATE config SET data=? WHERE id=1',(json.dumps(cfg),)); c.commit(); return self.reply({'ok':True})
    if path=='/api/upload':
     name=required(d.get('name'),'nome',100); mime=d.get('mime'); ext={'image/png':'png','image/jpeg':'jpg','image/webp':'webp'}.get(mime)
     if not ext: raise ValueError('Utilize PNG, JPEG ou WEBP.')
     raw=base64.b64decode(d.get('data',''),validate=True)
     if not 16<len(raw)<=2_500_000: raise ValueError('Imagem inválida ou acima de 2,5 MB.')
     valid=(ext=='png' and raw.startswith(b'\x89PNG\r\n\x1a\n') or ext=='jpg' and raw.startswith(b'\xff\xd8\xff') or ext=='webp' and raw[:4]==b'RIFF' and raw[8:12]==b'WEBP')
     if not valid: raise ValueError('Formato de imagem inválido.')
     from PIL import Image, UnidentifiedImageError
     import io
     try:
      with Image.open(io.BytesIO(raw)) as im:
       if im.width*im.height>20_000_000 or im.format!={'png':'PNG','jpg':'JPEG','webp':'WEBP'}[ext]:raise ValueError('Dimensões ou formato inválidos.')
       im.verify()
     except (UnidentifiedImageError,OSError,Image.DecompressionBombError):raise ValueError('Imagem inválida.')
     iid=secrets.token_hex(16); url='/assets/uploads/'+iid+'.'+ext; c.execute('INSERT INTO uploads VALUES(?,?,?)',(iid,mime,raw)); c.execute('INSERT INTO images VALUES(?,?,?,?,?)',(iid,name,str(d.get('category','Produto'))[:60],url,'real' if d.get('kind')=='real' else 'conceitual')); c.commit(); return self.reply({'ok':True,'url':url,'id':iid})
    if path=='/api/promotion':
     pid=d.get('id') or secrets.token_hex(8); promo={'product_id':str(d.get('product_id','')),'name':required(d.get('name'),'nome',90),'product':required(d.get('product'),'produto',90),'price':bounded(d.get('price'),1,1000000),'start':str(d.get('start','')),'end':str(d.get('end','')),'conditions':str(d.get('conditions',''))[:180],'image':clean_url(d.get('image','')),'active':bool(d.get('active'))}
     if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',promo['start']) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',promo['end']) or promo['end']<promo['start']: raise ValueError('Período inválido.')
     product=c.execute('SELECT * FROM products WHERE id=? AND archived=0',(promo['product_id'],)).fetchone()
     if not product: raise ValueError('Selecione um produto cadastrado.')
     if promo['price']>product['price']: raise ValueError('Preço promocional não pode superar o preço cadastrado.')
     promo['product']=product['name']
     c.execute('INSERT OR REPLACE INTO promotions VALUES(?,?)',(pid,json.dumps(promo))); c.commit(); return self.reply({'ok':True,'id':pid})
    if path=='/api/schedule':
     day=required(d.get('day'),'data',10); datetime.date.fromisoformat(day); ids=d.get('ids',[])
     if not isinstance(ids,list) or len(ids)>200: raise ValueError('Seleção inválida.')
     c.execute('INSERT OR REPLACE INTO schedule VALUES(?,?)',(day,json.dumps(ids)))
     if day==local_day():
      c.execute('UPDATE products SET available=0 WHERE archived=0')
      for pid in ids: c.execute('UPDATE products SET available=1 WHERE id=? AND archived=0',(pid,))
     c.commit(); return self.reply({'ok':True})
    if path=='/api/art':
     aid=secrets.token_hex(8); d['created']=now(); c.execute('INSERT INTO arts VALUES(?,?)',(aid,json.dumps(d))); c.commit(); return self.reply({'ok':True,'id':aid})
    return self.reply({'error':'Não encontrado'},404)
  except ValueError as e: return self.reply({'error':str(e) or 'Dados inválidos.'},400)
  except (KeyError,TypeError,AttributeError,IndexError): return self.reply({'error':'Dados inválidos.'},400)
  except Exception as e: print(type(e).__name__); return self.reply({'error':'Erro interno. Verifique o servidor.'},500)

class handler(API):
 pass
