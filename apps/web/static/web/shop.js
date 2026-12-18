const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const csrf=()=>document.querySelector("meta[name=csrf-token]").content;
function toast(t,bad){const e=$("#toast");e.textContent=t;e.classList.toggle("bad",!!bad);e.hidden=false;clearTimeout(toast.t);toast.t=setTimeout(()=>e.hidden=true,3500)}
async function api(url,method,body,extra){const r=await fetch(url,{method,credentials:"same-origin",headers:Object.assign({"Content-Type":"application/json","X-CSRFToken":csrf()},extra||{}),body:body?JSON.stringify(body):undefined});let d={};try{d=await r.json()}catch(e){}
 if(!r.ok){let m=d.detail||"";if(!m)for(const k in d){const v=d[k];m=(Array.isArray(v)?v[0]:v)+"";break}throw new Error(m||"Something went wrong")}return d}
const box=$("#items"),max=+box.dataset.max||10;
box.addEventListener("click",async e=>{const t=e.target,item=t.closest(".item");if(!item)return;
 if(t.dataset.d){const s=item.querySelector(".qty span");s.textContent=Math.min(max,Math.max(1,+s.textContent+ +t.dataset.d));return}
 if(t.classList.contains("buy")&&t.tagName==="BUTTON"&&!t.disabled){const q=+item.querySelector(".qty span").textContent;t.disabled=true;
  try{await api(box.dataset.orders,"POST",{item_id:+item.dataset.id,quantity:q},{"Idempotency-Key":crypto.randomUUID()});toast("Ordered "+q+" × "+item.dataset.name)}
  catch(err){toast(err.message,true)}finally{t.disabled=false}}});
