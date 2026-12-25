// stdin: [w][h][8 floats corners][rgba] repeated; stdout for each: [n][8 floats corners][n floats]
const E=require("../hoardstuff/static/edition.js"),fs=require("fs");
const take=(n)=>{const b=Buffer.allocUnsafe(n);let p=0;while(p<n){let k;try{k=fs.readSync(0,b,p,n-p)}catch(e){if(e.code==="EAGAIN"){Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,1);continue}throw e}if(!k)return null;p+=k}return b};
const put=(b)=>{let p=0;while(p<b.length){try{p+=fs.writeSync(1,b,p)}catch(e){if(e.code!=="EAGAIN")throw e}}};
for(;;){const h=take(40);if(!h)break;const [w,hi]=[h.readUInt32LE(0),h.readUInt32LE(4)];const c=[0,1,2,3].map(i=>[h.readFloatLE(8+8*i),h.readFloatLE(12+8*i)]);
const pic={data:take(w*hi*4),width:w,height:hi};const s=E.sharpen(pic,c);const {numbers:f,groups}=E.features(pic,s.corners);if(!globalThis.said){globalThis.said=1;fs.writeFileSync("/tmp/groups.json",JSON.stringify(groups))}
const o=Buffer.alloc(36);o.writeUInt32LE(f.length,0);s.corners.flat().forEach((v,i)=>o.writeFloatLE(v,4+4*i));put(o);put(Buffer.from(f.buffer));}
