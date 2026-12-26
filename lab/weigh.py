"""Ways of turning how alike the tiles are into a choice."""
import numpy as np,collections,json
from pathlib import Path
KINDS=["plain","sleeve","foil","worn","glare","blurred"];COLS,ROWS=(504-32)//12+1,(704-32)//12+1
yy,xx=np.mgrid[0:ROWS,0:COLS];X=((4+xx*12+12)/8).ravel();Y=((4+yy*12+12)/8).ravel()
edge=(X<3)|(X>60)|(Y<3)|(Y>85.5)
Z={"border":edge,"sign":~edge&(X>49)&(Y>45)&(Y<55),"print":~edge&(Y>79.5),"name":~edge&(Y<10)}
Z["text"]=~edge&(Y>=54)&(Y<=79.5)&~Z["sign"];Z["type"]=~edge&(Y>45)&(Y<54)&~Z["sign"];Z["art"]=~edge&(Y>=10)&(Y<=45);N=list(Z)
LANG=("name","text","type")
def feats(A,cut,power=1):
    A=A.astype(float);gap=np.clip(A.max(0)-A-cut,0,None)**power;return np.stack([gap[:,Z[z]].sum(1) for z in N],1)
def fit(D,use,rounds=400):
    w=np.full(len(N),1.);m=np.array([z in use for z in N])
    for i in range(rounds):
        g=np.zeros(len(N))
        for F,t in D:
            e=-(F*m)@np.exp(w);p=np.exp(e-e.max());p/=p.sum();g+=(-(F*m)[t]+p@(F*m))*np.exp(w)
        w+=.3*np.clip(g/len(D)-.02*(w-1),-1,1)
    return np.exp(w)*m
def main(gs,got):
    src=lambda g:"pokemon" if g["cards"][0]["id"].startswith("p-") else "other scan" if g["photo"]["id"]!=g["cards"][g["truth"]]["id"] else "same scan"
    G=np.arange(len(gs))%4
    for cut,power in((.1,1),(.2,1),(.3,1),(0,2),(0,3)):
        F=[[feats(A,cut,power) for A,_,_ in x] for x in got]
        for z in N:
            i=N.index(z);print(cut,power,"only",z,*(f'{s} {np.mean([(-f[:,i]).argmax()==g["truth"] and np.ptp(f[:,i])>0 for g,x in zip(gs,F) if src(g)==s for f in x]):.2f}' for s in("same scan","other scan","pokemon")))
        for use in(N,[z for z in N if z not in LANG]):
            res=collections.defaultdict(list);bad=[]
            for k in range(4):
                tr=[(f,g["truth"]) for g,x,h in zip(gs,F,G) if h!=k for f in x if src(g)!="other scan" or use is not N];w=fit(tr,use)
                for g,x,h in zip(gs,F,G):
                    if h!=k:continue
                    for kind,f in zip(KINDS,x):
                        e=-f@w;p=np.exp(e-e.max());p/=p.sum();o=np.argsort(-p,kind="stable");t=g["truth"];one=p[o[0]]>.9;two=not one and p[o[:2]].sum()>.9;res[src(g),kind].append((o[0]==t,t in o[:2],one,one and o[0]==t,two,two and t in o[:2]))
                        if o[0]!=t and kind=="plain":bad.append(f'{src(g)} {g["cards"][t]["name"]}: {g["cards"][t]["set"]} for {g["cards"][o[0]]["set"]} {p[o[0]]:.2f}')
            print("cut",cut,"power",power,"use",use,"w",w.round(2))
            for s in("same scan","other scan","pokemon"):
                for kind in KINDS+["all"]:
                    if not res[s,"plain"]:continue
                    a=np.array(sum((res[s,q] for q in KINDS),[]) if kind=="all" else res[s,kind]);m=a.sum(0)
                    if len(res[s,"plain"]) and (kind=="all" or cut==.2):print(f"  {s:11}{kind:8} first {m[0]/len(a):.3f} two {m[1]/len(a):.3f} | says one {m[2]/len(a):.2f} right {m[3]/max(1,m[2]):.3f} | says two {m[4]/len(a):.2f} right {m[5]/max(1,m[4]):.3f}")
            if cut==.2:print("\n".join(bad))
if __name__=="__main__":
    H=Path.home()/"scans";gs=json.loads((H/"same.json").read_text());z=np.load(H/"same.npz");A,B=z["A"],z["B"];got=[];a=b=0;T=COLS*ROWS
    for g in gs:
        n=len(g["cards"]);x=[]
        for _ in KINDS:x.append((A[a:a+n*T].reshape(n,T),B[b:b+3*n+3].reshape(n+1,3),0));a+=n*T;b+=3*n+3
        got.append(x)
    main(gs,got)
