// stdin: repeated [w u32][h u32][fl ft fw fh f32][rgba]; stdout: K * (score, edges, 3*1024 floats)
const C=require(process.argv[2]);const fs=require("fs");const K=+process.argv[3];
const b=fs.readFileSync(0);let p=0;const out=[];let t=0,n=0;
while(p<b.length){const w=b.readUInt32LE(p),h=b.readUInt32LE(p+4);const f=[0,1,2,3].map(i=>b.readFloatLE(p+8+4*i));p+=24;
const pic={data:b.subarray(p,p+w*h*4),width:w,height:h};p+=w*h*4;
const s=performance.now();const g=C.cornersIn(pic,{left:f[0],top:f[1],wide:f[2],high:f[3]});
for(let k=0;k<K;k++){const q=g[k];const a=new Float32Array(10+3072);a[0]=q.score;a[1]=q.edges;q.corners.flat().forEach((v,i)=>a[2+i]=v);C.gridsOf(pic,q.corners).forEach((x,i)=>a.set(x,10+1024*i));out.push(Buffer.from(a.buffer));}
t+=performance.now()-s;n++}
fs.writeSync(2,`${(t/n).toFixed(1)} ms each\n`);const o=Buffer.concat(out);let q=0;while(q<o.length)q+=fs.writeSync(1,o,q);
