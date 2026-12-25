"""Fakes phone photos of real card pictures and measures how often each kind of fingerprint finds the card."""
import json,random,struct,subprocess,sys
import numpy as np, cv2
from pathlib import Path
folder,js,pipe,N=Path(sys.argv[1]),sys.argv[2],sys.argv[3],int(sys.argv[4])
rng=random.Random(5);nr=np.random.default_rng(5)
meta=json.loads((folder/"meta.json").read_text()) # file -> [game,name]
files=[f for f in sorted(meta)]
def load(f):
    im=cv2.imread(str(folder/f));return im
def grid(im):
    g=cv2.resize(im,(32,32),interpolation=cv2.INTER_AREA).astype(np.float32)
    b,gr,r=g[...,0],g[...,1],g[...,2];l=.299*r+.587*gr+.114*b
    return np.stack([l,b-l,r-l])
def background(w,h):
    k=rng.random()
    base=np.array([rng.randint(15,235) for _ in range(3)],np.float32) if k<.6 else np.full(3,rng.randint(10,245),np.float32)
    im=np.ones((h,w,3),np.float32)*base
    n=cv2.resize(nr.normal(0,1,(max(2,h//rng.choice([2,6,40])),max(2,w//rng.choice([2,6,40])),1)).astype(np.float32),(w,h))
    return np.clip(im+n[...,None]*rng.choice([3,8,18]),0,255)
def photo(card):
    # canvas as the page makes it: card 200 px wide in the frame, room round it
    H=200/(63/88);m=.24*H;w,h=int(200+2*m),int(H+2*m)
    S=2
    bg=background(w*S,h*S)
    ch,cw=card.shape[:2]
    sc=rng.uniform(.88,1.06);ang=np.deg2rad(rng.uniform(-5,5));dx,dy=rng.uniform(-.05,.05)*H,rng.uniform(-.05,.05)*H
    pts=np.array([[-100,-H/2],[100,-H/2],[100,H/2],[-100,H/2]])*sc
    pts=pts*(1+np.array([[rng.uniform(-.03,.03) for _ in range(2)] for _ in range(4)]))
    R=np.array([[np.cos(ang),-np.sin(ang)],[np.sin(ang),np.cos(ang)]]);pts=(pts@R.T+[w/2+dx,h/2+dy])*S
    M=cv2.getPerspectiveTransform(np.float32([[0,0],[cw,0],[cw,ch],[0,ch]]),np.float32(pts))
    # rounded corners
    mask=np.zeros((ch,cw),np.uint8);r=int(cw*.045);cv2.rectangle(mask,(r,0),(cw-r,ch),255,-1);cv2.rectangle(mask,(0,r),(cw,ch-r),255,-1)
    for c in((r,r),(cw-r,r),(r,ch-r),(cw-r,ch-r)):cv2.circle(mask,c,r,255,-1)
    wm=cv2.warpPerspective(mask,M,(w*S,h*S)).astype(np.float32)/255
    sh=cv2.GaussianBlur(np.roll(wm,(6,6),(0,1)),(0,0),8);bg*=(1-.35*sh)[...,None]
    if rng.random()<.3: # a sleeve: a clear rim a little larger
        c=pts.mean(0);sl=(c+(pts-c)*np.array([1.045,1.035])).astype(np.int32);cv2.fillConvexPoly(o:=bg.copy(),sl,(200,200,200));bg=bg*.6+o*.4
    im=bg*(1-wm[...,None])+cv2.warpPerspective(card,M,(w*S,h*S)).astype(np.float32)*wm[...,None]
    yy,xx=np.mgrid[0:h*S,0:w*S].astype(np.float32);
    a=rng.uniform(0,6.28);ramp=((xx/w/S-.5)*np.cos(a)+(yy/h/S-.5)*np.sin(a))
    im*=(1+rng.uniform(0,.5)*ramp)[...,None]
    if rng.random()<.5: # glare
        gx,gy,s=rng.uniform(.2,.8)*w*S,rng.uniform(.2,.8)*h*S,rng.uniform(.05,.16)*w*S
        im+=(np.exp(-(((xx-gx)/s)**2+((yy-gy)/s/rng.uniform(.6,2.5))**2)/2)*rng.uniform(60,230))[...,None]
    im*=np.array([rng.uniform(.82,1.12) for _ in range(3)],np.float32)*rng.uniform(.6,1.15)
    im=cv2.GaussianBlur(np.clip(im,0,255),(0,0),rng.uniform(.8,3.2))
    im=cv2.resize(im,(w,h),interpolation=cv2.INTER_AREA)+nr.normal(0,rng.uniform(1,7),(h,w,3))
    im=np.clip(im,0,255).astype(np.uint8)
    im=cv2.imdecode(cv2.imencode(".jpg",im,[1,rng.randint(55,92)])[1],1)
    return im,(m,m,200.,H)
def dct(n):
    k=np.arange(n);return np.cos(np.pi*(2*k[None]+1)*k[:,None]/(2*n)).astype(np.float32)
D=dct(32)
def spec(g): return np.einsum("ui,...ij,vj->...uv",D,g,D)
def zig(a,b):
    return [(u,v) for u in range(a) for v in range(b) if (u,v)!=(0,0)]
def tri(n): # lowest n by u+v, card is taller than wide
    o=sorted(((u*.72*1.0+v,u,v) for u in range(32) for v in range(32) if u+v));return [(u,v) for _,u,v in o[:n]]
VAR={"L256tri":(tri(256),[],[]),"L128+C64":(tri(128),tri(64),tri(64)),"L160+C48":(tri(160),tri(48),tri(48)),"L192+C32":(tri(192),tri(32),tri(32)),"L96+C80":(tri(96),tri(80),tri(80)),"L64":(tri(64),[],[]),"L12x12+C":(zig(12,12),zig(7,8),zig(7,8))}
def bits(s,v):
    parts=[]
    for c,ix in enumerate(VAR[v]):
        if ix:
            u=np.array(ix);x=s[...,c,u[:,0],u[:,1]];parts.append(x>0)
    return np.packbits(np.concatenate(parts,-1),axis=-1)
cards={};idx=[]
for f in files:
    im=load(f)
    if im is None:continue
    idx.append(f);cards[f]=grid(im)
S=spec(np.stack([cards[f] for f in idx]))
games=np.array([meta[f][0] for f in idx]);names=np.array([meta[f][0]+meta[f][1] for f in idx])
print(len(idx),"cards in the index",{g:int((games==g).sum()) for g in set(games)},flush=True)
K=16
picks=rng.sample(range(len(idx)),N);buf=[]
for i in picks:
    im,fr=photo(load(idx[i]));h,w=im.shape[:2]
    buf.append(struct.pack("<II4f",w,h,*fr)+cv2.cvtColor(im,cv2.COLOR_BGR2RGBA).tobytes())
    if i in picks[:24]:cv2.imwrite(str(folder/f"_photo{picks.index(i)}.png"),im)
r=subprocess.run(["node",pipe,js,str(K)],input=b"".join(buf),stdout=subprocess.PIPE,check=True).stdout
o=np.frombuffer(r,np.float32).reshape(N,K,10+3072);sc=o[...,0];ed=o[...,1];Q=spec(o[...,10:].reshape(N,K,3,32,32))
pop=np.array([bin(i).count("1") for i in range(256)],np.uint8)
truth=np.array(picks)
for v in VAR:
    I=bits(S,v);q=bits(Q,v);dist=np.stack([pop[q[:,k,None]^I[None]].sum(-1,dtype=np.uint16) if N*len(I)<6e6 else np.stack([pop[x^I].sum(-1,dtype=np.uint16) for x in q[:,k]]) for k in range(K)],1)
    line=[]
    for k in(1,4,8,16):
        d=dist[:,:k].min(1);order=np.argsort(d,1,kind="stable")[:,:10]
        t1=(order[:,0]==truth).mean();n1=(names[order[:,0]]==names[truth]).mean();n5=(names[order[:,:5]]==names[truth][:,None]).any(1).mean();e10=(order==truth[:,None]).any(1).mean()
        line.append(f"k{k}: exact1 {t1:.3f} name1 {n1:.3f} name5 {n5:.3f} exact10 {e10:.3f}")
    d=dist[:,:8].min(1);own=d[np.arange(N),truth];oth=np.where(names[None]==names[truth][:,None],999,d).min(1)
    print(v,*line,sep="\n   ");print("    own pct10/50/90/97",np.percentile(own,[10,50,90,97]),"best other 0.1/1/10/50",np.percentile(oth,[.1,1,10,50]),flush=True)
    if v=="L192+C32":
        for g in set(games):
            m=games[truth]==g;ordr=np.argsort(d,1,kind="stable")[:,:10];print("   ",g,m.sum(),"name5",(names[ordr[m][:,:5]]==names[truth][m][:,None]).any(1).mean(),"exact10",(ordr[m]==truth[m][:,None]).any(1).mean())

    if v=="L128+C64":
        d=dist[:,:4].min(1);a=d.argmin(1);best=d.min(1);good=names[a]==names[truth];pic=d[np.arange(N),truth]
        for t in range(28,92,4):
            print(f"    within {t}: right {((best<=t)&good).mean():.3f} wrong {((best<=t)&~good).mean():.4f} own card {(pic<=t).mean():.3f}")
        for g in sorted(set(games)):
            m=games[truth]==g;o=np.argsort(d[m],1,kind="stable")[:,:10]
            print("   ",g,m.sum(),"name1",good[m].mean().round(3),"name10",(names[o]==names[truth][m][:,None]).any(1).mean().round(3),"exact10",(o==truth[m][:,None]).any(1).mean().round(3))
