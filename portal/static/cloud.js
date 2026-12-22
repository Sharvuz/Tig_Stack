(()=>{
const el=id=>document.getElementById('cloud'+id);
const dialog=el('Dialog'),form=el('Form'),button=el('Submit');
let machines=[], active=false, action='', target=null, timer, seq=0;
const messages={400:'Kiểm tra tên và cấu hình máy.',401:'Phiên hết hạn hoặc thông tin đăng nhập chưa đúng.',403:'Bạn chưa có quyền hoặc phiên Portal đã thay đổi.',409:'Tên bị trùng, trạng thái máy đã thay đổi hoặc ESXi từ chối thao tác.',422:'Kiểm tra VM Network và dung lượng còn trống trên TIG-VMFS-Data.',426:'Vui lòng mở Portal qua HTTPS.',502:'Không đọc được host. Kiểm tra ESXi và chứng chỉ.',504:'ESXi đang xử lý. Kiểm tra danh sách trước khi thử lại.'};
async function api(path,body){
 const r=await fetch('/api/cloud/'+path,body?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('input[name=csrf]').value},body:JSON.stringify(body)}:{cache:'no-store'});
 if(r.status===401 && path==='login'){
  const info=await r.json().catch(()=>({}));
  throw new Error(info.error==='invalid_login'?'ESXi từ chối đăng nhập. Kiểm tra tài khoản Host Client và trạng thái khóa trước khi thử lại.':'Không tạo được phiên ESXi.');
 }
 if(!r.ok)throw Object.assign(new Error(messages[r.status]||'Không thực hiện được yêu cầu.'),{status:r.status});
 return r.json();
}
function reset(){
 seq++;clearTimeout(timer);machines=[];active=false;
 el('List').hidden=true;el('Stats').replaceChildren();el('Rows').replaceChildren();
 el('State').textContent='Kết nối ESXi để xem tài nguyên và quản lý máy ảo.';
 el('Connect').textContent='Đăng nhập ESXi';
}
const unit=(x,u)=>x==null?'—':x+u;
function rows(){
 const body=el('Rows');body.replaceChildren();
 const q=el('Search').value.trim().toLowerCase();
 for(const m of machines.filter(x=>(x.name+' '+(x.ip||'')).toLowerCase().includes(q))){
  const tr=body.insertRow();
  const cell=t=>{const c=tr.insertCell();c.textContent=t;return c};
  function pair(a,b){const c=cell(a),s=document.createElement('small');s.textContent=b;c.append(s)}
  pair(m.name,m.ip||'Chưa có IP');
  cell(({poweredOn:'Đang chạy',poweredOff:'Đã tắt',suspended:'Tạm dừng'})[m.power]||m.power).className=m.power==='poweredOn'?'online':'';
  pair(unit(m.cpu,' MHz'),unit(m.cores,' vCPU'));
  pair(unit(m.memory,' MiB'),'Cấp '+unit(m.ram,' MiB'));
  cell(unit(m.disk,' GiB'));
  const tools=cell('');
  if(!m.managed){tools.textContent='Bảo vệ';continue}
  function actionButton(text,handler,danger=false){
   const b=document.createElement('button');b.className=danger?'danger':'light';b.textContent=text;b.onclick=handler;tools.append(b);
  }
  async function power(op){
   if(!confirm((op==='start'?'Bật ':'Yêu cầu tắt mềm ')+m.name+'?'))return;
   try{await api(op,{id:m.id,name:m.name});await refresh()}catch(e){el('Error').textContent=e.message}
  }
  if(m.power==='poweredOff'){
   actionButton('Bật',()=>power('start'));
   actionButton('Xóa',()=>openForm('delete',m),true);
  }else if(m.power==='poweredOn')actionButton('Tắt mềm',()=>power('shutdown'));
 }
 if(!body.children.length){const c=body.insertRow().insertCell();c.colSpan=6;c.textContent='Không tìm thấy máy ảo.'}
}
async function refresh(){
 const revision=++seq;clearTimeout(timer);
 try{
  const d=await api('inventory');if(seq!==revision)return;
  machines=d.machines;active=true;
  el('Error').textContent='';el('Connect').textContent='Ngắt phiên ESXi';
  el('State').textContent='192.168.1.54   ·   Cập nhật '+new Date().toLocaleTimeString('vi-VN')+'   ·   Mỗi 15 giây';
  el('Stats').replaceChildren();
  function stat(label,value){
    const div=document.createElement('div'),strong=document.createElement('strong');
    div.textContent=label;strong.textContent=value;div.append(strong);el('Stats').append(div);
  }
  stat('Máy đang chạy',machines.filter(m=>m.power==='poweredOn').length+' / '+machines.length);
  stat('CPU host',unit(d.cpu,'%'));stat('RAM host',unit(d.ram,'%'));
  for(const ds of d.stores)stat(ds.name,ds.free+' GiB trống / '+ds.total);
  rows();el('List').hidden=false;
 }catch(e){
  if(seq!==revision)return;
  if(e.status===401||e.status===403){reset();return}
  el('Error').textContent=e.message+' Dữ liệu có thể đã cũ.';
 }
 if(active)timer=setTimeout(refresh,15000);
}
function openForm(mode,m){
 action=mode;target=m;form.reset();el('Notice').textContent='';
 for(const key of ['Login','Create','Delete']){
  const box=el(key);box.hidden=key.toLowerCase()!==mode;
  box.querySelectorAll('input,select').forEach(x=>x.disabled=box.hidden);
 }
 el('Target').textContent=m?.name||'';
 el('Title').textContent=button.textContent=({login:'Đăng nhập ESXi',create:'Tạo máy ảo',delete:'Xóa máy ảo'})[mode];
 button.className=mode==='delete'?'danger':'';dialog.showModal();
}
el('Search').oninput=rows;
el('Add').onclick=()=>openForm('create');
el('Cancel').onclick=()=>dialog.close();
dialog.onclose=()=>form.reset();
dialog.oncancel=e=>{if(button.disabled)e.preventDefault()};
el('Connect').onclick=async()=>{
 if(!active)return openForm('login');
 try{await api('disconnect',{});reset()}catch(e){el('Error').textContent=e.message}
};
form.onsubmit=async e=>{
 e.preventDefault();
 let data=Object.fromEntries(new FormData(form));
 if(action==='delete'){
  if(data.confirm!==target.name){el('Notice').textContent='Tên xác nhận không khớp.';return}
  data={name:data.confirm,id:target.id};
 }
 if(action==='create')for(const k of ['cores','ram','size'])data[k]=Number(data[k]);
 button.disabled=el('Cancel').disabled=true;el('Notice').textContent='Đang kết nối ESXi…';
 try{
  await api(action,data);dialog.close();el('Search').value='';await refresh();
 }catch(err){el('Notice').textContent=err.message}
 finally{form.elements.password.value='';button.disabled=el('Cancel').disabled=false}
};
if(location.protocol==='https:')refresh();
else{el('Connect').disabled=true;el('State').textContent='Mở Portal qua HTTPS để quản lý ESXi.'}
})();
