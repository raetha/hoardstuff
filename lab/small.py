"""How well the small print is read, on photos made from scans of newer cards."""
import json,random,re,struct,subprocess,sys,time,collections,multiprocessing as mp
from pathlib import Path
import cv2,numpy as np
sys.path.insert(0,str(Path(__file__).parent));import photos
from early import HOME,S,scan
HERE=Path(__file__).parent
FRAMES={"1998-2003":"frame:1997 is:reprint year>=1998 has:watermark OR (frame:1997 year>=1999)","2003-2014":"frame:2003 year>=2003","2015-":"frame:2015 year>=2015"}
def some(name,q,many):
    f=HOME/f"some-{name}.json"
    if f.exists():return json.loads(f.read_text())
    out={}
    while len(out)<many:
        c=S.get("https://api.scryfall.com/cards/random",params={"q":f"({q}) game:paper lang:en -is:token -is:oversized is:hires border:black"},timeout=60);time.sleep(.6);c.raise_for_status();c=c.json()
        if c.get("image_uris"):out[c["id"]]={k:c.get(k) for k in("id","name","set","collector_number","released_at","image_uris")}
    f.write_text(json.dumps(list(out.values())));return list(out.values())
def pokemon(many):
    f=HOME/"some-pokemon.json"
    if f.exists():return json.loads(f.read_text())
    al=[c for c in S.get("https://api.tcgdex.net/v2/en/cards",timeout=60).json() if c.get("image") and not re.match(r"[ABP]\d*[ab]?-",c["id"])]
    r=random.Random(4);out=[]
    for c in r.sample(al,many*2):
        a=S.get(f"https://api.tcgdex.net/v2/en/cards/{c['id']}",timeout=60);time.sleep(.15)
        if a.status_code!=200:continue
        a=a.json();out.append({"id":"p-"+c["id"],"name":c["name"],"set":a["set"]["id"],"collector_number":c["localId"],"total":a["set"]["cardCount"]["official"],"image_uris":{"large":c["image"]+"/high.jpg"}})
        if len(out)==many:break
    f.write_text(json.dumps(out));return out
node=None
def work(job):
    global node
    f,seed,kind=job
    node=node or subprocess.Popen(["node",str(HERE/"read.mjs"),"6"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    g=np.random.default_rng(seed);im,pts=photos.photo(cv2.imread(f),2.8,g,kind);near=pts+g.normal(0,.5*photos.MM,(4,2));h,w=im.shape[:2]
    node.stdin.write(struct.pack("<II8fI",w,h,*near.ravel(),0)+cv2.cvtColor(im,cv2.COLOR_BGR2RGBA).tobytes());node.stdin.flush();return json.loads(node.stdout.readline())
def main():
    HOME.mkdir(exist_ok=True)
    groups={k:some(k,q,120) for k,q in FRAMES.items()};groups["Pokemon"]=pokemon(120)
    kinds=["plain","sleeve","foil","worn","glare","blurred"];jobs=[];about=[];r=random.Random(3)
    for g,cs in groups.items():
        for c in cs:
            try:f=scan(c,"png" if g!="Pokemon" else "large")
            except Exception as e:print("no",c["id"],e);continue
            for k in kinds:jobs.append((str(f),r.getrandbits(40),k));about.append((g,k,c))
    with mp.Pool() as p:got=p.map(work,jobs,chunksize=10)
    n=collections.Counter();shown=collections.Counter()
    for (g,k,c),a in zip(about,got):
        t=a["text"];num=re.sub(r"\D","",c["collector_number"]).lstrip("0");seen=[x.lstrip("0") for x in re.findall(r"\d+",t)]
        pair=re.findall(r"(\d{1,4}) ?/ ?(\d{1,4})",t);y=(c.get("released_at") or "")[:4]
        n[g,k,"n"]+=1;n[g,k,"number"]+=num in seen;n[g,k,"pair"]+=any(x[0].lstrip("0")==num for x in pair);n[g,k,"wrong pair"]+=bool(pair) and not any(x[0].lstrip("0")==num for x in pair)
        n[g,k,"set"]+=bool(re.search(r"\b"+re.escape(c["set"].upper())+r"\b",t));n[g,k,"year"]+=bool(y) and y in t;n[g,"ms"]+=a["ms"]
        if k in("plain","glare") and shown[g,k]<9:shown[g,k]+=1;print(g,k,c["set"],c["collector_number"],y,"|",repr(t[:150]))
    for g in groups:
        for k in kinds:m=n[g,k,"n"];print(f"{g:10} {k:8}",*(f"{x} {n[g,k,x]/max(1,m):.2f}" for x in("number","pair","wrong pair","set","year")))
        print(g,"ms each",n[g,"ms"]/max(1,sum(n[g,k,"n"] for k in kinds)))
if __name__=="__main__":main()
