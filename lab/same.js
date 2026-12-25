// stdin: [n refs] n*[w][h][rgba], then [w][h][8 floats][rgba]; out: [tiles][refs] floats alike, then (refs+1)*3 border
const E=require("../hoardstuff/static/edition.js"),fs=require("fs");
const take=(n)=>{const b=Buffer.allocUnsafe(n);let p=0;while(p<n){let k;try{k=fs.readSync(0,b,p,n-p)}catch(e){if(e.code==="EAGAIN"){Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,1);continue}throw e}if(!k)return null;p+=k}return b};
const put=(b)=>{let p=0;while(p<b.length){try{p+=fs.writeSync(1,b,p)}catch(e){if(e.code!=="EAGAIN")throw e}}};
const pic=()=>{const h=take(8),w=h.readUInt32LE(0),hi=h.readUInt32LE(4);return{width:w,height:hi,data:take(w*hi*4)}};
let refs=[];
for(;;){const b=take(4);if(!b)break;const n=b.readUInt32LE(0);
 if(n){refs=[];for(let i=0;i<n;i++){const p=pic(),c=[[0,0],[p.width,0],[p.width,p.height],[0,p.height]];refs.push([E.drawing(p,c),E.features(p,c).numbers.slice(0,3)])}continue}
 const c=take(32),near=[0,1,2,3].map(i=>[c.readFloatLE(8*i),c.readFloatLE(8*i+4)]);const p=pic();const t=Date.now();const at=E.sharpen(p,near).corners;const d=E.drawing(p,at);
 const out=[...refs.map(([r])=>E.alike(d,r)),...refs.map(([,f])=>f),E.features(p,at).numbers.slice(0,3),Float32Array.of(Date.now()-t)];
 for(const o of out)put(Buffer.from(o.buffer,o.byteOffset,o.byteLength));}
