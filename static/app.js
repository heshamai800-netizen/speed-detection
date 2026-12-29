// Browser dashboard: camera settings, speed overlay, live status and operator controls.
const $ = s => document.querySelector(s);
let config={},points=[],calImage=null,toastTimer=null,live=false;
function notify(msg){const x=$('#toast');x.textContent=msg;x.classList.add('visible');clearTimeout(toastTimer);toastTimer=setTimeout(()=>x.classList.remove('visible'),3800)}
async function req(url, options={}){const r=await fetch(url,{cache:'no-store',...options});const d=await r.json();if(!r.ok)throw new Error(d.error||'Request failed');return d}
function payload(obj){return {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(obj)}}
function formatSpeed(kmh){if(kmh===null||kmh===undefined||!Number.isFinite(Number(kmh)))return null;const v=Math.max(0,Number(kmh));return v<1?{text:(v*1000).toFixed(1),unit:'m/h'}:{text:v.toFixed(2),unit:'km/h'};}
function updateInputs(c){config=c;$('#mbEnabled').checked=!!c.modbus_enabled;$('#mbPort').value=c.modbus_port||'';$('#mbBaud').value=String(c.modbus_baudrate||9600);$('#mbSlave').value=c.modbus_slave_id||1;$('#trackingMode').value=c.tracking_mode||'vehicles';$('#showBoxes').checked=c.show_boxes!==false;$('#quickBoxes').checked=c.show_boxes!==false;syncModes(c.tracking_mode||'vehicles');$('#motionArea').value=c.motion_min_area||180;$('#motionSensitivity').value=c.motion_sensitivity||3;$('#source').value=c.source_type;$('#usb').value=c.usb_index;$('#model').value=c.model;$('#confidence').value=c.confidence;$('#limit').value=c.limit_kmh;$('#width').value=c.width_m;$('#length').value=c.length_m;$('#imgsz').value=c.image_size;$('#save').checked=c.save_overspeed;$('#rtspConfigured').textContent=c.rtsp_configured?'RTSP address saved locally (credentials hidden in UI)':'';points=(c.points||[]).map(p=>[...p]);redraw()}
function cameraPayload(){let p={tracking_mode:$('#trackingMode').value,motion_min_area:Number($('#motionArea').value),motion_sensitivity:Number($('#motionSensitivity').value),source_type:$('#source').value,usb_index:Number($('#usb').value),model:$('#model').value,confidence:Number($('#confidence').value),limit_kmh:Number($('#limit').value),image_size:Number($('#imgsz').value),save_overspeed:$('#save').checked,show_boxes:$('#showBoxes').checked};if($('#rtsp').value.trim())p.rtsp_url=$('#rtsp').value.trim();return p}

function syncModes(mode){
  const all=mode==='universal';
  $('#quickAll').classList.toggle('active',all);$('#quickAll').setAttribute('aria-pressed',String(all));
  $('#quickVehicles').classList.toggle('active',!all);$('#quickVehicles').setAttribute('aria-pressed',String(!all));
  $('#modeDescription').textContent=all?'Motion tracking for hands, people, tools and other moving regions':'YOLO AI vehicle detection: car, truck, bus, bike and bicycle';
  $('#stageMode').textContent=all?'ALL MOVING OBJECTS':'VEHICLES ONLY';
}
async function quickMode(mode){
 try{if(config.tracking_mode===mode)return;
 const response=await req('/api/settings',payload({tracking_mode:mode}));updateInputs(response.settings);
 if(live){await req('/api/start',{method:'POST'});$('#stream').src='/video_feed?t='+Date.now();}
 notify((mode==='universal'?'All moving objects':'Vehicles only')+' mode enabled');
 }catch(e){notify('Mode switch failed: '+e.message)}
}
$('#quickAll').onclick=()=>quickMode('universal');
$('#quickVehicles').onclick=()=>quickMode('vehicles');
$('#quickBoxes').onchange=async()=>{try{const enabled=$('#quickBoxes').checked;const d=await req('/api/settings',payload({show_boxes:enabled}));config=d.settings;$('#showBoxes').checked=enabled;notify(enabled?'Detection boxes enabled':'Detection boxes hidden (tracking remains active)')}catch(e){notify(e.message);$('#quickBoxes').checked=config.show_boxes!==false}};
$('#showBoxes').onchange=()=>{$('#quickBoxes').checked=$('#showBoxes').checked};
// Fullscreen affects only the live camera surface, including its data cards.
async function toggleCameraFullscreen(){
 const stage=$('#cameraStage');
 try{if(document.fullscreenElement===stage){await document.exitFullscreen();}
 else if(!document.fullscreenElement){await stage.requestFullscreen();}
 else{await document.exitFullscreen();await stage.requestFullscreen();}}
 catch(e){notify('Fullscreen unavailable: '+e.message)}
}
$('#fullscreenToggle').onclick=toggleCameraFullscreen;
document.addEventListener('fullscreenchange',()=>{const on=document.fullscreenElement===$('#cameraStage');$('#fullscreenLabel').textContent=on?'Exit fullscreen':'Fullscreen';$('#fullscreenToggle').title=on?'Exit fullscreen (Esc)':'Enter fullscreen (F)';});
document.addEventListener('keydown',e=>{if((e.key==='f'||e.key==='F')&&!e.ctrlKey&&!e.altKey&&!e.metaKey&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)){e.preventDefault();toggleCameraFullscreen();}});


$('#saveSettings').onclick=async()=>{try{const previous=config.tracking_mode;const d=await req('/api/settings',payload(cameraPayload()));updateInputs(d.settings);if(previous!==d.settings.tracking_mode && live){await req('/api/start',{method:'POST'});notify('Mode changed and camera restarted.')}else notify('Settings saved. Restart camera if source or model changed.')}catch(e){notify(e.message)}};
$('#start').onclick=async()=>{try{await req('/api/start',{method:'POST'});$('#stream').src='/video_feed?t='+Date.now();$('#cameraCover').style.display='none';notify('Camera starting. AI model may download on first run.')}catch(e){notify(e.message)}};
$('#stop').onclick=async()=>{try{await req('/api/stop',{method:'POST'});$('#stream').removeAttribute('src');$('#cameraCover').style.display='flex';notify('Camera stopped')}catch(e){notify(e.message)}};
async function status(){try{const s=await req('/api/status');$('#state').textContent=s.status;$('#statusDot').className='dot'+(s.status==='Live'?' on':s.status.startsWith('Error')?' err':'');$('#count').textContent=s.count;const reading=s.vehicles.find(v=>v.speed!==null&&v.speed!==undefined)?s.highest_speed:null;const topSpeed=formatSpeed(reading);$('#speed').textContent=topSpeed?topSpeed.text:'—';$('#speedUnit').textContent=topSpeed?topSpeed.unit:'';$('#stageSpeed').textContent=topSpeed?topSpeed.text:'—';$('#stageSpeedUnit').textContent=topSpeed?topSpeed.unit:'';$('#stageSpeedHint').textContent=topSpeed?'Estimated physical speed':(s.calibrated?'Waiting for a stable tracked reading':'Set road calibration for m/h or km/h');// A PLC/HMI write to 40021 may update the limit while the dashboard stays open.
if(document.activeElement!==$('#limit') && s.configured && Number.isFinite(Number(s.configured.limit_kmh))){
  $('#limit').value=s.configured.limit_kmh;
  config.limit_kmh=s.configured.limit_kmh;
}
if(s.manual_test&&s.manual_test.active){const sim=formatSpeed(s.manual_test.speed_kmh);$('#speed').textContent=sim.text;$('#speedUnit').textContent=sim.unit+' TEST';$('#stageSpeed').textContent=sim.text;$('#stageSpeedUnit').textContent=sim.unit+' TEST';$('#stageSpeedHint').textContent='SIMULATED PLC TEST — NO CAMERA';}$('#stageCount').textContent=s.count;$('#stageFps').textContent=s.fps;$('#stageCalibration').textContent=s.calibrated?'✓ Calibration zone active':'⚠ Calibration required for physical speed';$('#overspeed').textContent=s.overspeed_count;$('#fps').textContent=s.fps;$('#liveError').textContent=s.error||'';$('#calibTag').textContent=s.calibrated?'✓ Calibrated zone visible on live camera':'⚠ Save a four-point ground zone for measured speed';if(s.running&&!live){$('#stream').src='/video_feed?t='+Date.now();$('#cameraCover').style.display='none'}if(!s.running&&live){$('#stream').removeAttribute('src');$('#cameraCover').style.display='flex'}live=s.running;const root=$('#activeVehicles');root.replaceChildren();if(!s.vehicles.length)root.innerHTML='<div class="empty">No objects currently tracked</div>';else s.vehicles.forEach(v=>{const el=document.createElement('div');el.className='vehicle-row';const left=document.createElement('div');const name=document.createElement('b');name.textContent=v.type+' #'+v.id;const sub=document.createElement('small');sub.textContent=v.overspeed?'OVERSPEED':(s.tracking_mode==='universal'?'Motion tracked':'Vehicle tracked');left.append(name,sub);const speed=document.createElement('strong');if(v.overspeed)speed.className='bad';const shown=formatSpeed(v.speed);speed.textContent=shown?shown.text+' '+shown.unit+(s.tracking_mode==='universal'?' (est)':''):'Calibrate / Measuring…';el.append(left,speed);root.append(el)})}catch(e){$('#state').textContent='Dashboard API unavailable'}}
async function events(){try{const data=await req('/api/events');const body=$('#historyRows');body.replaceChildren();if(!data.length){body.innerHTML='<tr><td colspan="6" class="empty">No recorded events</td></tr>';return;}data.forEach(ev=>{const row=document.createElement('tr');for(const v of [ev.time,ev.vehicle,ev.track_id,(formatSpeed(ev.speed_kmh)?formatSpeed(ev.speed_kmh).text+' '+formatSpeed(ev.speed_kmh).unit:'—'),ev.limit_kmh+' km/h']){const td=document.createElement('td');td.textContent=v;row.append(td)}const td=document.createElement('td');const a=document.createElement('a');a.href='/snapshots/'+encodeURIComponent(ev.snapshot);a.target='_blank';a.rel='noopener noreferrer';a.textContent='View photo';td.append(a);row.append(td);body.append(row)})}catch(e){}}
function redraw(){const canvas=$('#calCanvas'),ctx=canvas.getContext('2d');ctx.clearRect(0,0,canvas.width,canvas.height);if(calImage){canvas.width=calImage.naturalWidth;canvas.height=calImage.naturalHeight;ctx.drawImage(calImage,0,0)}else{canvas.width=720;canvas.height=405;ctx.fillStyle='#192a3a';ctx.fillRect(0,0,720,405)}ctx.lineWidth=Math.max(2,canvas.width/350);ctx.strokeStyle='#ffdd64';ctx.fillStyle='#ffe882';ctx.font=`bold ${Math.max(13,canvas.width/55)}px Arial`;if(points.length>1){ctx.beginPath();points.forEach(([x,y],i)=>i===0?ctx.moveTo(x*canvas.width,y*canvas.height):ctx.lineTo(x*canvas.width,y*canvas.height));if(points.length===4)ctx.closePath();ctx.stroke()}points.forEach(([x,y],i)=>{ctx.beginPath();ctx.arc(x*canvas.width,y*canvas.height,Math.max(6,canvas.width/120),0,Math.PI*2);ctx.fill();ctx.fillStyle='#172a40';ctx.fillText(['TL','TR','BR','BL'][i],x*canvas.width+11,y*canvas.height-10);ctx.fillStyle='#ffe882'})}
$('#calCanvas').onclick=e=>{if(!calImage){notify('Load camera snapshot first');return}if(points.length>=4){notify('Clear points to draw again');return}const r=e.currentTarget.getBoundingClientRect();points.push([Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))]);redraw();notify('Point '+points.length+'/4 recorded')};
$('#snapshot').onclick=async()=>{const img=new Image();img.onload=()=>{calImage=img;$('#calPrompt').style.display='none';redraw();notify('Click TL → TR → BR → BL')};img.onerror=()=>notify('Camera frame not available. Start camera and retry.');img.src='/api/raw.jpg?t='+Date.now()};
$('#resetPoints').onclick=()=>{points=[];redraw();notify('Calibration points cleared (save to apply)')};
$('#saveCalibration').onclick=async()=>{if(points.length!==4){notify('Select exactly four ground points first');return}try{const d=await req('/api/settings',payload({points,width_m:Number($('#width').value),length_m:Number($('#length').value)}));updateInputs(d.settings);notify('Calibration saved and active. Verify against known-speed reference.')}catch(e){notify(e.message)}};
(async()=>{try{updateInputs(await req('/api/settings'))}catch(e){notify('Cannot load server settings')}status();events();setInterval(status,1200);setInterval(events,4500)})();

// PLC / HMI communication setup. Serial port is Pi local, not browser's COM port.
async function refreshModbus(){
 try {const s=await req('/api/modbus/status');
 $('#modbusLive').textContent=s.connected?'RS485 CONNECTED':s.enabled?'WAITING FOR PORT':'DISABLED';
 $('#mbHeartbeat').value=String(s.heartbeat);
 $('#mbStatus').value=s.connected?('Online | reads '+s.reads+' | writes '+s.writes):s.last_error||'Disconnected';
 }catch(e){$('#mbStatus').value='Bridge status unavailable';}
}
$('#mbRefresh').onclick=refreshModbus;
$('#mbSave').onclick=async()=>{
 try{const d=await req('/api/settings',payload({modbus_enabled:$('#mbEnabled').checked,
 modbus_port:$('#mbPort').value.trim(),modbus_baudrate:Number($('#mbBaud').value),
 modbus_slave_id:Number($('#mbSlave').value)}));updateInputs(d.settings);notify('Modbus settings saved; connection restarts automatically');refreshModbus();}
 catch(e){notify('Modbus setup: '+e.message)}
};
setInterval(refreshModbus,2500);refreshModbus();
