"""Ways of turning how alike the tiles are into a choice."""
import numpy as np,collections
KINDS=["plain","sleeve","foil","worn","glare","blurred"];COLS,ROWS=(504-32)//12+1,(704-32)//12+1
def ways(A,B):
    A=A.astype(float);d=A-A.mean(0);b=np.abs(B[:-1]-B[-1]).sum(1);n=len(A)
    top=np.partition(A,-2,0)[-1] if n>1 else A[0];gap=top-A
    out={"mean":d.mean(1)*A.shape[1]/20,"square":-(gap**2).sum(1)*3,"cube":-(gap**3).sum(1)*6,"over .1":-np.clip(gap-.1,0,None).sum(1)*3,"over .2":-np.clip(gap-.2,0,None).sum(1)*6,"border":-4*b}
    out["over .1 and border"]=out["over .1"]-4*b;out["square and border"]=out["square"]-4*b
    return out
def main(gs,got):
    s=collections.defaultdict(list);bad=[]
    for g,x in zip(gs,got):
        t=g["truth"];pk=g["cards"][0]["id"].startswith("p-");src="pokemon" if pk else "other scan" if g["photo"]["id"]!=g["cards"][t]["id"] else "same scan"
        for k,(A,B,_) in zip(KINDS,x):
            for w,e in ways(A,B).items():
                r=int((e>e[t]).sum());p=np.exp(e-e.max());p/=p.sum();s[w,src,k].append((r==0,r<2,p.max(),p[t],len(e)));
                if w=="over .1 and border" and k=="plain" and r:c=g["cards"];bad.append(f'{src} {c[t]["name"]}: {c[t]["set"]} {c[t]["collector_number"]} taken for {c[int(e.argmax())]["set"]} {c[int(e.argmax())]["collector_number"]} of {len(c)}')
    for w in dict.fromkeys(k[0] for k in s):
        for src in("same scan","other scan","pokemon"):
            print(f"{w:20}{src:11}",*(f'{k} {np.mean([a[0] for a in s[w,src,k]]):.2f}/{np.mean([a[1] for a in s[w,src,k]]):.2f}' for k in KINDS if s[w,src,k]),"n",len(s[w,src,"plain"]),"by chance",np.mean([1/a[4] for a in s[w,src,"plain"]] or [0]).round(2))
    print("\n".join(bad))
