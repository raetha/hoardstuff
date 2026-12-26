// What the page would get: a line of JSON for each photo. Refs: [n][ids json length][json] then pictures.
import {createOCREngine} from "../hoardstuff/static/vendor/tesseract-wasm/lib.js";import fs from "fs";import {createRequire} from "module";
const rq=createRequire(import.meta.url),E=rq("../hoardstuff/static/edition.js"),P=rq("../hoardstuff/static/small-print.js"),st=new URL("../hoardstuff/static/",import.meta.url).pathname;
const V=st+"vendor/tesseract-wasm/",e=await createOCREngine({wasmBinary:fs.readFileSync(V+"tesseract-core.wasm")});e.loadModel(fs.readFileSync(V+"eng.traineddata"));e.setVariable("tessedit_pageseg_mode","6");
const f=fs.readFileSync(st+"early-sets.bin"),net=E.unpack(f.buffer.slice(f.byteOffset,f.byteOffset+f.length));
const take=(n)=>{const b=Buffer.allocUnsafe(n);let p=0;while(p<n){let k;try{k=fs.readSync(0,b,p,n-p)}catch(x){if(x.code==="EAGAIN"){Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,1);continue}throw x}if(!k)return null;p+=k}return b};
const pic=()=>{const h=take(8),w=h.readUInt32LE(0),hi=h.readUInt32LE(4);return{width:w,height:hi,data:take(w*hi*4)}};
let refs=[];
for(;;){const b=take(4);if(!b)break;const n=b.readUInt32LE(0);
 if(n){const about=JSON.parse(take(take(4).readUInt32LE(0)));refs=about.map(a=>{const p=pic(),c=[[0,0],[p.width,0],[p.width,p.height],[0,p.height]];return{...a,pic:p,scan:E.drawing(p,c),no:E.numberOf(p,c)}});continue}
 const truth=take(4).readUInt32LE(0),c=take(32),near=[0,1,2,3].map(i=>[c.readFloatLE(8*i),c.readFloatLE(8*i+4)]);const p=pic(),t=Date.now();
 const see=at=>{const d=E.drawing(p,at);return refs.map(({id,set,scan})=>({id,set,alike:E.alike(d,scan)}))};
 const old=E.sharpen(p,near).corners,before=E.choose(see(old),E.features(p,old).numbers,net);
 const l=E.lineUp(p,near,refs[truth].pic),at=E.steady(p,l.corners),got=see(at),x=E.features(p,at).numbers;
 const texts=P.PARTS.map(([b,f])=>{e.loadImage(E.written(p,l.corners,b,f));return e.getText()}),left=P.narrow(texts,refs.map(({id,code,number,year})=>({id,set:code,number,year})));
 const no=E.numberOf(p,at,E.ROOM);
 fs.writeSync(1,JSON.stringify({before,lined:E.choose(got,x,net),"lined+read":E.choose(got,x,net,left),left,fits:l.fits,foil:P.foil(E.written(p,l.corners,P.LINE,P.FINE)),num:refs.map(r=>+E.alikeNumber(no,r.no).toFixed(4)),scores:got.map(g=>+E.scoreOf(g,got).toFixed(3)),ms:Date.now()-t})+"\n");}
