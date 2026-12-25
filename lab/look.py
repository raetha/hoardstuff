"""A first look at the scans: how large, how the corners are cut, and what the frame and the small print look like."""
import base64,json,time,requests,cv2,numpy as np
S=requests.Session();S.headers={"User-Agent":"HoardStuff card pictures (+https://github.com/raetha/hoardstuff)","Accept":"*/*"}
def cards(code):
    out=[];url=f"https://api.scryfall.com/cards/search?q=set:{code}&unique=prints&order=set"
    while url:
        a=S.get(url,timeout=60);time.sleep(.6)
        if a.status_code!=200:print(code,a.status_code);break
        a=a.json();out+=a["data"];url=a.get("next_page")
    return out
want=("Lightning Bolt","Serra Angel","Mountain")
rows=[]
for code in ("lea","leb","ced","cei","2ed","3ed","sum","4ed","5ed","fbb","4bb"):
    c=cards(code);print(code,len(c),{x.get("image_status") for x in c},{x["lang"] for x in c},{x.get("border_color") for x in c})
    line=[]
    for name in want[:2]:
        one=next((x for x in c if x["name"]==name),None)
        if not one:continue
        for kind in ("png","large"):
            b=S.get(one["image_uris"][kind],timeout=60).content
            im=cv2.imdecode(np.frombuffer(b,np.uint8),cv2.IMREAD_UNCHANGED);h,w=im.shape[:2]
            a=im[...,3] if im.shape[2]==4 else None
            # where the corner begins along each row, and the light along the diagonal
            cut=[int(np.argmax(a[y]>128)) for y in range(0,70,6)] if a is not None else None
            d=im[...,:3].mean(-1);dia=[int(d[i,i]) for i in range(0,60,5)]
            print(" ",code,name,kind,len(b)//1000,"KB",im.shape,cut,dia)
            if kind=="png":
                g=im[...,:3].copy();
                if a is not None:g[a<128]=(255,0,255)
                line+=[cv2.resize(g[:130,:130],(130,130)),cv2.resize(g[h-130:h,60:460],(400,130))]
                line.append(g[int(h*.3):int(h*.3)+130,:130])
    if line:rows.append(np.hstack(line+[np.zeros((130,1320-sum(x.shape[1] for x in line),3),np.uint8)]))
m=cv2.resize(np.vstack(rows),None,fx=.75,fy=.75,interpolation=cv2.INTER_AREA)
e=base64.b64encode(cv2.imencode(".jpg",m,[1,72])[1]).decode()
for i in range(0,len(e),4000):print("IMG",e[i:i+4000])
