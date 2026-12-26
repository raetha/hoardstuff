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

import re
def twins(many):
    """Newer cards that are in one set more than once with the same picture, so only the number tells."""
    f=HOME/f"twins-{many}.json"
    if f.exists():return json.loads(f.read_text())
    out=[];r=random.Random(21);seen=set()
    while len(out)<many:
        c=get("https://api.scryfall.com/cards/random",q="year>=2019 frame:2015 (is:foil or is:nonfoil) game:paper lang:en -is:token is:hires -type:basic (is:showcase or is:borderless or is:extendedart or set_type:commander or is:surgefoil)")
        if not c.get("image_uris") or c["name"] in seen:continue
        seen.add(c["name"]);al=get("https://api.scryfall.com/cards/search",q=f'!"{c["name"]}" game:paper',unique="prints").get("data",[]);by=collections.defaultdict(list)
        for x in al:
            if x.get("image_uris") and x["image_status"]=="highres_scan":by[x.get("illustration_id"),x["set"],str(x.get("frame_effects")),x["border_color"]].append({k:x.get(k) for k in KEEP})
        g=max(by.values(),key=len,default=[])
        if len(g)<2:continue
        t=r.randrange(len(g));out.append({"cards":g,"truth":t,"photo":g[t]})
    f.write_text(json.dumps(out));return out
node=None
def work(job):
    global node
    g,seed=job;node=node or subprocess.Popen(["node",str(HERE/"whole.mjs")],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    about=json.dumps([{"id":c["id"],"set":ALIKE.get(c["set"],c["set"]),"code":c["set"],"number":c["collector_number"],"year":int((c.get("released_at") or "0")[:4])} for c in g["cards"]]).encode();node.stdin.write(struct.pack("<II",len(g["cards"]),len(about))+about+b"".join(raw(cv2.imread(str(scan(c,"normal")))) for c in g["cards"]))
    r=np.random.default_rng(seed);p=g["photo"];pk=p["id"].startswith("p-");src=cv2.imread(str(scan(p,"normal" if pk else "png")));got=[]
    for k in KINDS:
        s=g["cards"][g["truth"]]["set"];im,pts=photos.photo(src,{"lea":4.05,"ced":0,"cei":0}.get(s,2.6),r,k);near=pts+r.normal(0,.5*photos.MM,(4,2))
        node.stdin.write(struct.pack("<II8f",0,g["truth"],*near.ravel())+raw(im));node.stdin.flush();got.append(json.loads(node.stdout.readline()))
    return got
def main():
    gs=[("early",g) for g in olds(150)[:25]]
    for g in same.groups(200):gs.append(("other scan" if g["photo"]["id"]!=g["cards"][g["truth"]]["id"] else "newer",g))
    for g in twins(100):gs.append(("twins",g))
    ok=[]
    for w,g in gs:
        try:
            for c in g["cards"]:scan(c,"normal")
            scan(g["photo"],"png");ok.append((w,g))
        except Exception as e:print("no",e)
    with mp.Pool() as p:got=p.map(work,[(g,i) for i,(_,g) in enumerate(ok)],chunksize=2)
    print("ms",np.mean([x["ms"] for y in got for x in y]).round());res=collections.defaultdict(list);bad=collections.defaultdict(list);star=collections.Counter();rows=[]
    for (w,g),x in zip(ok,got):
        t=g["cards"][g["truth"]]["id"];name={c["id"]:c["set"]+" "+c["collector_number"] for c in g["cards"]}
        for k,a in zip(KINDS,x):
            star[k,"/".join(g["photo"]["finishes"]) if g["photo"]["released_at"]>"2014-07-18" else "old",str(a["foil"])]+=1
            rows.append({"w":w,"k":k,"truth":g["truth"],"scores":a["scores"],"num":a["num"],"left":a["left"],"ids":[c["id"] for c in g["cards"]],"sets":[c["set"] for c in g["cards"]],"nos":[c["collector_number"] for c in g["cards"]]})
            for how in("before","lined","lined+read"):
                a_=a[how];n=a_["likeliest"];res[how,w,k].append((a_["order"][0]==t,t in a_["order"][:2],n==1,n==1 and a_["order"][0]==t,n==2,n==2 and t in a_["order"][:2],n>0 and t not in a_["order"][:n]))
                if n and t not in a_["order"][:n]:bad[how].append(f'{w} {k} {g["cards"][0]["name"]}: {name[t]}, said {[name[i] for i in a_["order"][:n]]} by {a_["by"]}')
            l=a["left"]
            if l:res["read",w,l["by"]].append(t in l["kept"])
    for w in("early","newer","other scan","twins"):
        for how in("before","lined","lined+read"):
            for k in KINDS+["all"]:
                a=np.array(sum((res[how,w,q] for q in KINDS),[]) if k=="all" else res[how,w,k]);m=a.sum(0)
                if how!="before" or k=="all":print(f"{how:11}{w:11}{k:8} first {m[0]/len(a):.3f} two {m[1]/len(a):.3f} | says one {m[2]/len(a):.2f} right {m[3]/max(1,m[2]):.3f} | says two {m[4]/len(a):.2f} right {m[5]/max(1,m[4]):.3f} | wrong {m[6]/len(a):.3f} n {len(a)}")
        for b in("number","code","year"):
            a=res["read",w,b];print("   read by",b,len(a),"right",round(np.mean(a),3) if a else "")
    print("STAR");[print(*k,n) for k,n in sorted(star.items())]
    print("NOT LINED",collections.Counter((w,k) for (w,g),x in zip(ok,got) for k,a in zip(KINDS,x) if not a["fits"]))
    print("BAD");print("\n".join(bad["lined+read"]))
    print("ROWS");[print("R",json.dumps(r,separators=(",",":"))) for r in rows if r["w"] in("twins","newer")]
if __name__=="__main__":main()
