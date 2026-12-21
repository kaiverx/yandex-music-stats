"""One local event store. Windows observations and imports share a wire contract."""
import sys, os, json, sqlite3, uuid, subprocess, tempfile
from pathlib import Path
from datetime import datetime, timezone, timedelta
from contextlib import closing
from contract import normalize
from stats import statistics

BASE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "MusicStats"
ROOT = Path(sys.executable if getattr(sys,'frozen',False) else __file__).resolve().parent
UTC = timezone.utc

def now():
    return datetime.now(UTC)

def legacy_files():
    return list(dict.fromkeys([BASE/"events.sqlite3", ROOT/"musicstats-phone.sqlite3",
        ROOT.parent/"musicstats-phone.sqlite3", Path("C:/MusicStats/musicstats-phone.sqlite3")]))

def legacy_rows(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=4)) as db:
        for body, in db.execute('SELECT body FROM events ORDER BY seq'):
            yield json.loads(body)

def json_rows(lines):
    for i,line in enumerate(lines,1):
        try:
            yield json.loads(line)
        except json.JSONDecodeError as err:
            raise ValueError(f'Строка {i} повреждена') from err

def mongo_rows():
    # The original Compose project did not publish the MongoDB port.
    script = ('db.getSiblingDB("musicstats").events.find({},{_id:0}).sort({occurred_at:1,_id:1})'
              '.forEach(d=>print(JSON.stringify(d)))')
    r=subprocess.run(['docker','exec','musicstats-mongo-1','mongosh','--quiet','--norc','--eval',script],
            capture_output=True, timeout=180, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if r.returncode:
        raise RuntimeError('Запусти прежний контейнер musicstats-mongo-1 в Docker Desktop.\n'+r.stderr.decode('utf8','replace')[:400])
    yield from json_rows(r.stdout.decode('utf-8-sig').splitlines())

class Store:
    def __init__(self,path=None):
        self.path=Path(path or BASE/'desktop.sqlite3')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.path,timeout=8)
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS journal(seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, stamp TEXT NOT NULL, body TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS timeline ON journal(stamp,seq);
        """)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO meta VALUES('id',?)",('windows-'+str(uuid.uuid4()),))
        self.device=self.get('id')
    def close(self):
        self.db.close()
    def get(self,k):
        r=self.db.execute('SELECT v FROM meta WHERE k=?',(k,)).fetchone()
        return r[0] if r else ''
    def put(self,k,v):
        self.db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',(k,v))
    def add(self,raw):
        e=normalize(raw)
        body=json.dumps(e,ensure_ascii=False,sort_keys=True,separators=(',',':'))
        if self.db.execute('INSERT OR IGNORE INTO journal(id,stamp,body) VALUES(?,?,?)',
                            (e['event_id'],e['occurred_at'],body)).rowcount:
            return 1
        if self.db.execute('SELECT body FROM journal WHERE id=?',(e['event_id'],)).fetchone()[0]!=body:
            raise ValueError('Конфликт event_id '+e['event_id'])
        return 0
    def ingest(self,rows):
        count=total=0
        with self.db:
            for total,row in enumerate(rows,1):
                try: count+=self.add(row)
                except (ValueError,TypeError,OverflowError) as e:
                    raise ValueError(f'Запись {total} · {e}') from e
        return count,total-count
    def infile(self,path):
        if path.resolve()==self.path.resolve(): raise ValueError('Этот архив уже открыт')
        if path.suffix.lower() in ('.sqlite3','.db','.sqlite'): return self.ingest(legacy_rows(path))
        with path.open(encoding='utf-8-sig') as file: return self.ingest(json_rows(file))
    def migrate(self,paths):
        messages=[]
        for path in paths:
            if not path.is_file(): continue
            key='migrated:'+str(path.resolve())
            if self.get(key): continue
            try:
                n,_=self.infile(path)
                with self.db: self.put(key,'1')
                messages.append(f'{path.name} · добавлено {n}')
            except Exception as e: messages.append(f'{path.name} · ошибка {e}')
        return messages
    def export(self,path):
        if path.suffix.lower()!='.jsonl': raise ValueError('Сохрани файл с расширением .jsonl')
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=path.parent,delete=False) as out:
                tmp=Path(out.name)
                for body, in self.db.execute('SELECT body FROM journal ORDER BY stamp,seq'):
                    out.write(body+'\n')
            os.replace(tmp,path)
        finally:
            if tmp: tmp.unlink(missing_ok=True)
    def rows(self):
        for body, in self.db.execute('SELECT body FROM journal ORDER BY stamp,seq'):
            e=json.loads(body)
            e['occurred_at']=datetime.fromisoformat(e['occurred_at'])
            yield e
    def snapshot(self):
        raw=self.get('snapshot')
        return json.loads(raw) if raw else None

class Listener:
    def __init__(self,store):
        self.store=store
        self.prev=store.snapshot()
        self.tick=None
    def observe(self,item,at=None):
        at=at or now()
        prev=self.prev
        cur = dict(item,at=at.isoformat()) if item and item['state'] in ('PAUSED','PLAYING') else None
        edges=[]
        def emit(kind,data,when):
            edges.append(dict(event_id=str(uuid.uuid4()),device_id=self.store.device,event_type=kind,
                title=data['title'], artist=data.get('artist'), duration_ms=data.get('duration'),
                position_ms=data.get('position'),playback_state='STOPPED' if kind in
                ('TRACK_ENDED','TRACK_CHANGED','PLAYBACK_STOPPED') else data['state'],occurred_at=when.isoformat()))
        if prev:
            last=datetime.fromisoformat(prev['at'])
            gap=at-last
            if gap>timedelta(seconds=10) or gap.total_seconds()<0:
                emit('PLAYBACK_STOPPED',prev,last)
                prev=None
        if prev and (not cur or any(cur.get(k)!=prev.get(k) for k in ('title','artist','app'))):
            d,p=prev.get('duration'),prev.get('position')
            end=d and d>=5000 and p is not None and p>=d-1500
            emit('TRACK_ENDED' if end else 'TRACK_CHANGED' if cur else 'PLAYBACK_STOPPED',prev,at)
            prev=None
        if cur:
            if not prev:
                if cur['state']=='PLAYING': emit('TRACK_STARTED',cur,at)
                else: cur=None
            elif prev['state']!=cur['state']:
                emit('PLAYBACK_RESUMED' if cur['state']=='PLAYING' else 'PLAYBACK_PAUSED',cur,at)
        if edges or (cur and (not self.tick or (at-self.tick).total_seconds()>=5)):
            with self.store.db:
                for e in edges: self.store.add(e)
                self.store.put('snapshot',json.dumps(cur) if cur else '')
            self.tick=at
        self.prev=cur
        return len(edges)

def summarize(rows,period='all',device='',at=None,current=None):
    filtered=[e for e in rows if not device or device==e['device_id']]
    return statistics(filtered,at or now(),None,period,current),filtered
