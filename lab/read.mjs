// stdin: [w][h][8 floats corners][band 0|1][rgba]; stdout: a line of JSON with the text for each
import {createOCREngine} from "../hoardstuff/static/vendor/tesseract-wasm/lib.js";
import fs from "fs";import {createRequire} from "module";const E=createRequire(import.meta.url)("../hoardstuff/static/edition.js");
const V=new URL("../hoardstuff/static/vendor/tesseract-wasm/",import.meta.url);
const e=await createOCREngine({wasmBinary:fs.readFileSync(new URL("tesseract-core.wasm",V))});e.loadModel(fs.readFileSync(new URL("eng.traineddata",V)));e.setVariable("tessedit_pageseg_mode",process.argv[2]||"6");
const take=(n)=>{const b=Buffer.allocUnsafe(n);let p=0;while(p<n){let k;try{k=fs.readSync(0,b,p,n-p)}catch(x){if(x.code==="EAGAIN"){Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,1);continue}throw x}if(!k)return null;p+=k}return b};
for(;;){const h=take(44);if(!h)break;const [w,hi]=[h.readUInt32LE(0),h.readUInt32LE(4)];const c=[0,1,2,3].map(i=>[h.readFloatLE(8+8*i),h.readFloatLE(12+8*i)]);
const pic={data:take(w*hi*4),width:w,height:hi};const s=E.sharpen(pic,c);const t0=performance.now();const im=E.strip(pic,s.corners,h.readUInt32LE(40)?"code":"bottom");e.loadImage(im);const text=e.getText();
if(process.argv[3])fs.writeFileSync(process.argv[3],JSON.stringify([im.width,im.height,Buffer.from(im.data).toString("base64")]));
fs.writeSync(1,JSON.stringify({text,ms:Math.round(performance.now()-t0)})+"\n");}
