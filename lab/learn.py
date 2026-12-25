import base64,json
import numpy as np,torch
def main(X,y,part,off,SETS,KINDS):
    X=np.clip(np.nan_to_num(X),-5,5).astype(np.float32);tr=part=="train";mu,sd=X[tr].mean(0),X[tr].std(0)+.02;Z=torch.tensor((X-mu)/sd).clamp(-6,6);Y=torch.tensor(y)
    torch.manual_seed(1);net=torch.nn.Sequential(torch.nn.Dropout(.2),torch.nn.Linear(X.shape[1],48),torch.nn.ReLU(),torch.nn.Dropout(.3),torch.nn.Linear(48,len(SETS)))
    opt=torch.optim.AdamW(net.parameters(),2e-3,weight_decay=.05);idx=torch.tensor(np.where(tr)[0]);E=40
    sch=torch.optim.lr_scheduler.CosineAnnealingLR(opt,E)
    for e in range(E):
        net.train();p=idx[torch.randperm(len(idx))]
        for b in p.split(256):opt.zero_grad();torch.nn.functional.cross_entropy(net(Z[b]),Y[b],label_smoothing=.03).backward();opt.step()
        sch.step()
    net.eval();P=torch.softmax(net(Z),1).detach().numpy();g=P.argmax(1)
    print("trained on itself",(g==y)[tr].mean().round(3))
    for k in KINDS:
        m=part==k;top2=np.argsort(-P,1)[:,:2];s=P.max(1)
        print(f"{k:8} right {(g==y)[m].mean():.3f}  in two {(top2==y[:,None]).any(1)[m].mean():.3f}  sure(.9) {(s>.9)[m].mean():.3f} of those right {(g==y)[m&(s>.9)].mean():.3f}")
    base=np.zeros(0);m=part!="train";at=0
    for name,end in json.load(open("/tmp/groups.json")):# without one of the clues, and with only that one
        w=Z.clone();w[:,at:end]=0;o=torch.zeros_like(Z);o[:,at:end]=Z[:,at:end]
        print(f"without {name:8}",(net(w).argmax(1).numpy()==y)[m].mean().round(3),"  only that",(net(o).argmax(1).numpy()==y)[m].mean().round(3));at=end
    early=[i for i,s in enumerate(SETS) if s in("lea","leb","ced","2ed","3ed","sum","4ed","5ed")];Q=P[:,early]/P[:,early].sum(1,keepdims=True);e=np.isin(y,early)&m;ge=np.array(early)[Q.argmax(1)]
    print("among the first sets only: right",(ge==y)[e].mean().round(3),"sure",(Q.max(1)>.9)[e].mean().round(3),"of those",(ge==y)[e&(Q.max(1)>.9)].mean().round(4))
    # The weights in 8 bits, as the page gets them.
    st=net.state_dict();parts=[mu.astype(np.float16),(1/sd).astype(np.float16)];about={"sets":SETS,"inputs":X.shape[1],"hidden":48,"groups":json.load(open("/tmp/groups.json"))}
    A=st["1.weight"].numpy();sa=np.abs(A).max(1)/127;C=st["4.weight"].numpy();sc=np.abs(C).max(1)/127
    parts+=[np.round(A/sa[:,None]).astype(np.int8),sa.astype(np.float32),st["1.bias"].numpy(),np.round(C/sc[:,None]).astype(np.int8),sc.astype(np.float32),st["4.bias"].numpy()]
    h=np.maximum(0,(Z.numpy()@(parts[2]*sa[:,None]).T)+parts[4]);g8=(h@(parts[5]*sc[:,None]).T+parts[7]).argmax(1);print("in 8 bits",(g8==y)[m].mean().round(3))
    blob=json.dumps(about).encode()+b"\n"+b"".join(q.tobytes() for q in parts);b=base64.b64encode(blob).decode();print("NET",len(blob))
    for i in range(0,len(b),4000):print("NET:"+b[i:i+4000])
    print("rows: true, columns: said",SETS)
    for i,s in enumerate(SETS):print(f"{s:5}",[int(((g==j)&(y==i)&m).sum()) for j in range(len(SETS))])
