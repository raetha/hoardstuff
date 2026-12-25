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
    m=part!="train";print("rows: true, columns: said",SETS)
    for i,s in enumerate(SETS):print(f"{s:5}",[int(((g==j)&(y==i)&m).sum()) for j in range(len(SETS))])
