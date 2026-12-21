import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import tempfile,unittest,sqlite3,json
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from core import Store,Listener,summarize,mongo_rows
import subprocess
T=datetime(2026,1,1,12,tzinfo=timezone.utc)
def track(title='Луна', state='PLAYING',pos=0):
    return dict(title=title,artist='Исполнитель',duration=100000,position=pos,state=state,app='YandexMusic')
def event(i,kind,t,device='android-1'):
    return dict(device_id=device,event_id=str(i),title='Море',artist='Дуэт',source='yandex_music',
        duration_ms=100000,position_ms=None,playback_state=None,track_id=None,event_type=kind,
        occurred_at=(T+timedelta(seconds=t)).isoformat())
def sample():
    return [event(1,'TRACK_STARTED',0),event(2,'TRACK_ENDED',100)]
class Checks(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.db=Store(self.root/'desk.sqlite3');self.addCleanup(self.db.close)
        self.listen=Listener(self.db)
    def see(self,t,*a):
        self.listen.observe(track(*a),T+timedelta(seconds=t))
    def test_play(self):
        for i in range(0,22,2):self.see(i)
        self.see(21,'Луна','PAUSED')
        self.see(26,'Луна','PLAYING')
        self.see(35,'Мир')
        self.see(36,'День')
        self.listen.observe(None,T+timedelta(seconds=40))
        s,_=summarize(list(self.db.rows()))
        self.assertEqual((s['listens'],s['skips'],s['listened_ms'],s['started']),(1,1,35000,3))
        self.assertEqual(len(list(self.db.rows())),8)
    def test_suspension_reopen(self):
        self.see(0);self.see(7)
        self.listen=Listener(self.db);self.see(800)
        s,_=summarize(list(self.db.rows()))
        self.assertEqual((s['listened_ms'],s['started']),(7000,2))
    def test_skip_at_tail(self):
        self.see(0);self.see(1,'Луна','PLAYING',99999);self.see(2,'Еще')
        self.assertEqual(list(self.db.rows())[1]['event_type'],'TRACK_ENDED')
    def test_json(self):
        self.assertEqual(self.db.ingest(sample()),(2,0));out=self.root/'книга.jsonl'
        self.db.export(out)
        self.assertEqual(self.db.infile(out),(0,2))
        with self.assertRaises(ValueError):self.db.ingest([event(3,'TRACK_STARTED',1),dict(sample()[1],title='X')])
        self.assertEqual(len(list(self.db.rows())),2)
        out.write_text(json.dumps(event(8,'TRACK_STARTED',1))+'\n{',encoding='utf8')
        with self.assertRaises(ValueError):self.db.infile(out)
        self.assertEqual(len(list(self.db.rows())),2)
    def test_legacy(self):
        p=self.root/'events.sqlite3'
        c=sqlite3.connect(p);c.execute('CREATE TABLE events(seq INTEGER PRIMARY KEY,body TEXT)')
        for e in sample():c.execute('INSERT INTO events(body) VALUES(?)',(json.dumps(e),))
        c.commit();c.close();before=p.read_bytes()
        self.assertTrue(self.db.migrate([p]));self.assertEqual(self.db.migrate([p]),[])
        self.assertEqual(self.db.infile(p),(0,2))
        self.assertEqual(before,p.read_bytes())
    def test_mongo(self):
        response=subprocess.CompletedProcess([],0,stdout='\n'.join(map(json.dumps,sample())).encode())
        with patch('core.subprocess.run',return_value=response):
            self.assertEqual(self.db.ingest(mongo_rows()),(2,0))
            self.assertEqual(self.db.ingest(sample()),(0,2))
    def test_periods(self):
        self.db.ingest(sample()+[event(3,'TRACK_STARTED',300,'windows-1'),event(4,'TRACK_CHANGED',335,'windows-1')])
        rows=list(self.db.rows())
        s,_=summarize(rows)
        self.assertEqual((s['repeats'],s['complete'],s['listens']),(1,1,2))
        self.assertEqual(summarize(rows,'day','',T+timedelta(days=2))[0]['started'],0)
        self.assertEqual(summarize(rows,'all','windows-1')[0]['listened_ms'],35000)
        self.assertEqual(sum(s['hours']),2);self.assertEqual(sum(s['weekdays']),2)
    def test_reader_protocol(self):
        import sys
        from ui import QApplication,Window,QProcess
        app=QApplication.instance() or QApplication([]);app.setStyle('Fusion')
        w=Window(self.db,False)
        proc=QProcess(w);w.reader=proc;w.building=False
        proc.readyReadStandardOutput.connect(w.output)
        wire='\n'.join(json.dumps(x,ensure_ascii=False) for x in
            [{'ids':['YandexMusic']},track(),track('Луна','PAUSED'),{'state':'STOP'}])
        proc.start(sys.executable,['-X','utf8','-c','print('+repr(wire)+')'])
        self.assertTrue(proc.waitForFinished(4500))
        w.output();w.pulse()
        self.assertEqual([e['event_type'] for e in w.entries],['TRACK_STARTED','PLAYBACK_PAUSED','PLAYBACK_STOPPED'])
        self.assertEqual(w.source.itemData(1),'YandexMusic')
        self.assertEqual(w.entries[0]['title'],'Луна')
        w.close()
    def test_ui(self):
        from ui import QApplication,Window
        app=QApplication.instance() or QApplication([]);app.setStyle('Fusion')
        self.db.ingest(sample())
        w=Window(self.db,False);w.show();app.processEvents()
        for i in range(5):w.nav[i].click();app.processEvents();self.assertEqual(w.stack.currentIndex(),i)
        self.assertEqual(w.kpis[1].text(),'1');w.query.setText('море');self.assertEqual(len(w.filtered),2)
        w.query.setText('другое');self.assertEqual(len(w.filtered),0)
        w.period.setCurrentIndex(0);self.assertEqual(w.kpis[1].text(),str(int(T.astimezone().date()==datetime.now().astimezone().date())))
        w.close()
if __name__=='__main__':unittest.main()
