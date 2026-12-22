(()=>{
const el=id=>document.getElementById(id);
const csrf=document.querySelector('input[name=csrf]').value;
let busy=false,seq=0,hideTimer;
function add(parent,tag,text){
 const n=document.createElement(tag);n.textContent=text;parent.append(n);return n;
}
function button(parent,text,fn){
 const b=add(parent,'button',text);b.className='light';b.onclick=fn;return b;
}
async function request(path,data){
 const r=await fetch('/api/'+path,data?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(data)}:{cache:'no-store'});
 if(!r.ok)throw Error(({400:'Tên máy cần bắt đầu bằng chữ, dùng 3–48 ký tự ASCII, số, _ hoặc -.',401:'Hãy đăng nhập lại Portal.',403:'Bạn không có quyền thực hiện thao tác này.',404:'Không tìm thấy tài khoản hoặc host.',409:'Kiểm tra hạn mức, trạng thái VM, VMware Tools và tác vụ đang chờ.',422:'Thiếu dung lượng hoặc mạng.',426:'Mở bằng HTTPS.',502:'ESXi chưa phản hồi.',504:'Kiểm tra ESXi trước khi thực hiện lại.'})[r.status]||'Yêu cầu không thành công.');
 return r.json();
}
async function send(path,data){
 if(busy)return;
 busy=true;seq++;el('spaceError').textContent='Đang xử lý…';
 try{
  const result=await request(path,data);el('spaceError').textContent='';
  if(result.code){
   el('pairForm').hidden=true;el('pairCode').value=result.code;el('pairOutput').hidden=false;
   clearTimeout(hideTimer);hideTimer=setTimeout(hide,300000);
  }
  await refresh();
 }catch(e){el(el('pairBox').open?'pairError':'spaceError').textContent=e.message}
 finally{busy=false}
}
function hide(){
 clearTimeout(hideTimer);el('pairCode').value='';el('pairOutput').hidden=true;el('pairForm').hidden=false;
 el('pairError').textContent='';el('copyPair').textContent='Sao chép mã';
}
el('portalOrigin').value=location.origin;
el('newHost').onclick=()=>{hide();el('pairBox').showModal()};
el('hidePair').onclick=()=>el('pairBox').close();
el('pairBox').onclose=hide;
el('copyPair').onclick=async()=>{
 try{await navigator.clipboard.writeText(el('pairCode').value);el('copyPair').textContent='Đã chép'}
 catch{el('pairCode').select()}
};
el('guestCancel').onclick=()=>el('guestBox').close();
el('guestForm').onsubmit=e=>{
 e.preventDefault();
 const fields=Object.fromEntries(new FormData(e.target));
 for(const k of ['cores','ram','size'])fields[k]=Number(fields[k]);
 el('guestBox').close();send('space/job',{...fields,action:'create',host:e.target.dataset.host});
};
if(location.protocol!=='https:'){
 el('spaces').replaceChildren();add(el('spaces'),'p','Mở Portal qua HTTPS để quản lý máy ảo.');return;
}
el('pairForm').onsubmit=e=>{e.preventDefault();send('space/pair',{label:e.target.elements.label.value})};
function render(parent,list,host,write,label){
 function act(action,m){
  let name=m?.name;
  if(action==='create'){
   el('guestForm').reset();el('guestForm').dataset.host=host;
   el('guestTarget').textContent='Host · '+label;el('guestBox').showModal();return;
  }else if(action==='delete'){
   if(prompt('Xóa vĩnh viễn VM và ổ đĩa. Nhập đúng tên '+name)!==name)return;
  }else if(!confirm((action==='start'?'Bật ':'Yêu cầu tắt mềm ')+name+'?'))return;
  send('space/job',{host,action,name,id:m?.id});
 }
 if(write)button(parent,'＋ Tạo máy ảo',()=>act('create'));
 if(!list.length){add(parent,'p','Chưa có máy ảo.');return}
 const scroll=add(parent,'div','');scroll.className='scroll';
 const t=add(scroll,'table',''),r=t.insertRow();
 for(const h of ['Máy ảo','IP','Trạng thái','CPU (MHz)','RAM (MiB)','Đĩa (GiB)','Thao tác'])add(r,'th',h);
 for(const m of list){
  const row=t.insertRow();
  for(const value of [m.name,m.ip,({poweredOn:'Đang chạy',poweredOff:'Đã tắt',suspended:'Tạm dừng'})[m.power]||m.power,m.cpu,m.memory,m.disk])row.insertCell().textContent=value??'—';
  const actions=row.insertCell();
  if((!m.managed&&!m.powerAllowed)||!write){actions.textContent='Chỉ xem';continue}
  if(m.power==='poweredOff'){
   button(actions,'Bật',()=>act('start',m));if(m.managed)button(actions,'Xóa',()=>act('delete',m)).className='danger';
  }else if(m.power==='poweredOn')button(actions,'Tắt mềm',()=>act('shutdown',m));
 }
}
async function refresh(){
 const n=++seq;
 try{
  const d=await request('space');if(seq!==n)return;
  const hosts=el('privateList');hosts.replaceChildren();
  if(!d.hosts.length)add(hosts,'p','Kết nối host để xem tài nguyên và quản lý VM ngay tại đây. Mật khẩu ESXi chỉ nhập tại máy chạy connector.');
  for(const h of d.hosts){
   const box=add(hosts,'article',''),head=add(box,'div','');head.className='row';
   add(head,'h2',h.label+' · '+(h.online?'Online':h.paired?'Offline':'Chờ ghép'));
   button(head,'Ngắt ghép',()=>{if(confirm('Ngắt kết nối? Máy ảo được giữ lại nhưng quyền quản lý của kết nối này sẽ mất.'))send('space/unpair',{host:h.id})});
   const report=h.report;
   if(h.paired&&report.machines){
    add(box,'p',(h.online?'':'Lần cuối · ')+'CPU '+(report.cpu??'—')+'% · RAM '+(report.ram??'—')+'%');
    if(Array.isArray(report.stores))for(const ds of report.stores)add(box,'p',ds.name+' · Còn '+ds.free+' / '+ds.total+' GiB');
    add(box,'small',h.pending?'Chờ connector nhận yêu cầu':({sent:'Đã gửi, đợi kết quả',ok:'Đã hoàn tất',error:'Thất bại, xem terminal connector',expired:'Yêu cầu hết hạn'})[h.result]||'');
    render(box,report.machines,h.id,h.online&&report.write&&!h.pending&&h.result!=='sent',h.label);
   }
  }
 }catch(e){if(seq===n)el('spaceError').textContent=e.message}
}
refresh();setInterval(()=>{if(!busy&&!document.hidden)refresh()},12000);
})();
