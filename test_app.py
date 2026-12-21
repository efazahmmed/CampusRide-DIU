import unittest, tempfile, threading, time, http.client, json, contextlib, io
from pathlib import Path
import app

class Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        app.DB=Path(cls.temp.name)/'tmp.db'
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            app.setup()
        cls.keys=dict(line.split() for line in output.getvalue().splitlines()[:3])
        cls.server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        threading.Thread(target=cls.server.serve_forever,daemon=True).start()
        cls.cookies={}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.temp.cleanup()

    def req(self,who,action,code=200,**kw):
        h=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        h.request('POST','/api/'+action,json.dumps(kw),{'Content-Type':'application/json','X-Ride':'1','Cookie':self.cookies.get(who,'')})
        r=h.getresponse()
        obj=json.loads(r.read())
        if r.getheader('Set-Cookie'):
            self.cookies[who]=r.getheader('Set-Cookie').split(';')[0]
        h.close()
        self.assertEqual(r.status,code,obj)
        return obj

    def test_flow(self):
        q=self.req
        q('none','state',401)
        q('none','login',401,name='student',password='bad')
        for name,p in self.keys.items():
            q(name,'login',name=name,password=p)
        q('student','save',403)
        q('student','start',403)
        q('driver','delete',403,id=1)
        q('admin','user',name='second',role='driver',password='test-password-22')
        q('second','login',name='second',password='test-password-22')
        q('second','start',403,id=1)
        q('admin','clear')
        data=(app.ROOT/'sample.csv').read_text(encoding='utf8')
        q('admin','import',400,csv=data+data.splitlines()[1])
        self.assertEqual(q('student','state')['trips'],[])
        self.assertEqual(q('admin','import',csv=data)['count'],6)
        trip=q('admin','state')['trips'][0]
        trip['departure']='06:45'
        q('admin','save',**trip)
        i=trip['id']
        student=q('student','state')['trips'][0]
        self.assertEqual(student['departure'],'06:45')
        self.assertNotIn('driver',student)
        gps=dict(id=i,lat=23.81,lng=90.37,accuracy=14,captured=time.time()*1000)
        q('driver','start',400,**dict(gps,lat=120))
        key=q('driver','start',**gps)['nonce']
        q('admin','delete',400,id=i)
        q('driver','ping',409,**gps,nonce='x')
        q('driver','ping',**dict(gps,lat=23.82),nonce=key)
        point=q('student','state')['live'][0]
        self.assertEqual(point['lat'],23.82)
        self.assertNotIn('nonce',point)
        q('driver','stop',id=i)
        self.assertFalse(q('student','state')['live'])
        q('driver','start',**gps)
        with app.closing(app.sqlite3.connect(app.DB)) as db,db:
            db.execute('UPDATE active SET ts=ts-100')
        self.assertFalse(q('student','state')['live'])
        q('driver','start',**gps)
        q('driver','logout')
        self.assertFalse(q('student','state')['live'])
        q('admin','delete',id=i)
        self.assertEqual(len(q('student','state')['trips']),5)

if __name__=='__main__': unittest.main()
