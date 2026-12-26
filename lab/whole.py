"""Everything together, as the page does it: which printing it names, on cards that nothing was learned from."""
import json,random,struct,subprocess,sys,collections,multiprocessing as mp
from pathlib import Path
import cv2,numpy as np
sys.path.insert(0,str(Path(__file__).parent));import photos,early,same
from early import HOME,scan,SETS
from same import KINDS,KEEP,get,raw
HERE=Path(__file__).parent;ALIKE={"cei":"ced","4bb":"fbb"}
def olds(many):
    f=HOME/f"whole-{many}.json"
    if f.exists():return json.loads(f.read_text())
    have={s:{c["name"]:c for c in early.cards("frame:2003 year<2012 is:hires rarity:u or frame:1997 year>=2000 is:hires rarity:u or frame:2015 year<2019 is:hires rarity:u" if s=="none" else f"set:{s}",s) if c.get("image_uris") and c["image_status"] in("highres_scan","lowres")} for s in SETS}
    names=sorted(set().union(*have.values()));random.Random(1).shuffle(names);test=[n for n in names[:len(names)//4] if any(n in have[s] for s in SETS[:-1])];r=random.Random(12);out=[]
    for n in test:
        s=r.choice([s for s in SETS[:-1] if n in have[s]]);t=have[s][n];al=get("https://api.scryfall.com/cards/search",q=f'!"{n}" game:paper',unique="prints").get("data",[]);me=[x for x in al if x["id"]==t["id"]]
        g=[{k:x.get(k) for k in KEEP} for x in al if me and x.get("image_uris") and x["image_status"] in("highres_scan","lowres") and x.get("illustration_id")==me[0].get("illustration_id")]
        if len(g)<2:continue
        g=[x for x in g if x["id"]!=t["id"]][:24]+[x for x in g if x["id"]==t["id"]];out.append({"cards":g,"truth":len(g)-1,"photo":g[-1]})
        if len(out)==many:break
    f.write_text(json.dumps(out));return out
node=None
def work(job):
    global node
    g,seed=job;node=node or subprocess.Popen(["node",str(HERE/"whole.js")],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    about=json.dumps([{"id":c["id"],"set":ALIKE.get(c["set"],c["set"])} for c in g["cards"]]).encode();node.stdin.write(struct.pack("<II",len(g["cards"]),len(about))+about+b"".join(raw(cv2.imread(str(scan(c,"normal")))) for c in g["cards"]))
    r=np.random.default_rng(seed);p=g["photo"];pk=p["id"].startswith("p-");src=cv2.imread(str(scan(p,"normal" if pk else "large")));got=[]
    for k in KINDS:
        s=g["cards"][g["truth"]]["set"];im,pts=photos.photo(src,{"lea":4.05,"ced":0,"cei":0}.get(s,2.6),r,k);near=pts+r.normal(0,.5*photos.MM,(4,2))
        node.stdin.write(struct.pack("<I8f",0,*near.ravel())+raw(im));node.stdin.flush();got.append(json.loads(node.stdout.readline()))
    return got
def main():
    gs=[("early",g) for g in olds(150)]
    for g in same.groups(200):gs.append(("other scan" if g["photo"]["id"]!=g["cards"][g["truth"]]["id"] else "newer",g))
    for g in same.pokemon(66):gs.append(("pokemon",g))
    ok=[]
    for w,g in gs:
        try:
            for c in g["cards"]:scan(c,"normal")
            scan(g["photo"],"normal" if w=="pokemon" else "large");ok.append((w,g))
        except Exception as e:print("no",e)
    with mp.Pool() as p:got=p.map(work,[(g,i) for i,(_,g) in enumerate(ok)],chunksize=2)
    print("ms",np.mean([x["ms"] for y in got for x in y]).round(),"printings",np.mean([len(g["cards"]) for _,g in ok]).round(1));res=collections.defaultdict(list);by=collections.Counter();bad=[]
    for (w,g),x in zip(ok,got):
        t=g["cards"][g["truth"]]["id"];name={c["id"]:c["set"]+" "+c["collector_number"] for c in g["cards"]}
        for k,a in zip(KINDS,x):
            for how in("both","scans","sets"):
                a_=a[how];n=a_["likeliest"];res[how,w,k].append((a_["order"][0]==t,t in a_["order"][:2],n==1,n==1 and a_["order"][0]==t,n==2,n==2 and t in a_["order"][:2]))
            a=a["both"];by[w,a["by"]]+=1
            if a["likeliest"] and t not in a["order"][:a["likeliest"]]:bad.append(f'{w} {k} {g["cards"][0]["name"]}: {name[t]}, said {[name[i] for i in a["order"][:a["likeliest"]]]} by {a["by"]}')
    for how in("both","scans","sets"):
        for w in("early","newer","other scan","pokemon"):
            if how=="sets" and w!="early":continue
            for k in KINDS+["all"]:
                a=np.array(sum((res[how,w,q] for q in KINDS),[]) if k=="all" else res[how,w,k]);m=a.sum(0)
                if how=="both" or k=="all":print(f"{how:6}{w:11}{k:8} first {m[0]/len(a):.3f} two {m[1]/len(a):.3f} | says one {m[2]/len(a):.2f} right {m[3]/max(1,m[2]):.3f} | says two {m[4]/len(a):.2f} right {m[5]/max(1,m[4]):.3f} n {len(a)}")
    print(by);print("\n".join(bad))
if __name__=="__main__":main()
