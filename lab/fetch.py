import json, random, sys, time, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0,"scripts")
import card_pictures as C
out=Path("lab/cards");out.mkdir(parents=True,exist_ok=True);random.seed(3);todo={};names={}
# names, to tell printings of one card apart from other cards
b=C.ask("https://api.scryfall.com/bulk-data").json()["data"];print(json.dumps(b,indent=1),flush=True)
for k in b:
    if k["type"]=="default_cards":
        for f,u in k.items():
            if f.endswith("uri") and f!="uri":
                r=C.requests.get(u,headers=C.AGENT,timeout=60,stream=True);print(f,r.status_code,dict(r.headers),r.raw.read(300,decode_content=True)[:300],flush=True);r.close()
real=C.json.loads
def loads(x,*a,**k):
    c=real(x,*a,**k)
    if isinstance(c,dict) and "oracle_id" in c or isinstance(c,dict) and "card_faces" in c:names[c["id"]]=c["name"]
    return c
C.json.loads=loads
for key,n,g,ext in(("scryfall",6000,"magic","jpg"),("tcgdex",5000,"pokemon","webp"),("ygoprodeck",2500,"yugioh","jpg")):
    all_=list(C.SOURCES[key]());print(key,len(all_),all_[:1],flush=True)
    for i,u in random.sample(all_,min(n,len(all_))):todo[f"{g}_{abs(hash(u))}.{ext}"]=(key,g,i,u)
C.json.loads=real
for c in C.ask("https://api.tcgdex.net/v2/en/cards").json():names[c["id"]]=c["name"]
bad={}
def run(key):
    pace=C.PACE[key];lock=threading.Lock();nxt=[0.0]
    def one(f):
        with lock:nxt[0]=max(nxt[0],time.monotonic())+1/pace;w=nxt[0]-time.monotonic()
        time.sleep(max(0,w))
        try:(out/f).write_bytes(C.ask(todo[f][3]).content)
        except Exception as e:bad[(key,type(e).__name__)]=bad.get((key,type(e).__name__),0)+1
    with ThreadPoolExecutor(12) as p:list(p.map(one,[f for f in todo if todo[f][0]==key]))
t=time.time()
with ThreadPoolExecutor(3) as p:list(p.map(run,C.SOURCES))
print("downloaded",time.time()-t,bad)
m={f:[g,names.get(i,i)] for f,(k,g,i,u) in todo.items() if (out/f).exists()}
for g in("magic","pokemon","yugioh"):
    s=[(out/f).stat().st_size for f in m if m[f][0]==g];print(g,len(s),sum(s)/max(1,len(s)))
(out/"meta.json").write_text(json.dumps(m))
