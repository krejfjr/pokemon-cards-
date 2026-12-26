/* Keeps Ninepocket on the phone, so it opens without internet.
   "app" holds the site itself, "cards" the pictures and details of the cards someone owns. */
"use strict";
const APP="np-app-1",CARDS="np-cards-1",HOME=new URL("./",self.location).href;
const FIRST=["./","manifest.webmanifest","icon-180.png","icon-512.png","lib/supabase-2.121.0.js","fonts/instrument-sans-latin-wght-normal.woff2","fonts/instrument-sans-latin-ext-wght-normal.woff2","names/dex.json?v=1","set-dates.json?v=3","ja-pics.json?v=1"];
const PICS=["https://assets.tcgdex.net","https://tcgplayer-cdn.tcgplayer.com"],DATA="https://api.tcgdex.net";
const any={ignoreVary:true};

self.addEventListener("install",e=>e.waitUntil((async()=>{
  const c=await caches.open(APP);await c.addAll(FIRST.map(u=>new Request(u,{cache:"no-cache"})));await self.skipWaiting();
})()));
self.addEventListener("activate",e=>e.waitUntil((async()=>{
  for(const k of await caches.keys())if(k.startsWith("np-")&&k!==APP&&k!==CARDS)await caches.delete(k);
  await self.clients.claim();
})()));

/* the newest answer from the internet; the saved one when that fails or takes too long */
async function newest(e,cache,key,req,ms,onlyKnown){
  const c=await caches.open(cache),old=await c.match(key,any);
  const net=fetch(req).then(async r=>{if(r.ok&&!r.redirected&&(old||!onlyKnown))await c.put(key,r.clone()).catch(()=>{});return r});
  if(!old)return net;
  e.waitUntil(net.catch(()=>{}));
  if(self.navigator.onLine===false)return old;
  let t;const late=new Promise(ok=>t=setTimeout(ok,ms,old));
  try{const r=await Promise.race([net,late]);return r.ok||r.status===404?r:old}catch{return old}finally{clearTimeout(t)}
}
/* files of the site: the saved one at once. Those without a version in their address are renewed behind it */
async function site(e,u){
  const c=await caches.open(APP),old=await c.match(e.request,any);
  const get=async()=>{const r=await fetch(e.request);
    if(r.ok){await c.put(e.request,r.clone()).catch(()=>{});for(const k of await c.keys()){const x=new URL(k.url);if(x.pathname===u.pathname&&x.search!==u.search)await c.delete(k)}}return r};
  if(!old)return get();
  if(!u.searchParams.has("v")&&!/\/(lib|fonts)\//.test(u.pathname))e.waitUntil(get().catch(()=>{}));
  return old;
}
async function picture(e){
  const old=await(await caches.open(CARDS)).match(e.request.url,any);if(!old)return fetch(e.request);
  if(old.type!=="opaque")return old;
  /* the shop doesn't let us see whether a saved picture is whole, so a fresh one is preferred */
  if(self.navigator.onLine===false)return old;return fetch(e.request).catch(()=>old);
}
self.addEventListener("fetch",e=>{
  const q=e.request,u=new URL(q.url);if(q.method!=="GET")return;
  if(u.origin===self.location.origin){
    if(!u.href.startsWith(HOME)||/\/(version\.json|sw\.js)$/.test(u.pathname))return;
    if(q.mode==="navigate"){if(u.origin+u.pathname===HOME||u.pathname.endsWith("/index.html"))e.respondWith(newest(e,APP,HOME,q,3000));return}
    if(!q.headers.has("range"))e.respondWith(site(e,u));
  }else if(PICS.includes(u.origin)){if(q.destination==="image")e.respondWith(picture(e))}
  else if(u.origin===DATA)e.respondWith(newest(e,CARDS,u.href,q,4000,true));
  else if(u.pathname.endsWith("/object/public/site/prices.json"))e.respondWith(newest(e,APP,u.origin+u.pathname,q,5000));
});

/* ---------- saving the cards someone owns ---------- */
async function save(c,url){
  const o={credentials:"omit",referrerPolicy:"no-referrer"};let r;
  try{r=await fetch(url,o)}catch{if(!PICS.includes(new URL(url).origin))throw 0;r=await fetch(url,{...o,mode:"no-cors"})}
  if(!r.ok&&r.type!=="opaque")throw 0;await c.put(url,r);
}
const JOB={
  /* which of these are not on the phone yet */
  async missing({urls}){const c=await caches.open(CARDS),have=new Set((await c.keys()).map(k=>k.url));return urls.filter(u=>!have.has(u))},
  async save({urls}){
    const c=await caches.open(CARDS),left=[...urls],bad=[];let full=false;
    const run=async()=>{for(let u;!full&&(u=left.shift());)try{await save(c,u)}catch(x){if(x?.name==="QuotaExceededError")full=true;bad.push(u)}};
    await Promise.all([run(),run(),run(),run(),run()]);return{bad,full};
  },
  /* cards that were removed leave the phone too */
  async only({urls}){const c=await caches.open(CARDS),want=new Set(urls);for(const k of await c.keys())if(!want.has(k.url))await c.delete(k)},
  async drop(){await caches.delete(CARDS)}
};
self.addEventListener("message",e=>{
  const p=e.ports[0],f=Object.hasOwn(JOB,e.data?.do)&&JOB[e.data.do];if(!f||!p)return;
  e.waitUntil(f(e.data).then(v=>p.postMessage({v}),()=>p.postMessage({bad:true})));
});
