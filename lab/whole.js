// As same.js, but gives what the page would get: a line of JSON for each photo. Refs: [n][ids json length][json] then pictures.
const E=require("../hoardstuff/static/edition.js"),fs=require("fs");const f=fs.readFileSync(__dirname+"/../hoardstuff/static/early-sets.bin"),net=E.unpack(f.buffer.slice(f.byteOffset,f.byteOffset+f.length));
const take=(n)=>{const b=Buffer.allocUnsafe(n);let p=0;while(p<n){let k;try{k=fs.readSync(0,b,p,n-p)}catch(e){if(e.code==="EAGAIN"){Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,1);continue}throw e}if(!k)return null;p+=k}return b};
const pic=()=>{const h=take(8),w=h.readUInt32LE(0),hi=h.readUInt32LE(4);return{width:w,height:hi,data:take(w*hi*4)}};
let refs=[];
for(;;){const b=take(4);if(!b)break;const n=b.readUInt32LE(0);
 if(n){const about=JSON.parse(take(take(4).readUInt32LE(0)));refs=about.map(a=>{const p=pic();return{...a,scan:E.drawing(p,[[0,0],[p.width,0],[p.width,p.height],[0,p.height]])}});continue}
 const c=take(32),near=[0,1,2,3].map(i=>[c.readFloatLE(8*i),c.readFloatLE(8*i+4)]);const p=pic(),t=Date.now(),at=E.sharpen(p,near).corners,d=E.drawing(p,at),x=E.features(p,at).numbers;
 const got=refs.map(({id,set,scan})=>({id,set,alike:E.alike(d,scan)}));fs.writeSync(1,JSON.stringify({both:E.choose(got,x,net),scans:E.choose(got,x,null),sets:E.choose(got.map(g=>({...g,alike:g.alike.map(()=>1)})),x,net),ms:Date.now()-t})+"\n");}
