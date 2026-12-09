"""Testes HTTP dos handlers reais em banco SQLite temporário.
Não toca em produção. Recuperação de senha utiliza transporte simulado.
A migração PostgreSQL é homologada separadamente no Neon.
"""
import base64, contextlib, http.client, importlib.util, json, os, secrets, sqlite3, sys, threading, types, time, csv, io
from pathlib import Path
from http.server import HTTPServer
from http.cookies import SimpleCookie
ROOT=Path(__file__).resolve().parents[1]
sys.modules['psycopg']=types.ModuleType('psycopg')
spec=importlib.util.spec_from_file_location('cantina_api',ROOT/'api/index.py')
app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)
db=sqlite3.connect(':memory:',check_same_thread=False);db.row_factory=sqlite3.Row
def adapt(text):
 return '\n'.join(x.replace('cantina_app.','') for x in text.splitlines() if not x.startswith(('CREATE SCHEMA','REVOKE','SET LOCAL','BEGIN;','COMMIT;')) and not x.startswith('--')).replace('ADD COLUMN IF NOT EXISTS','ADD COLUMN').replace('char_length(','length(').replace('gen_random_uuid()::text||gen_random_uuid()::text',"'fixture-only-secret'")
db.executescript(adapt((ROOT/'NEON_SETUP.sql').read_text()))
for p in sorted((ROOT/'migrations').glob('*.sql')):db.executescript(adapt(p.read_text()))
staff_pw=secrets.token_urlsafe(24); student_pw=secrets.token_urlsafe(24)
db.execute('INSERT INTO accounts(id,email,name,password_hash,role,active,created,can_manage_staff) VALUES(?,?,?,?,?,?,?,?)',('staff-qa','staff@example.invalid','Equipe QA',app.PH.hash(staff_pw),'staff',True,app.now(),True));db.commit()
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
server=HTTPServer(('127.0.0.1',0),app.API);threading.Thread(target=server.serve_forever,daemon=True).start()
def request(path,data=None,cookie=None,headers=None):
 c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
 h={'Content-Type':'application/json'}
 if cookie:h['Cookie']=cookie
 h.update(headers or {})
 c.request('GET' if data is None else 'POST','/api/'+path,None if data is None else json.dumps(data),h)
 r=c.getresponse();b=r.read();status=r.status;headers=dict(r.getheaders());c.close()
 return status,json.loads(b) if 'application/json' in headers.get('Content-Type','') else b.decode('utf-8-sig'),headers
def session(r):
 cookie=SimpleCookie();cookie.load(r[2]['Set-Cookie']);return app.COOKIE+'='+cookie[app.COOKIE].value
def review(rating=5,**extra):return dict(quality=5,prices=4,speed=3,hygiene=None,return_intent='sim',rating=rating,**extra)
passed=0
def ck(name,cond):
 global passed
 assert cond,name
 passed+=1;print('PASS',name,flush=True)
try:
 code,menu,h=request('menu');ck('menu 11 produtos',code==200 and len(menu['products'])==11)
 ck('admin sem sessão',request('admin')[0]==401)
 ck('avaliações sem sessão',request('reviews')[0]==401)
 ck('CSV privado',request('reviews-csv')[0]==401)
 ck('pedidos sem sessão',request('my-orders')[0]==401)
 ck('alteração sem sessão',request('product',{'id':'demo-1'})[0]==401)
 ck('senha compartilhada revogada no código',request('login',{'password':'fake'})[0]==410)
 ck('origem cruzada bloqueada',request('review',review(),headers={'Origin':'https://example.invalid'})[0]==403)
 ck('cadastro inválido',request('account-register',{'email':'bad','name':'QA','password':student_pw})[0]==400)
 reg=request('account-register',{'email':'student@example.invalid','name':'Estudante QA','password':student_pw,'role':'staff'})
 ck('cadastro e role não manipulável',reg[0]==201 and reg[1]['account']['role']=='student')
 ck('cookie seguro',all(x in reg[2]['Set-Cookie'] for x in ('HttpOnly','Secure','SameSite=Strict')))
 student=session(reg)
 ck('estudante não acessa painel',request('admin',cookie=student)[0]==401)
 ck('estudante não altera produto',request('product',{'id':'demo-1'},student)[0]==401)
 ck('login incorreto',request('account-login',{'email':'student@example.invalid','password':'wrong','area':'student'})[0]==401)
 ck('estudante não entra como equipe',request('account-login',{'email':'student@example.invalid','password':student_pw,'area':'staff'})[0]==401)
 login=request('account-login',{'email':'student@example.invalid','password':student_pw,'area':'student'},student)
 ck('login individual',login[0]==200);old=student;student=session(login)
 ck('sessão antiga invalidada',request('my-orders',cookie=old)[0]==401)
 staff_login=request('account-login',{'email':'staff@example.invalid','password':staff_pw,'area':'staff'});staff=session(staff_login)
 ck('conta individual de equipe',staff_login[0]==200 and request('admin',cookie=staff)[0]==200)
 ck('equipe não finaliza pedido como estudante',request('order',{},staff)[0]==401)
 item=next(p for p in menu['products'] if p['id']=='demo-1')
 payload={'client':'Nome manipulado','slot':menu['settings']['slots'][0],'payment':menu['settings']['payment'][0],'items':[{'id':item['id'],'qty':2,'price':1}],'total':1,'idem':secrets.token_hex(24)}
 ck('gestão de acessos restrita ao estudante',request('team-accounts',cookie=student)[0]==401)
 ck('gestora lista contas sem hashes',request('team-accounts',cookie=staff)[0]==200 and 'password_hash' not in request('team-accounts',cookie=staff)[1]['accounts'][0])
 newstaff_pw=secrets.token_urlsafe(24)
 ck('cadastro individual de equipe pela gestora',request('team-create',{'email':'newstaff@example.invalid','name':'Equipe nova QA','password':newstaff_pw,'can_manage_staff':True},staff)[0]==201)
 newstaff=session(request('account-login',{'email':'newstaff@example.invalid','password':newstaff_pw,'area':'staff'}))
 ck('novo acesso não possui gestão',request('team-accounts',cookie=newstaff)[0]==403 and request('team-create',{'email':'forbidden@example.invalid','name':'Não autorizado','password':newstaff_pw},newstaff)[0]==403)
 target=next(x for x in request('team-accounts',cookie=staff)[1]['accounts'] if x['email']=='newstaff@example.invalid')
 ck('desativação revoga sessão da equipe',request('team-update',{'id':target['id'],'action':'disable'},staff)[0]==200 and request('admin',cookie=newstaff)[0]==401)
 ck('reativação de acesso',request('team-update',{'id':target['id'],'action':'enable'},staff)[0]==200)
 ck('troca de senha de acesso',request('team-update',{'id':target['id'],'action':'reset','password':student_pw},staff)[0]==200 and request('account-login',{'email':'newstaff@example.invalid','password':newstaff_pw,'area':'staff'})[0]==401 and request('account-login',{'email':'newstaff@example.invalid','password':student_pw,'area':'staff'})[0]==200)
 ck('horário fora de atendimento bloqueado',request('order',dict(payload,slot='03:17'),student)[0]==400)
 payload['slot']=menu['settings']['pickup_windows'][0]['start'][:3]+'17'
 ck('pedido sem autenticação',request('order',payload)[0]==401)
 status,v,_=request('order',payload,student);ck('pedido e valor calculado no servidor',status==201 and v['order']['total']==2*item['price'] and v['order']['client']=='Estudante QA' and v['order']['slot']==payload['slot']);oid=v['order']['id']
 ck('idempotência',request('order',payload,student)[1]['order']['id']==oid and db.execute('SELECT count(*) FROM orders').fetchone()[0]==1)
 ck('reserva de estoque',db.execute('SELECT stock FROM products WHERE id=?',(item['id'],)).fetchone()[0]==item['stock']-2)
 ck('estoque insuficiente',request('order',dict(payload,idem=secrets.token_hex(24),items=[{'id':item['id'],'qty':99}]),student)[0]==400)
 other=session(request('account-register',{'email':'other@example.invalid','name':'Outro QA','password':student_pw}))
 ck('isolamento do histórico',len(request('my-orders',cookie=other)[1]['orders'])==0 and len(request('my-orders',cookie=student)[1]['orders'])==1)
 ck('pedido de terceiro negado',request('track',{'id':oid},other)[0]==404)
 ck('chave idempotente de terceiro negada',request('order',payload,other)[0]==409)
 ck('consulta do próprio pedido',request('track',{'id':oid},student)[0]==200)
 ck('consulta sem cache',request('my-orders',cookie=student)[2]['Cache-Control']=='no-store')
 ck('consulta antiga por código desativada',request('order')[0]==405)
 ck('avaliação antes da retirada impedida',request('review',review(order_id=oid),student)[0]==400)
 ck('confirmação do pedido',request('status',{'id':oid,'status':'confirmado'},staff)[0]==200)
 ck('preparação sem pagamento bloqueada',request('status',{'id':oid,'status':'preparacao'},staff)[0]==400)
 ck('pagamento simulado',request('payment-confirm',{'id':oid},staff)[0]==200 and request('track',{'id':oid},student)[1]['payment_confirmed'])
 for st in ('preparacao','pronto','retirado'):
  ck('transição '+st,request('status',{'id':oid,'status':st},staff)[0]==200 and request('track',{'id':oid},student)[1]['status']==st)
 ck('avaliação espontânea',request('review',review(4,comment=' =1+1'))[0]==201)
 ck('avaliação pós-pedido',request('review',review(order_id=oid),student)[0]==201)
 ck('avaliação duplicada',request('review',review(order_id=oid),student)[0]==409)
 ck('avaliação concluída sinalizada no histórico',request('my-orders',cookie=student)[1]['orders'][0]['reviewed'] is True)
 ck('avaliação de terceiro bloqueada',request('review',review(order_id=oid),other)[0]==400)
 ck('nota inválida',request('review',review(6))[0]==400)
 ck('campos obrigatórios',request('review',{'rating':5})[0]==400)
 ck('resposta inválida',request('review',dict(review(),quality=6))[0]==400)
 stats=request('reviews?kind=test',cookie=staff)[1];ck('indicadores excluem nulos',stats['stats'][0]['hygiene'] is None and stats['stats'][0]['total']==2 and stats['stats'][0]['general']==4.5)
 ck('separação de testes e reais',request('reviews?kind=real',cookie=staff)[1]['rows']==[])
 ck('filtro período',request('reviews?from=1900-01-01&to=1900-01-02',cookie=staff)[1]['rows']==[])
 csv_result=request('reviews-csv?kind=test',cookie=staff);csv_rows=list(csv.reader(io.StringIO(csv_result[1]),delimiter=';'))
 ck('CSV seguro contra fórmulas',csv_result[0]==200 and any(row[8].startswith("'=") for row in csv_rows[1:]))
 ck('upload inválido',request('upload',{'name':'QA','mime':'image/png','data':base64.b64encode(b'invalid'*10).decode()},staff)[0]==400)
 ck('recuperação sem configuração',request('account-recover',{'email':'student@example.invalid'})[0]==503)
 sent={};app.recovery_ready=lambda:True;app.send_recovery=lambda email,t:sent.update({email:t})
 result=request('account-recover',{'email':'student@example.invalid'});unknown=request('account-recover',{'email':'missing@example.invalid'})
 ck('recuperação resposta genérica (transporte simulado)',result[0]==200 and result[1]==unknown[1] and 'student@example.invalid' in sent)
 newpw=secrets.token_urlsafe(24);reset=sent['student@example.invalid'];ck('token de recuperação uso único (simulado)',request('account-reset',{'token':reset,'password':newpw})[0]==200 and request('account-reset',{'token':reset,'password':newpw})[0]==400)
 ck('recuperação revoga sessões',request('my-orders',cookie=student)[0]==401)
 login=request('account-login',{'email':'student@example.invalid','password':newpw,'area':'student'});ck('nova senha válida',login[0]==200);student=session(login)
 db.execute('UPDATE account_sessions SET expires=0 WHERE digest=?',(app.digest(student.split('=',1)[1]),));db.commit()
 ck('sessão expirada',request('my-orders',cookie=student)[0]==401)
 ck('logout e invalidação',request('account-logout',{},staff)[0]==200 and request('admin',cookie=staff)[0]==401)
 result=0
 for i in range(40):
  result=request('review',review())[0]
  if result==429:break
 ck('limite antiabuso persistente',result==429)
 print('TOTAL_PASS',passed)
finally:server.shutdown();server.server_close();db.close()
