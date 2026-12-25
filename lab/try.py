# a quick try here, on drawn cards
import sys,cv2,numpy as np,time;sys.path.insert(0,"lab");import photos
g=np.random.default_rng(1);n=photos.Node("lab/pipe.js");t=0
for i in range(8):
    c=cv2.resize(cv2.imread(f"/root/lab/fk/{i}.png"),(672,936));im,p=photos.photo(c,2.6,g,"plain")
    s=time.time();at,x=n.look(im,p+g.normal(0,6,(4,2)));t+=time.time()-s
    print(len(x),np.abs(at-p).max().round(1),"px",np.isfinite(x).all(),x[:3].round(2));cv2.imwrite(f"/tmp/p{i}.jpg",im)
print(t/8)
