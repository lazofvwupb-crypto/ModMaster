"""Conservative identity gate. Database is data only; never executes or migrates hashes."""
from pathlib import Path
from collections import defaultdict
import json, hashlib, os, re, tempfile, time, threading, urllib.request
from .parser import Doc, HASH, kv
BASE=Path(__file__).resolve().parents[1]
SEED=BASE/'knowledge/character_database.json'
# Proposed data path in the verified maintainer repository. Until published, seed/cache works.
URL='https://raw.githubusercontent.com/wonidie66/ORFix-Repair/main/hash-database/database.json'
MAX=4*1024*1024
CATEGORIES={'PlayerCharacterData','Characters','WeaponData','EnemyData','NPCData','MiscellaneousData','SkillData'}
ROLES={'position','draw','ib','face_diffuse','hint'}
# Independently observed scene target signatures stay excluded even if a remote DB omits them.
LOCAL_NONCHAR=frozenset('74cb4179 b2bc717f 3b595e58 708a8fef 485ee530 4233b9fe aed3ffae 2736d089 abaeecec 937a8633 47079639 e483d037 df6d4658 808e9999 52b60806'.split())

def canonical(entries):return json.dumps(entries,ensure_ascii=True,separators=(',',':')).encode('ascii')
class Database:
    def __init__(self,data):
        if not isinstance(data,dict) or type(data.get('schema')) is not int or data.get('schema')!=1 or type(data.get('revision')) is not int or not 1<=data['revision']<=2**31-1:raise ValueError('unsupported database schema/revision')
        entries=data.get('entries')
        if not isinstance(entries,list) or not 1<=len(entries)<=60000:raise ValueError('invalid entry count')
        if hashlib.sha256(canonical(entries)).hexdigest()!=data.get('sha256'):raise ValueError('database digest mismatch')
        self.index=defaultdict(list);seen=set()
        for row in entries:
            if not isinstance(row,list) or len(row)!=4 or not all(isinstance(x,str) for x in row):raise ValueError('invalid row')
            h,c,o,r=row
            if not re.fullmatch('[0-9a-f]{8}',h) or c not in CATEGORIES or not 1<=len(o)<=240 or any(ord(x)<32 for x in o) or r not in ROLES or tuple(row) in seen:raise ValueError('invalid/duplicate fingerprint')
            seen.add(tuple(row));self.index[h].append((c,o,r))
        self.revision=data['revision'];self.digest=data['sha256'];self.data=data
    @classmethod
    def parse(cls,b):
        if len(b)>MAX:raise ValueError('database too large')
        return cls(json.loads(b.decode('utf-8')))
    def objects(self,h,role):
        rows=self.index.get(h.lower(),())
        # Any non-character association is a veto, even if another row is positive.
        if self.noncharacter(h):return set()
        # Untyped labels cannot grant permission. Multiple distinct identities are ambiguous.
        identities={o for c,o,r in rows if c=='PlayerCharacterData'}
        if len(identities)!=1:return set()
        return {o for c,o,r in rows if c=='PlayerCharacterData' and r==role}
    def noncharacter(self,h):return h.lower() in LOCAL_NONCHAR or any(c not in ('PlayerCharacterData','Characters') for c,_,_ in self.index.get(h.lower(),()))

def cache_dir():return Path(os.getenv('LOCALAPPDATA') or Path.home()/'.cache')/'ORFixRepair'/'hash-database'
def bounded_read(path):
    with path.open('rb') as f:return f.read(MAX+1)

def load_database():
    seed=Database.parse(bounded_read(SEED))
    try:
        cache=Database.parse(bounded_read(cache_dir()/'database.json'))
        if cache.revision>seed.revision or cache.revision==seed.revision and cache.digest==seed.digest:return cache
    except (OSError,ValueError,TypeError):pass
    return seed

def atomic_write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.db-')
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
_LOCK=threading.Lock()
def update_database(force=False, fetch=None):
    """HTTPS only, pinned URL, monotonic revision, schema + digest, atomic cache. No Mod data sent."""
    with _LOCK:
        dest=cache_dir();stamp=dest/'last-attempt.txt';current=load_database()
        if not force:
            try:
                if time.time()-float(stamp.read_text(encoding='ascii'))<86400:return 'cached'
            except (OSError,ValueError):pass
        try:
            atomic_write(stamp,str(time.time()).encode('ascii'))
            if fetch is None:
                req=urllib.request.Request(URL,headers={'User-Agent':'ORFixRepair/5.1.2','Accept':'application/json','Accept-Encoding':'identity'})
                with urllib.request.build_opener(NoRedirect()).open(req,timeout=5) as res:b=res.read(MAX+1)
            else:b=fetch()
            nxt=Database.parse(b)
            if nxt.revision<current.revision or nxt.revision==current.revision and nxt.digest!=current.digest:raise ValueError('rollback or conflicting revision')
            if nxt.revision==current.revision:return 'up-to-date'
            latest=load_database()
            if nxt.revision<=latest.revision:
                if nxt.revision==latest.revision and nxt.digest==latest.digest:return 'up-to-date'
                raise ValueError('cache changed during update')
            atomic_write(dest/'database.json',b);return 'updated'
        except (OSError,ValueError,TypeError) as e:return 'retained: '+str(e)

UPDATE_STATUS='not checked in this session'
def start_update():
    def worker():
        global UPDATE_STATUS
        UPDATE_STATUS='checking'
        try:UPDATE_STATUS=update_database()
        except (OSError,ValueError,TypeError) as e:UPDATE_STATUS='retained: '+str(e)
    threading.Thread(target=worker,daemon=True,name='ORFixHashUpdate').start()

class Identity:
    def __init__(self,d,db):
        self.d=d;self.db=db;self.roots={s.key:s for s in d.sections if s.key.startswith(('textureoverride','shaderoverride','customshader','present'))}
        # Include post run edges too. Unknown callers are not allowed to certify a shared list.
        self.reverse=defaultdict(set)
        for s in d.sections:
            for _,k,v in d.items(s):
                if k in ('run','post run','pre run') and v.lower().startswith('commandlist'):
                    self.reverse[v.lower()].add(s.key)
    def direct(self,s,face=False):
        d=self.d;h=d.value(s,'hash').lower()
        if not HASH.fullmatch(h) or self.db.noncharacter(h):return None
        if face:
            # Only independently curated typed face texture hashes qualify; unknown face stays intact.
            ids=self.db.objects(h,'face_diffuse')
            return next(iter(ids)) if len(ids)==1 else None
        ids=self.db.objects(h,'ib')
        if not ids:return None
        tail=s.key.removeprefix('textureoverride')
        # A known IB alone is insufficient. Require a same-stem IB root and independent typed Position/Draw VB.
        for root in d.sections:
            if not root.key.startswith('textureoverride') or not root.key.endswith('ib'):continue
            stem=root.key[len('textureoverride'):-2]
            if not stem or tail not in {stem+x for x in ('head','body','dress','extra','eyeshead','eyehead','hairhead')} or d.value(root,'hash').lower()!=h:continue
            if root.key==s.key:continue
            matches=set();conflict=False
            for suffix,role in [('position','position'),('vertexlimitraise','draw'),('drawvb','draw')]:
                x=d.by.get('textureoverride'+stem+suffix)
                if not x:continue
                vh=d.value(x,'hash').lower()
                if vh==h:continue
                if self.db.noncharacter(vh):conflict=True;break
                # Position resource must actually bind a valid local VB, not a comment or a name alone.
                if role=='position' and not d.file(d.value(x,'vb0')):continue
                known=self.db.objects(vh,role)
                if known and not (ids & known):conflict=True;break
                matches|=ids & known
            if not conflict and len(matches)==1:return next(iter(matches))
        return None
    def eligible(self,key,face=False):
        if self.d.unsafe_global() or self.d.legacy():return False
        if key in self.roots:
            return key.startswith('textureoverride') and bool(self.direct(self.roots[key],face))
        if not key.startswith('commandlist'):return False
        # Every reachable caller must terminate at a confirmed root for the same character.
        memo={}
        def walk(n,stack):
            if n in stack or len(stack)>=64:return set(),False
            if n in memo:return memo[n]
            if n in self.roots:
                s=self.roots[n];o=self.direct(s,face) if n.startswith('textureoverride') else None
                return ({o},True) if o else (set(),False)
            if not n.startswith('commandlist') or not self.reverse.get(n):return set(),False
            result=set()
            for parent in self.reverse[n]:
                ids,ok=walk(parent,stack|{n})
                if not ok:return set(),False
                result|=ids
            memo[n]=(result,len(result)==1);return memo[n]
        return walk(key,set())[1]

def changed_sections(d,out):
    other=Doc(d.path,out)
    if [s.key for s in d.sections]!=[s.key for s in other.sections]:return None
    a=d.sections[0].start if d.sections else len(d.lines);b=other.sections[0].start if other.sections else len(other.lines)
    if d.lines[:a]!=other.lines[:b]:return None
    return [s.key for s,t in zip(d.sections,other.sections) if d.lines[s.start:s.end]!=other.lines[t.start:t.end]]
