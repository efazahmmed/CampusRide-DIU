"""DIU transport prototype. Python 3.11+, no pip packages."""
import csv, hashlib, hmac, io, json, math, os, re, secrets, sqlite3, sys, time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'private.sqlite'
FIELDS = 'bus route stops departure days driver'.split()
SECURE = os.getenv('HTTPS_ONLY') == '1'

def check(ok, message='Invalid input'):
    if not ok:
        raise ValueError(message)

def password(p, salt):
    return hashlib.pbkdf2_hmac('sha256', p.encode(), salt, 600000)

def setup():
    with closing(sqlite3.connect(DB)) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY,role TEXT,salt BLOB,pw BLOB);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,name TEXT,expires INTEGER);
        CREATE TABLE IF NOT EXISTS attempts(ip TEXT,ts INTEGER);
        CREATE TABLE IF NOT EXISTS trips(id INTEGER PRIMARY KEY AUTOINCREMENT,
          bus TEXT,route TEXT,stops TEXT,departure TEXT,days TEXT,driver TEXT,sample INTEGER);
        CREATE TABLE IF NOT EXISTS active(id INTEGER PRIMARY KEY,bus TEXT UNIQUE,driver TEXT UNIQUE,
          owner TEXT,nonce TEXT,ts INTEGER,lat REAL,lng REAL,accuracy REAL);
        """)
        if not db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            for role in ['admin','student','driver']:
                p = secrets.token_urlsafe(10)
                add_user(db, role, role, p)
                print(role, p)
            for r in csv.DictReader((ROOT/'sample.csv').read_text(encoding='utf8').splitlines()):
                save(db,r,1)
            print('Save these first-run passwords privately. They are not printed again.')

def add_user(db,name,role,p):
    check(re.fullmatch(r'[a-z0-9_.@-]{3,80}', name) and role in ('driver','student','admin'))
    check(10<=len(p)<=128,'Password must be 10 to 128 characters')
    salt = secrets.token_bytes(16)
    db.execute("INSERT INTO users VALUES(?,?,?,?)",(name,role,salt,password(p,salt)))

def save(db,r,sample=0):
    vals=[r[k].strip() for k in FIELDS]
    bus,route,stops,t,days,driver=vals
    check(all(0<len(x)<=limit for x,limit in zip(vals,[32,100,600,5,7,80])))
    check(re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d',t),'Use HH:MM')
    check(re.fullmatch('[0-6]+',days) and len(set(days))==len(days),'Use 0=Sun through 6=Sat')
    check(len(stops.split('|'))>=2 and all(x.strip() for x in stops.split('|')),'Enter stops separated by |')
    check(db.execute("SELECT 1 FROM users WHERE role='driver' AND name=?",(driver,)).fetchone(),'Unknown driver')
    i=int(r.get('id') or 0)
    check(not db.execute("SELECT 1 FROM active WHERE id=?",(i,)).fetchone(),'Stop this trip first')
    for row in db.execute("SELECT days FROM trips WHERE id<>? AND departure=? AND (lower(bus)=lower(?) OR driver=?)",(i,t,bus,driver)):
        check(not set(row[0]) & set(days),'Bus or driver already scheduled at this time')
    if i:
        check(db.execute("UPDATE trips SET bus=?,route=?,stops=?,departure=?,days=?,driver=? WHERE id=?",(*vals,i)).rowcount)
    else:
        db.execute("INSERT INTO trips(bus,route,stops,departure,days,driver,sample) VALUES(?,?,?,?,?,?,?)",(*vals,sample))

def expire(db,now):
    db.execute('DELETE FROM sessions WHERE expires<=?',(now,))
    db.execute('DELETE FROM active WHERE ts<=? OR owner NOT IN (SELECT token FROM sessions)',(now-90,))
    db.execute('DELETE FROM attempts WHERE ts<?',(now-120,))

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass

    def reply(self,code,data,kind='application/json',cookie=None):
        body=data if isinstance(data,bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header('Content-Type',kind+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','strict-origin-when-cross-origin')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('X-Content-Type-Options','nosniff')
        if cookie is not None:
            self.send_header('Set-Cookie','ride='+cookie+'; HttpOnly; SameSite=Strict; Path=/; Max-Age='+('43200' if cookie else '0')+('; Secure' if SECURE else ''))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path=='/ride.js':
            return self.reply(200,(ROOT/'ride.js').read_bytes(),'text/javascript')
        if self.path=='/':
            return self.reply(200,(ROOT/'portal.html').read_bytes(),'text/html')
        self.reply(404,{})

    def do_POST(self):
        try:
            check(self.path.startswith('/api/') and self.headers.get('X-Ride')=='1')
            check(self.headers.get_content_type()=='application/json')
            size=int(self.headers['Content-Length'])
            check(0<size<=250000)
            data=json.loads(self.rfile.read(size))
            check(isinstance(data,dict))
            self.cookie=None
            with closing(sqlite3.connect(DB,timeout=8)) as db, db:
                db.row_factory=sqlite3.Row
                db.execute('BEGIN IMMEDIATE')
                now=int(time.time())
                expire(db,now)
                code,result=self.handle_api(db,self.path[5:],data,now)
            self.reply(code,result,cookie=self.cookie)
        except sqlite3.IntegrityError:
            self.reply(409,{'error':'Account, driver or bus already in use'})
        except (TypeError,KeyError,AttributeError,ValueError,OverflowError,RecursionError,csv.Error) as e:
            self.reply(400,{'error':str(e)[:120] if type(e)==ValueError else 'Invalid data'})

    def handle_api(self,db,action,d,now):
        from http.cookies import SimpleCookie
        jar=SimpleCookie(self.headers.get('Cookie',''))
        token=jar['ride'].value if 'ride' in jar else ''
        if action=='login':
            ip=self.client_address[0]
            if db.execute('SELECT count(*) FROM attempts WHERE ip=?',(ip,)).fetchone()[0]>=12:
                return 429,{'error':'Try again in two minutes'}
            row=db.execute('SELECT * FROM users WHERE name=?',(d['name'].strip().lower(),)).fetchone()
            if not row or not hmac.compare_digest(row['pw'],password(d['password'],row['salt'])):
                db.execute('INSERT INTO attempts VALUES(?,?)',(ip,now))
                return 401,{'error':'Incorrect ID or password'}
            db.execute('DELETE FROM active WHERE owner=?',(token,))
            db.execute('DELETE FROM sessions WHERE token=?',(token,))
            self.cookie=secrets.token_urlsafe(32)
            db.execute('INSERT INTO sessions VALUES(?,?,?)',(self.cookie,row['name'],now+43200))
            return 200,{'role':row['role']}
        user=db.execute('SELECT u.name,u.role FROM users u JOIN sessions s ON s.name=u.name WHERE s.token=?',(token,)).fetchone()
        if not user: return 401,{'error':'Sign in required'}
        name,role=user
        if action=='logout':
            db.execute('DELETE FROM active WHERE owner=?',(token,))
            db.execute('DELETE FROM sessions WHERE token=?',(token,))
            self.cookie=''
        elif action=='state':
            trips=[]
            for row in db.execute('SELECT * FROM trips ORDER BY departure,id'):
                r=dict(row)
                if role=='driver' and r['driver']!=name: continue
                if role!='admin': del r['driver']
                trips.append(r)
            live=[]
            for row in db.execute('SELECT * FROM active'):
                if role=='driver' and row['driver']!=name: continue
                live.append(dict(id=row['id'],lat=row['lat'],lng=row['lng'],accuracy=row['accuracy'],
                                 age=now-row['ts'],mine=row['owner']==token))
            return 200,dict(name=name,role=role,trips=trips,live=live)
        elif role=='admin':
            if action=='save': save(db,d)
            elif action=='import':
                reader=csv.DictReader(io.StringIO(d['csv'].lstrip('\ufeff')))
                check(reader.fieldnames==FIELDS,'Expected '+','.join(FIELDS))
                rows=list(reader)
                check(0<len(rows)<=1000)
                for row in rows: save(db,row)
                return 200,dict(count=len(rows))
            elif action=='delete':
                check(not db.execute('SELECT 1 FROM active WHERE id=?',(d['id'],)).fetchone(),'End trip first')
                check(db.execute('DELETE FROM trips WHERE id=?',(d['id'],)).rowcount)
            elif action=='clear':
                check(not db.execute('SELECT 1 FROM trips JOIN active USING(id) WHERE sample=1').fetchone())
                db.execute('DELETE FROM trips WHERE sample=1')
            elif action=='user':
                check(d['role'] in ('driver','student'))
                add_user(db,d['name'].strip().lower(),d['role'],d['password'])
            elif action=='stop':
                db.execute('DELETE FROM active WHERE id=?',(d['id'],))
            else: return 403,{}
        elif role=='driver' and action in ('start','ping','stop'):
            i=int(d['id'])
            r=db.execute('SELECT bus FROM trips WHERE id=? AND driver=?',(i,name)).fetchone()
            if not r:return 403,{}
            if action=='stop':
                db.execute('DELETE FROM active WHERE id=? AND driver=? AND owner=?',(i,name,token))
            else:
                lat,lng,acc=[float(d[k]) for k in ('lat','lng','accuracy')]
                check(-90<=lat<=90 and -180<=lng<=180 and 0<=acc<=500,'GPS accuracy must be within 500 m')
                check(abs(now-float(d['captured'])/1000)<30,'Stale GPS. Check phone time.')
                if action=='start':
                    nonce=secrets.token_urlsafe(12)
                    db.execute('INSERT INTO active VALUES(?,?,?,?,?,?,?,?,?)',(i,r[0],name,token,nonce,now,lat,lng,acc))
                    return 200,dict(nonce=nonce)
                if not db.execute('UPDATE active SET ts=?,lat=?,lng=?,accuracy=? WHERE id=? AND owner=? AND nonce=?',
                                  (now,lat,lng,acc,i,token,d['nonce'])).rowcount:
                    return 409,{'error':'Trip expired. Start sharing again.'}
        else: return 403,{}
        return 200,{'ok':True}

if __name__=='__main__':
    setup()
    if '--reset' in sys.argv:
        import getpass
        name=input('Account ID: ').strip().lower()
        p=getpass.getpass('New password (10+ characters): ')
        check(10<=len(p)<=128)
        salt=secrets.token_bytes(16)
        with closing(sqlite3.connect(DB)) as db, db:
            check(db.execute('UPDATE users SET salt=?,pw=? WHERE name=?',(salt,password(p,salt),name)).rowcount)
            db.execute('DELETE FROM sessions WHERE name=?',(name,))
            expire(db,int(time.time()))
        sys.exit()
    port=int(os.getenv('PORT','8765'))
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    print(f'Open http://127.0.0.1:{port}/',flush=True)
    if '--open' in sys.argv:
        import webbrowser
        webbrowser.open(f'http://127.0.0.1:{port}/')
    try: server.serve_forever()
    except KeyboardInterrupt: server.server_close()
