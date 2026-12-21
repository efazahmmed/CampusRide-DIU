'use strict';
const $=id=>document.getElementById(id);
const days=['রবি','সোম','মঙ্গল','বুধ','বৃহস্পতি','শুক্র','শনি'];
const labels={student:'শিক্ষার্থী',driver:'ড্রাইভার',admin:'অ্যাডমিন'};
days.forEach((day,i)=>$('day').add(new Option(day+'বার',i)));
let state,mode='schedule',focusId,zoom=14,tracking,epoch=0,version=0;
const note=s=>$('msg').textContent=s;
const safe=fn=>async e=>{try{note('');await fn(e)}catch(err){note(err.message)}};
async function api(action,data={}){
  const response=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Ride':'1'},body:JSON.stringify(data),signal:AbortSignal.timeout(12000)});
  const result=await response.json();
  if(!response.ok){
    if(response.status===401 && action!=='login') signedOut();
    throw Error(result.error||'অনুমতি নেই');
  }
  return result;
}
function signedOut(){
  version++;epoch++;tracking=null;state=null;focusId=null;mode='schedule';
  for(const id of ['profile','home','admin','driver','mapPanel','halt','manage'])$(id).hidden=true;
  for(const id of ['tiles','cards','coords','who','gps','mapTitle','pin'])$(id).replaceChildren();
  for(const form of document.forms)form.reset();
  $('q').value='';$('day').value='';$('login').hidden=false;
}
async function refresh(){
  const v=++version;
  try{
    const data=await api('state');
    if(v!==version)return;
    state=data;
    $('home').hidden=$('profile').hidden=false;$('login').hidden=true;
    $('who').textContent=labels[data.role]+' · '+data.name;
    $('heading').textContent=({admin:'পরিবহন ব্যবস্থাপনা',student:'আপনার বাস খুঁজুন',driver:'আপনার ট্রিপ'})[data.role];
    $('today').textContent=new Date().toLocaleDateString('bn-BD',{timeZone:'Asia/Dhaka',dateStyle:'full'});
    $('driver').hidden=data.role!=='driver';$('manage').hidden=data.role!=='admin';
    $('sample').hidden=$('clear').hidden=!data.trips.some(t=>t.sample);
    $('total').textContent=data.trips.length+'টি সাপ্তাহিক সূচি';
    $('sync').textContent='সর্বশেষ আপডেট '+new Date().toLocaleTimeString('bn-BD',{timeZone:'Asia/Dhaka'})+' · প্রতি ৫ সেকেন্ডে আপডেট';
    render();
  }catch(err){
    if(v===version && state){
      state.live=[];render();$('sync').textContent='সংযোগ বিচ্ছিন্ন। সময়সূচি পুরোনো হতে পারে।';
    }
    throw err;
  }
}
function add(p,tag,text,cls=''){
  const node=document.createElement(tag);node.textContent=text;node.className=cls;p.append(node);return node;
}
function button(p,title,fn,cls=''){const b=add(p,'button',title,cls);b.onclick=safe(fn);return b}
function page(m){
  mode=m;$('day').value='';$('q').value='';render();
}
for(const key of ['schedule','live','manage'])$(key).onclick=()=>page(key);
$('q').oninput=$('day').onchange=()=>render();
function render(){
  if(!state)return;
  const {trips,role,live}=state;
  $('livecount').textContent=live.filter(l=>l.age<30).length+'টি লাইভ বাস';
  for(const key of ['schedule','live','manage'])$(key).className=mode===key?'on':'';
  $('admin').hidden=mode!=='manage'||role!=='admin';
  $('day').hidden=mode==='live';
  const list=$('cards');list.replaceChildren();
  const search=$('q').value.trim().toLowerCase();
  const results=trips.filter(t=>[t.bus,t.route,t.stops].join(' ').toLowerCase().includes(search)
    &&(mode==='live'?live.some(l=>l.id===t.id):t.days.includes($('day').value)));
  if(!results.length)add(list,'div',mode==='live'?'এই মুহূর্তে কোনো বাসের লোকেশন পাওয়া যাচ্ছে না।':'কোনো ট্রিপ মেলেনি।','card');
  if(!results.some(t=>t.id===focusId))focusId=results[0]?.id;
  const point=live.find(l=>l.id===focusId);
  $('mapPanel').hidden=mode!=='live'||!point;
  if(!$('mapPanel').hidden)draw(point,trips.find(t=>t.id===focusId));
  else $('tiles').replaceChildren();
  for(const t of results){
    const l=live.find(x=>x.id===t.id);
    const card=add(list,'article',''), time=add(card,'div',t.departure,'time');
    add(time,'small',t.days.length===7?'প্রতিদিন':[...t.days].map(i=>days[i]).join(', '));
    const center=add(card,'div','');
    add(center,'span',t.bus+(t.sample?' · নমুনা':''),'badge');
    add(center,'h3',t.route);
    add(center,'div',t.stops.split('|').join('  →  '),'muted');
    if(role==='admin')add(center,'small','ড্রাইভার · '+t.driver);
    const actions=add(card,'div','','row');
    if(l){
      add(center,'small',(l.age>=30?'পুরোনো তথ্য · ':'লাইভ · ')+l.age+' সেকেন্ড আগে');
      button(actions,'ম্যাপে দেখুন',()=>{focusId=t.id;mode='live';render();$('mapPanel').scrollIntoView({behavior:'smooth'})});
    }
    if(role==='driver'){
      if(l?.mine)button(actions,'ট্রিপ শেষ',()=>stop(t.id),'bad');
      else if(!tracking && !live.length)button(actions,'ট্রিপ শুরু',()=>start(t.id));
    }
    if(role==='admin' && mode==='manage'){
      if(l)button(actions,'ট্রিপ বন্ধ',async()=>{if(confirm('শেয়ার বন্ধ করবেন?')){await api('stop',{id:t.id});await refresh()}},'bad');
      else{
        button(actions,'সম্পাদনা',()=>{
          for(const el of $('edit').elements)if(el.name)el.value=t[el.name];
          $('editTitle').textContent='ট্রিপ সম্পাদনা';$('edit').scrollIntoView();
        },'alt');
        button(actions,'মুছুন',async()=>{if(confirm(t.bus+' মুছবেন?')){await api('delete',{id:t.id});await refresh()}},'bad');
      }
    }
  }
}
function draw(p,t){
  $('mapTitle').textContent=t.route;$('pin').textContent=t.bus;
  $('coords').textContent=p.lat.toFixed(5)+', '+p.lng.toFixed(5)+' · GPS ±'+Math.round(p.accuracy)+' মিটার · '+p.age+' সেকেন্ড আগে'+(p.age>=30?' · পুরোনো তথ্য':'');
  const width=$('map').clientWidth, n=2**zoom;
  const x=(p.lng+180)/360*n,y=(1-Math.asinh(Math.tan(Math.min(85,Math.max(-85,p.lat))*Math.PI/180))/Math.PI)/2*n;
  const tiles=$('tiles'),used=new Set();
  for(let i=Math.floor(x-width/512);i<=Math.floor(x+width/512);i++){
    for(let j=Math.floor(y-160/256);j<=Math.floor(y+160/256);j++){
      if(j<0||j>=n)continue;
      const key='tile-'+zoom+'-'+i+'-'+j;
      used.add(key);
      let img=$(key);
      if(!img){
        img=new Image();img.id=key;img.alt='';
        img.src='https://tile.openstreetmap.org/'+zoom+'/'+((i+n)%n)+'/'+j+'.png';
        tiles.append(img);
      }
      img.style.left=(width/2+(i-x)*256)+'px';img.style.top=(160+(j-y)*256)+'px';
    }
  }
  for(const img of [...tiles.children])if(!used.has(img.id))img.remove();
}
$('plus').onclick=()=>{zoom=Math.min(18,zoom+1);render()};
$('minus').onclick=()=>{zoom=Math.max(9,zoom-1);render()};
window.onresize=()=>{if(mode==='live')render()};
function clearEdit(){$('edit').reset();$('edit').elements.namedItem('id').value='';$('editTitle').textContent='নতুন ট্রিপ'}
$('cancel').onclick=clearEdit;
for(const [id,action] of [['signin','login'],['edit','save'],['user','user']]){
  $(id).onsubmit=safe(async e=>{
    e.preventDefault();
    await api(action,Object.fromEntries(new FormData($(id))));
    $(id).reset();
    if(id==='edit')clearEdit();
    await refresh();
    if(id!=='signin')note(id==='edit'?'সময়সূচি প্রকাশিত হয়েছে।':'অ্যাকাউন্ট তৈরি হয়েছে।');
  });
}
$('clear').onclick=safe(async()=>{if(confirm('সব নমুনা ট্রিপ মুছে ফেলবেন?')){await api('clear');clearEdit();await refresh()}});
$('import').onclick=safe(async()=>{
  const file=$('file').files[0];
  if(!file||file.size>230000)throw Error('CSV ফাইল বাছুন (২৩০ KB পর্যন্ত)।');
  const result=await api('import',{csv:await file.text()});
  await refresh();note(result.count+'টি ট্রিপ যোগ হয়েছে।');
});
async function stop(id){
  ++epoch;tracking=null;$('halt').hidden=true;
  $('gps').textContent='এই ফোন থেকে GPS পাঠানো বন্ধ হয়েছে।';
  render();await api('stop',{id});await refresh();
}
$('halt').onclick=safe(()=>stop(tracking.id));
$('logout').onclick=safe(async()=>{
  ++epoch;tracking=null;
  await api('logout');signedOut();
});
async function start(id){
  if(!window.isSecureContext||!navigator.geolocation)throw Error('GPS ব্যবহারের জন্য HTTPS ও লোকেশন অনুমতি লাগবে।');
  if(!confirm('এই ট্রিপের জন্য ফোনের GPS লোকেশন লগইন করা শিক্ষার্থী ও অ্যাডমিনের সঙ্গে শেয়ার করবেন?'))return;
  const run=++epoch;
  tracking={id};$('halt').hidden=false;render();
  async function tick(){
    if(run!==epoch)return;
    try{
      $('gps').textContent='GPS অবস্থান নেওয়া হচ্ছে…';
      const pos=await new Promise((ok,no)=>navigator.geolocation.getCurrentPosition(ok,no,{enableHighAccuracy:true,maximumAge:0,timeout:15000}));
      if(run!==epoch)return;
      const c=pos.coords;
      const first=!tracking.nonce;
      const res=await api(first?'start':'ping',{id,nonce:tracking.nonce,lat:c.latitude,lng:c.longitude,accuracy:c.accuracy,captured:pos.timestamp});
      if(run!==epoch){if(first)await api('stop',{id});return}
      if(first)tracking.nonce=res.nonce;
      $('gps').textContent='● লোকেশন শেয়ার হচ্ছে · GPS ±'+Math.round(c.accuracy)+' মিটার';
      if(first)await refresh();
      setTimeout(tick,8000);
    }catch(err){
      if(run!==epoch)return;
      try{await stop(id)}catch{}
      note('শেয়ার বন্ধ হয়েছে। '+err.message);
    }
  }
  await tick();
}
refresh().catch(e=>{if(e.message!=='Sign in required')note(e.message)});
setInterval(()=>{if(state)refresh().catch(()=>{})},5000);

