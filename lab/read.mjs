// [w][h][8 floats][rgba] -> a line of JSON: what is read in each part
import {createOCREngine} from "../hoardstuff/static/vendor/tesseract-wasm/lib.js";import fs from "fs";import {createRequire} from "module";
const E=createRequire(import.meta.url)("../hoardstuff/static/edition.js"),V=new URL("../hoardstuff/static/vendor/tesseract-wasm/",import.meta.url).pathname;
const e=await createOCREngine({wasmBinary:fs.readFileSync(V+"tesseract-core.wasm")});e.loadModel(fs.readFileSync(V+"eng.traineddata"));
const take=(n)=>{const b=Buffer.allocUnsafe(n);let p=0;while(p<n){let k;try{k=fs.readSync(0,b,p,n-p)}catch(x){if(x.code==="EAGAIN"){Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,1);continue}throw x}if(!k)return null;p+=k}return b};
const PARTS={name:[[4,3.5,52,9.5],20],name2:[[3,2.5,60,8.5],16],left:[[2.5,81.5,24,86.8],32],left2:[[2.5,81.5,15,86.8],40],num:[[2.5,82.4,15,84.9],36],set:[[2.5,84.2,15,86.6],36],right:[[36,82,61,86.8],28],code:[[36,61.5,60,65.8],28]};
const want=process.env.PARTS?process.env.PARTS.split(","):Object.keys(PARTS);
for(;;){const h=take(40);if(!h)break;const [w,hi]=[h.readUInt32LE(0),h.readUInt32LE(4)];const c=[0,1,2,3].map(i=>[h.readFloatLE(8+8*i),h.readFloatLE(12+8*i)]);const p={data:take(w*hi*4),width:w,height:hi},at=process.env.RAW?c:E.sharpen(p,c).corners,o={};
for(const k of want){const t=performance.now();e.loadImage(E.written(p,at,...PARTS[k]));o[k]=e.getText();o["ms_"+k]=Math.round(performance.now()-t)}fs.writeSync(1,JSON.stringify(o)+"\n")}
