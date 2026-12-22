(()=>{
const el=id=>document.getElementById(id);
const csrf=document.querySelector('input[name=csrf]').value;
const admin=!!el('labToggle');
let open=false,busy=false,seq=0,hideTimer;
function add(parent,tag,text){
 const n=document.createElement(tag);n.textContent=text;parent.append(n);return n;
}
function button(parent,text,fn){
 const b=add(parent,'button',text);b.className='light';b.onclick=fn;return b;
}
async function request(path,data){
 const r=await fetch('/api/'+path,data?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(data)}:{cache:'no-store'});
 if(!r.ok)throw Error(({400:'Tên máy cần bắt đầu bằng chữ, dùng 3–28 ký tự ASCII, số, _ hoặc -.',401:'Hãy đăng nhập lại, admin cần kết nối ESXi trước khi chia sẻ.',403:'Bạn không có quyền thực hiện thao tác này.',404:'Không tìm thấy tài khoản hoặc host.',409:'Kiểm tra hạn mức, trạng thái VM, VMware Tools và tác vụ đang chờ.',422:'Thiếu dung lượng hoặc mạng.',426:'Mở bằng HTTPS.',502:'ESXi chưa phản hồi.',503:'Phiên chia sẻ đã đóng.',504:'Kiểm tra ESXi trước khi thực hiện lại.'})[r.status]||'Yêu cầu không thành công.');
 return r.json();
}
async function send(path,data){
 if(busy)return;
 busy=true;seq++;el('spaceError').textContent='Đang xử lý…';
 try{
  const result=await request(path,data);el('spaceError').textContent='';
  if(result.code){
   el('pairCode').value=result.code;el('pairOutput').hidden=false;
   clearTimeout(hideTimer);hideTimer=setTimeout(hide,300000);
  }
  await refresh();
 }catch(e){el('spaceError').textContent=e.message}
 finally{busy=false}
}
function hide(){el('pairCode').value='';el('pairOutput').hidden=true}
el('hidePair').onclick=hide;
function select(own){
 el('teamTab').setAttribute('aria-pressed',!own);el('ownTab').setAttribute('aria-pressed',own);
 el('labView').hidden=own;el('ownView').hidden=!own;
}
el('teamTab').onclick=()=>select(false);el('ownTab').onclick=()=>select(true);
if(location.protocol!=='https:'){
 el('spaces').replaceChildren();add(el('spaces'),'p','Mở Portal qua HTTPS để quản lý máy ảo.');return;
}
if(admin){
 el('labToggle').onclick=()=>{
  if(open||confirm('Cho phép các tài khoản đã cấp quyền thao tác VM của họ trong thời hạn phiên ESXi hiện tại?'))send(open?'space/close':'space/open',{});
 };
 el('grantForm').onsubmit=e=>{e.preventDefault();send('space/grant',{username:e.target.elements.username.value})};
}
el('pairForm').onsubmit=e=>{e.preventDefault();send('space/pair',{label:e.target.elements.label.value})};
function render(parent,list,host,write){
 function act(action,m){
  let name=m?.name;
  if(action==='create'){
   name=prompt('Tên máy trống mới (1 vCPU, 1 GiB RAM, 8 GiB đĩa)');
   if(!name)return;
  }else if(action==='delete'){
   if(prompt('Xóa vĩnh viễn VM và ổ đĩa. Nhập đúng tên '+name)!==name)return;
  }else if(!confirm((action==='start'?'Bật ':'Yêu cầu tắt mềm ')+name+'?'))return;
  send(host?'space/job':'lab/'+action,{host,action,name,id:m?.id});
 }
 if(write&&(host||!list.length))button(parent,'＋ Tạo máy ảo',()=>act('create'));
 if(!list.length){add(parent,'p','Chưa có máy ảo.');return}
 const scroll=add(parent,'div','');scroll.className='scroll';
 const t=add(scroll,'table',''),r=t.insertRow();
 for(const h of ['Máy ảo','IP','Trạng thái','CPU (MHz)','RAM (MiB)','Đĩa (GiB)','Thao tác'])add(r,'th',h);
 for(const m of list){
  const row=t.insertRow();
  for(const value of [m.name,m.ip,({poweredOn:'Đang chạy',poweredOff:'Đã tắt',suspended:'Tạm dừng'})[m.power]||m.power,m.cpu,m.memory,m.disk])row.insertCell().textContent=value??'—';
  const actions=row.insertCell();
  if(!m.managed||!write){actions.textContent='Chỉ xem';continue}
  if(m.power==='poweredOff'){
   button(actions,'Bật',()=>act('start',m));button(actions,'Xóa',()=>act('delete',m)).className='danger';
  }else if(m.power==='poweredOn')button(actions,'Tắt mềm',()=>act('shutdown',m));
 }
}
async function refresh(){
 const n=++seq;
 try{
  const d=await request('space');if(seq!==n)return;
  open=d.expires*1000>Date.now();
  if(admin){
   el('labToggle').textContent=open?'Đóng phiên chia sẻ':'Mở phiên chia sẻ';
   const members=el('grantList');members.replaceChildren();
   for(const m of d.members){
    const line=add(members,'p',m.username+' · '+(m.name||'Chưa cấp máy')+' ');
    if(m.enabled)button(line,'Thu hồi quyền',()=>send('space/revoke',{username:m.username}));
    else add(line,'small','Đã thu hồi');
   }
  }
  const hosts=el('privateList');hosts.replaceChildren();
  for(const h of d.hosts){
   const box=add(hosts,'article',''),head=add(box,'div','');head.className='row';
   add(head,'h2',h.label+' · '+(h.online?'Online':h.paired?'Offline':'Chờ ghép'));
   button(head,'Ngắt ghép',()=>{if(confirm('Ngắt kết nối? Máy ảo được giữ lại nhưng quyền quản lý của kết nối này sẽ mất.'))send('space/unpair',{host:h.id})});
   const report=h.report;
   if(h.paired&&report.machines){
    add(box,'p',(h.online?'':'Lần cuối · ')+'CPU '+(report.cpu??'—')+'% · RAM '+(report.ram??'—')+'%');
    if(Array.isArray(report.stores))for(const ds of report.stores)add(box,'p',ds.name+' · Còn '+ds.free+' / '+ds.total+' GiB');
    add(box,'small',h.pending?'Chờ connector nhận yêu cầu':({sent:'Đã gửi, đợi kết quả',ok:'Đã hoàn tất',error:'Thất bại, xem terminal connector',expired:'Yêu cầu hết hạn'})[h.result]||'');
    render(box,report.machines,h.id,h.online&&report.write&&!h.pending&&h.result!=='sent');
   }
  }
  const lab=el('labMachines');lab.replaceChildren();
  el('labMessage').textContent=(!admin&&!d.enabled)?'Liên hệ admin để được cấp quyền sử dụng lab.':open?'Đang chia sẻ đến '+new Date(d.expires*1000).toLocaleTimeString('vi-VN'):'Admin chưa mở phiên chia sẻ.';
  if(d.enabled&&open){
   const v=await request('lab/list',{});if(seq===n)render(lab,v.machines,null,true);
  }
 }catch(e){if(seq===n)el('spaceError').textContent=e.message}
}
refresh();setInterval(()=>{if(!busy&&!document.hidden)refresh()},12000);
})();
