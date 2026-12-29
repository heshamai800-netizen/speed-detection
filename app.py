"""HESHAM AI Vehicle Speed Monitor - localhost-only Flask service."""
import csv
import io
import json
import os
import shutil
import logging
import socket
import base64
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import cv2
import numpy as np
from flask import Flask, Response, jsonify, render_template, request, send_from_directory
from werkzeug.exceptions import BadRequest
from speed_math import SpeedTracker, make_homography, ground_xy
from motion_tracking import MotionTracker
from speed_display import speed_label, display_speed
from modbus_bridge import Bridge

# The source tree is also the web application's base directory.  No executable
# bundling, frozen-module lookup, or installer-specific data paths are needed.
ROOT = Path(__file__).resolve().parent
DEFAULT_STORAGE = ROOT

DATA = Path(os.environ.get('HESHAM_DATA_DIR', str(DEFAULT_STORAGE / 'data'))).resolve()
MODELS = Path(os.environ.get('HESHAM_MODELS_DIR', str(DEFAULT_STORAGE / 'models'))).resolve()
SHOTS = DATA / 'snapshots'
for d in (DATA, MODELS, SHOTS): d.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = DATA / 'settings.json'; DB_PATH = DATA / 'events.sqlite3'
DEFAULTS = {'source_type':'usb','usb_index':0,'rtsp_url':'','model':'yolo11n.pt','confidence':0.35,
            'limit_kmh':30,'width_m':4.0,'length_m':12.0,'points':[],
            'image_size':640,'max_display_width':960,'save_overspeed':True,
            'tracking_mode':'universal','motion_min_area':55,'motion_sensitivity':5,
            'pixels_per_meter':0.0,'show_boxes':True,'modbus_enabled':False,'modbus_port':'','modbus_baudrate':9600,'modbus_slave_id':1,'capture_width':640,'capture_height':360,'ai_every_n_frames':2}
ALLOWED_MODELS = ['yolo11n.pt','yolo11s.pt','yolo11m.pt','yolo26n.pt','yolo26s.pt','yolo11n_ncnn_model','yolo26n_ncnn_model']
COCO_VEHICLES = {1:'Bicycle',2:'Car',3:'Bike / Scooty',5:'Bus',7:'Truck'}


def draw_calibrated_zone(image, normalized_points, width_m, length_m):
    """Overlay measured ground-plane quadrilateral on displayed live video.

    Not affected by the detection-box visibility setting.
    """
    if len(normalized_points) != 4:
        return image
    h, w = image.shape[:2]
    pts = np.round(np.asarray(normalized_points, dtype=float) * np.array([w, h])).astype(np.int32)
    result = image.copy()
    tint = result.copy()
    cv2.fillPoly(tint, [pts], (36, 142, 80))
    result = cv2.addWeighted(tint, .14, result, .86, 0)
    cv2.polylines(result, [pts], True, (50, 240, 140), 3, cv2.LINE_AA)
    for idx, (px, py) in enumerate(pts):
        cv2.circle(result, (int(px), int(py)), 6, (30, 245, 145), -1)
        cv2.putText(result, str(idx+1), (int(px)+8, int(py)-8),
                    cv2.FONT_HERSHEY_SIMPLEX, .55, (255,255,255), 2, cv2.LINE_AA)
    left = max(8, int(np.min(pts[:,0])))
    top = max(22, int(np.min(pts[:,1])) - 9)
    cv2.putText(result, f'CALIBRATED ZONE  {length_m:g}m x {width_m:g}m',
                (left, top), cv2.FONT_HERSHEY_SIMPLEX, .55, (45,235,120), 2, cv2.LINE_AA)
    return result


def db_connect():
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('PRAGMA busy_timeout=15000')
    return c

with db_connect() as db:
    db.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT, track_id INTEGER, vehicle TEXT, speed_kmh REAL, limit_kmh REAL, snapshot TEXT)')


def load_config():
    out=DEFAULTS.copy()
    if CONFIG_FILE.exists():
        try: out.update(json.loads(CONFIG_FILE.read_text(encoding='utf-8')))
        except Exception: pass
    return out


def public_settings(c):
    p = c.copy()
    if p.get('rtsp_url'):
        parsed=urlparse(p['rtsp_url'])
        p['rtsp_url'] = f'{parsed.scheme}://{parsed.hostname or "camera"}{":"+str(parsed.port) if parsed.port else ""}{parsed.path}'
        p['rtsp_configured']=True
    else: p['rtsp_configured']=False
    return p


class VisionService:
    def __init__(self):
        self.lock=threading.RLock()
        self.settings=load_config()
        self.status='Idle - click Start Camera'; self.last_error=''
        self.running=False;self.thread=None;self.cap=None;self.model=None;self.model_name=None
        self.jpeg=None;self.latest_frame=None;self.frame_shape=None
        self.fps=0.;self.visible=[];self.total_seen=set();self.overspeed_count=0
        self.speed_tracker=SpeedTracker();self.motion_tracker=MotionTracker();self.last_event={};self.last_infer=0.;self.session=0
        self.last_frame_time=0.;self.frames_processed=0;self.reconnects=0;self.last_cleanup=0.

    def start(self):
        self.stop()
        with self.lock:
            self.running=True;self.session += 1
            sid=self.session
            self.status='Starting camera / loading AI model ...';self.last_error=''
            self.total_seen=set();self.overspeed_count=0;self.speed_tracker.clear();self.motion_tracker.reset();self.last_event={}
            self.visible=[];self.fps=0;self.last_frame_time=0.;self.frames_processed=0
            self.thread=threading.Thread(target=self.loop,args=(sid,),daemon=True)
            self.thread.start()

    def stop(self):
        with self.lock:
            self.running=False;self.session+=1
            old=self.thread
        if old and old.is_alive() and old != threading.current_thread():old.join(timeout=3)
        with self.lock:
            if self.cap is not None:
                try:self.cap.release()
                except Exception:pass
            self.cap=None; self.thread=None;self.status='Stopped'

    def current(self,sid):
        with self.lock:return self.running and sid==self.session

    def loop(self,sid):
        try:
            cfg=self.settings.copy()
            if cfg.get('tracking_mode','vehicles') == 'vehicles':
                from ultralytics import YOLO
            model_name=cfg['model']
            if model_name not in ALLOWED_MODELS:raise ValueError('Unsupported AI model')
            # Models are downloaded automatically by Ultralytics on first load.
            model_path=MODELS / model_name
            os.environ.setdefault('YOLO_CONFIG_DIR',str(DATA / 'ultralytics'))
            if model_name.endswith('_ncnn_model') and not model_path.is_dir() and cfg.get('tracking_mode','vehicles') == 'vehicles':
                raise FileNotFoundError('NCNN model directory missing: '+str(model_path)+' (see PI4_README.md)')
            # Allow Ultralytics' first-run downloader to write weights into the writable model folder.
            if cfg.get('tracking_mode','vehicles') == 'vehicles':os.chdir(MODELS)
            model=YOLO(str(model_path) if model_path.exists() else model_name) if cfg.get('tracking_mode','vehicles') == 'vehicles' else None
            if model is not None and not model_path.exists():
                # Reuse local weights on subsequent starts when backend exposes .ckpt_path
                src=Path(str(getattr(model,'ckpt_path','')))
                if src.is_file() and src.resolve()!=model_path.resolve():
                    import shutil
                    shutil.copy2(src,model_path)
            with self.lock:
                self.model=model;self.model_name=model_name
            reconnect=0
            while self.current(sid):
                cfg=self.settings.copy()
                src=int(cfg['usb_index']) if cfg['source_type']=='usb' else cfg['rtsp_url']
                if cfg['source_type']=='rtsp' and not src:raise ValueError('RTSP URL missing')
                with self.lock:self.status='Connecting camera ...'
                if cfg['source_type']=='rtsp':
                    os.environ.setdefault('OPENCV_FFMPEG_CAPTURE_OPTIONS','rtsp_transport;tcp')
                    try:cap=cv2.VideoCapture(src,cv2.CAP_FFMPEG,[cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,10000,cv2.CAP_PROP_READ_TIMEOUT_MSEC,10000])
                    except (TypeError,cv2.error):cap=cv2.VideoCapture(src,cv2.CAP_FFMPEG)
                else:
                    cap=cv2.VideoCapture(src,cv2.CAP_DSHOW if os.name=='nt' else cv2.CAP_ANY)
                if cfg['source_type']=='usb':
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH,int(cfg.get('capture_width',640)))
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT,int(cfg.get('capture_height',360)))
                try:cap.set(cv2.CAP_PROP_BUFFERSIZE,1)
                except Exception:pass
                if not cap.isOpened():
                    cap.release();reconnect+=1;self.reconnects+=1
                    with self.lock:self.status=f'Camera connection failed - retry {reconnect}'
                    time.sleep(2);continue
                with self.lock:self.cap=cap;self.status='Live';self.speed_tracker.clear();self.motion_tracker.reset()
                H=None; H_key=None; failures=0; prev_t=0.; fps_last=0.
                while self.current(sid):
                    # Drawing-related settings are live; camera/model/mode still require restart.
                    with self.lock:
                        frame_options = self.settings.copy()
                    ok,frame=cap.read()
                    t=time.monotonic()
                    if not ok or frame is None:
                        failures+=1
                        if failures>=12:break
                        time.sleep(.08);continue
                    failures=0
                    # Bound costly RTSP input decoding/AI processing on 4GB Pi.
                    lim_w=int(frame_options.get('capture_width',640));lim_h=int(frame_options.get('capture_height',360))
                    fh,fw=frame.shape[:2]
                    scale=min(1.0,lim_w/max(1,fw),lim_h/max(1,fh))
                    if scale<1.0:
                        frame=cv2.resize(frame,(max(1,int(fw*scale)),max(1,int(fh*scale))),interpolation=cv2.INTER_AREA)
                    h,w=frame.shape[:2]
                    if w==0 or h==0:continue
                    with self.lock:
                        self.last_frame_time=t;self.frames_processed+=1
                        self.frame_shape=(h,w)
                        self.latest_frame=frame.copy()
                    cfg=frame_options  # Apply calibration and overlay settings without restarting the camera.
                    calib_key=json.dumps([cfg.get('points'),cfg.get('width_m'),cfg.get('length_m'),h,w])
                    if calib_key!=H_key:
                        H_key=calib_key;H=None;self.speed_tracker.clear()
                        if len(cfg.get('points',[]))==4:
                            try:H=make_homography(cfg['points'],cfg['width_m'],cfg['length_m'],frame.shape)
                            except (ValueError,TypeError):H=None
                    universal = cfg.get('tracking_mode','vehicles') == 'universal'
                    result = None
                    if not universal:
                        n=max(1,int(cfg.get('ai_every_n_frames',2)))
                        if self.frames_processed % n == 0:
                            result=model.track(frame,persist=True,verbose=False,classes=list(COCO_VEHICLES),conf=float(cfg['confidence']),
                                        imgsz=int(cfg['image_size']),tracker='bytetrack.yaml')[0]
                    annotated=frame.copy(); seen=[]
                    if universal:
                        movements, warning = self.motion_tracker.detect(frame,t,
                            min_area=int(cfg['motion_min_area']),
                            sensitivity=int(cfg['motion_sensitivity']),
                            pixels_per_meter=0.0)
                        for mv in movements:
                            x1,y1,x2,y2=mv['box'];tid=mv['id'];speed=mv['speed']
                            # Optional four-point calibration: assumes the moving region is
                            # physically on the calibrated ground plane. Not valid for hands
                            # above the ground, depth changes, or camera-relative motion.
                            if H is not None:
                                anchor=((x1+x2)/2,y2)
                                polygon=np.asarray(cfg['points'],dtype=np.float32)*np.array([w,h],dtype=np.float32)
                                if cv2.pointPolygonTest(polygon,anchor,False)>=0:
                                    speed=self.speed_tracker.update(1000000+tid,ground_xy(H,*anchor),t)
                                else:
                                    speed=self.speed_tracker.update(1000000+tid,None,t)
                            else:
                                # No metric velocity without a known ground-plane scale.
                                speed=None

                            over=speed is not None and speed>float(cfg['limit_kmh'])
                            mv['overspeed']=over
                            color=(60,65,245) if over else (255,200,55)
                            if frame_options.get('show_boxes',True):
                                cv2.rectangle(annotated,(x1,y1),(x2,y2),color,2)
                            label=f"MOTION #{tid} {speed_label(speed)} (EST)" if speed is not None else f"MOTION #{tid} CALIBRATE / MEASURING"
                            cv2.putText(annotated,label,(max(2,x1),max(18,y1-8)),cv2.FONT_HERSHEY_SIMPLEX,.48,color,2,cv2.LINE_AA)
                            self.total_seen.add(tid)
                            seen.append({'id':tid,'type':mv['type'],'speed':speed,'overspeed':over})
                            if over and cfg.get('save_overspeed',True) and t-self.last_event.get(tid,-1e9)>15:
                                self.last_event[tid]=t
                                stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
                                shot=f'{stamp}_id{tid}.jpg'
                                cv2.imwrite(str(SHOTS/shot),annotated)
                                try:
                                    with db_connect() as db:
                                        db.execute('INSERT INTO events(time,track_id,vehicle,speed_kmh,limit_kmh,snapshot) VALUES (?,?,?,?,?,?)',
                                            (datetime.now().isoformat(timespec='seconds'),tid,'Moving object (estimated)',round(speed,1),float(cfg['limit_kmh']),shot))
                                    self.overspeed_count+=1
                                except sqlite3.Error:pass
                        if warning:
                            cv2.putText(annotated,warning,(10,28),cv2.FONT_HERSHEY_SIMPLEX,.56,(0,185,255),2)

                    if result is not None and result.boxes is not None and result.boxes.id is not None:
                        boxes=result.boxes.xyxy.cpu().numpy()
                        ids=result.boxes.id.int().cpu().tolist()
                        classes=result.boxes.cls.int().cpu().tolist()
                        for box,tid,cls in zip(boxes,ids,classes):
                            x1,y1,x2,y2=map(int,box)
                            foot=((x1+x2)/2,y2)
                            geo=ground_xy(H,*foot)
                            if H is not None:
                                poly=(np.asarray(cfg['points'],dtype=np.float32)*np.array([w,h],dtype=np.float32))
                                if cv2.pointPolygonTest(poly,foot,False)<0:geo=None
                            speed=self.speed_tracker.update(tid,geo,t) if H is not None else None
                            self.total_seen.add(tid)
                            over=speed is not None and speed>float(cfg['limit_kmh'])
                            color=(60,65,245) if over else (75,210,116)
                            if frame_options.get('show_boxes',True):
                                cv2.rectangle(annotated,(x1,y1),(x2,y2),color,2)
                            desc=f'{COCO_VEHICLES.get(cls,"Vehicle")} #{tid}  {speed_label(speed)}' if speed is not None else f'{COCO_VEHICLES.get(cls,"Vehicle")} #{tid}  CALIBRATE' if H is None else f'{COCO_VEHICLES.get(cls,"Vehicle")} #{tid}  MEASURING / OUTSIDE ZONE'
                            font=cv2.FONT_HERSHEY_SIMPLEX
                            tw,th=cv2.getTextSize(desc,font,.55,2)[0]
                            label_y=max(y1,th+12)
                            if frame_options.get('show_boxes',True):
                                cv2.rectangle(annotated,(x1,label_y-th-12),(x1+tw+10,label_y+3),color,-1)
                                cv2.putText(annotated,desc,(x1+5,label_y-5),font,.55,(0,0,0),2,cv2.LINE_AA)
                                cv2.circle(annotated,(int(foot[0]),int(foot[1])),4,color,-1)
                            else:
                                cv2.putText(annotated,desc,(max(2,x1),max(18,y1-8)),font,.55,color,2,cv2.LINE_AA)
                            seen.append({'id':tid,'type':COCO_VEHICLES.get(cls,'Vehicle'),'speed':speed,'overspeed':over})
                            if over and cfg.get('save_overspeed',True) and t-self.last_event.get(tid,-1e9)>15:
                                self.last_event[tid]=t
                                stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
                                shot=f'{stamp}_id{tid}.jpg'
                                cv2.imwrite(str(SHOTS/shot),annotated)
                                try:
                                    with db_connect() as db:
                                        db.execute('INSERT INTO events(time,track_id,vehicle,speed_kmh,limit_kmh,snapshot) VALUES (?,?,?,?,?,?)',
                                                   (datetime.now().isoformat(timespec='seconds'),tid,COCO_VEHICLES.get(cls,'Vehicle'),round(speed,1),float(cfg['limit_kmh']),shot))
                                    self.overspeed_count+=1
                                except sqlite3.Error:pass
                    # Always draw the saved road calibration zone in BOTH modes,
                    # independently of the detection boxes setting.
                    if H is not None:
                        annotated=draw_calibrated_zone(annotated,cfg['points'],cfg['width_m'],cfg['length_m'])
                    else:
                        cv2.putText(annotated,'SPEED CALIBRATION REQUIRED - Save a 4-point zone',(10,28),cv2.FONT_HERSHEY_SIMPLEX,.56,(0,190,255),2)
                    if t-self.last_cleanup>1800:
                        self.last_cleanup=t
                        cleanup_storage()
                    target=int(cfg.get('max_display_width',960))
                    if annotated.shape[1]>target:
                        annotated=cv2.resize(annotated,(target,int(h*target/w)))
                    good,jpeg=cv2.imencode('.jpg',annotated,[cv2.IMWRITE_JPEG_QUALITY,78])
                    if prev_t>0:
                        fps_last=(.85*fps_last+.15*(1/max(.001,t-prev_t))) if fps_last else 1/max(.001,t-prev_t)
                    prev_t=t
                    self.speed_tracker.prune(t)
                    with self.lock:
                        if good:self.jpeg=jpeg.tobytes()
                        self.visible=seen;self.fps=round(fps_last,1);self.status='Live'
                cap.release()
                with self.lock:
                    if self.cap is cap:self.cap=None
                if self.current(sid):
                    with self.lock:self.status='Camera disconnected - reconnecting ...'
                    self.speed_tracker.clear();self.motion_tracker.reset()
                    time.sleep(1)
        except Exception as exc:
            logging.exception('Vision pipeline failed')
            with self.lock:
                self.last_error=f'{type(exc).__name__}: {exc}';self.status='Error - '+self.last_error;self.running=False
        finally:
            with self.lock:
                if self.cap is not None and self.session==sid:
                    self.cap.release();self.cap=None

service=VisionService()


# Manual commissioning is transient and intentionally not persisted across reboot.
# It must never be represented as actual camera health.
manual_lock=threading.RLock()
manual_test={'active':False,'speed_kmh':None,'expires_at':0.0,'started_at':None}

def manual_state():
    with manual_lock:
        active=manual_test['active'] and time.monotonic()<manual_test['expires_at']
        if not active and manual_test['active']:
            manual_test['active']=False
        return {'active':active,'speed_kmh':manual_test['speed_kmh'] if active else None,
                'seconds_remaining':round(max(0,manual_test['expires_at']-time.monotonic())) if active else 0}

def plc_snapshot():
    test=manual_state()
    if test['active']:
        with service.lock:
            limit=float(service.settings.get('limit_kmh',30))
        speed=test['speed_kmh']
        return dict(healthy=True,camera_fresh=True,calibrated=True,
                    running=True,speed=speed,limit_kmh=limit,
                    overspeed=bool(speed>limit),count=1,fps=0,frame_age_ms=0)
    with service.lock:
        now=time.monotonic()
        age=now-service.last_frame_time if service.last_frame_time else 1e6
        fresh=bool(service.running and service.thread and service.thread.is_alive() and age < 3.0 and service.status=='Live' and not service.last_error)
        calibrated=len(service.settings.get('points',[]))==4
        # A valid calibrated scene can be healthy even with no object currently in view.
        healthy=bool(fresh and calibrated)
        speeds=[v['speed'] for v in service.visible if v.get('speed') is not None]
        high=max(speeds) if speeds else None
        limit=float(service.settings.get('limit_kmh',30))
        return dict(healthy=healthy,camera_fresh=fresh,calibrated=calibrated,
                    running=service.running,speed=high,limit_kmh=limit,
                    overspeed=bool(high is not None and high>limit),
                    count=len(service.visible),fps=service.fps,
                    frame_age_ms=min(65535,round(age*1000)))


def plc_limit_write(kmh):
    # Called by Modbus worker; persist to shared config so dashboard sees HMI writes.
    with service.lock:
        new=service.settings.copy()
        new['limit_kmh']=float(kmh)
        temp=CONFIG_FILE.with_suffix('.tmp')
        temp.write_text(json.dumps(new,indent=2),encoding='utf-8')
        temp.replace(CONFIG_FILE)
        service.settings=new

bridge=Bridge(plc_snapshot,plc_limit_write)
bridge.configure(**{k.replace('modbus_',''):v for k,v in service.settings.items() if k in ('modbus_enabled','modbus_port','modbus_baudrate','modbus_slave_id')})
# Flask serves the real templates/ and static/ directories directly.
# Keeping one editable copy of each frontend asset avoids stale embedded UI.
app = Flask(
    __name__,
    template_folder=str(ROOT / 'templates'),
    static_folder=str(ROOT / 'static'),
)
app.json.sort_keys=False

# LAN dashboard requires a password (installed systemd unit provisions this).
@app.before_request
def require_auth():
    user=os.environ.get('HESHAM_USER','')
    password=os.environ.get('HESHAM_PASSWORD','')
    if not (user and password):return None
    authorization=request.authorization
    if not authorization or authorization.type.lower()!='basic' or not (
        __import__('hmac').compare_digest(authorization.username or '',user) and
        __import__('hmac').compare_digest(authorization.password or '',password)):
        return Response('Authentication required',401,headers={'WWW-Authenticate':'Basic realm="HESHAM Speed Monitor"'})

def cleanup_storage():
    # Never delete the newest evidence; disk limits and retention are configurable.
    max_gb=max(.05,float(os.environ.get('HESHAM_MAX_SHOTS_GB','1.0')))
    retention=max(1,int(os.environ.get('HESHAM_RETENTION_DAYS','14')))
    files=sorted((p for p in SHOTS.glob('*.jpg') if p.is_file()),key=lambda p:p.stat().st_mtime)
    cutoff=time.time()-retention*86400
    total=sum(p.stat().st_size for p in files)
    limit=int(max_gb*1024**3)
    remaining=len(files)
    for f in files:
        if remaining<=1:break
        size=f.stat().st_size
        if f.stat().st_mtime<cutoff or total>limit:
            try:f.unlink();total-=size;remaining-=1
            except OSError:pass
    try:
        with db_connect() as db:
            db.execute('DELETE FROM events WHERE time < ?', (datetime.fromtimestamp(cutoff).isoformat(timespec='seconds'),))
        # Checkpoint only after the preceding transaction has committed.
        # It is optional housekeeping: skip if other camera/web threads are using the DB.
        with sqlite3.connect(DB_PATH, timeout=2, isolation_level=None) as db:
            db.execute('PRAGMA busy_timeout=2000')
            db.execute('PRAGMA wal_checkpoint(PASSIVE)')
    except sqlite3.OperationalError as exc:
        if 'locked' in str(exc).lower():
            logging.warning('Database cleanup deferred due to concurrent access: %s', exc)
        else:
            logging.exception('Database retention failed')
    except sqlite3.Error:
        logging.exception('Database retention failed')

def sysmetrics():
    m={'temperature_c':None,'memory_available_mb':None,'disk_free_gb':None}
    try:m['temperature_c']=round(int(Path('/sys/class/thermal/thermal_zone0/temp').read_text().strip())/1000,1)
    except (OSError,ValueError):pass
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith('MemAvailable:'):
                m['memory_available_mb']=round(int(line.split()[1])/1024);break
    except (OSError,ValueError):pass
    try:m['disk_free_gb']=round(shutil.disk_usage(DATA).free/1024**3,2)
    except OSError:pass
    return m

@app.get('/api/healthz')
def healthz():
    with service.lock:
        age=time.monotonic()-service.last_frame_time if service.last_frame_time else None
        payload={'status':service.status,'running':service.running,'last_frame_age_s':round(age,1) if age else None,
                 'reconnects':service.reconnects,'frames_processed':service.frames_processed,'error':service.last_error,**sysmetrics()}
    return jsonify(payload),200 if not service.last_error else 503

@app.get('/')
def index():return render_template('index.html')

@app.get('/api/status')
def status():
    with service.lock:
        speeds=[v['speed'] for v in service.visible if v['speed'] is not None]
        return jsonify(manual_test=manual_state(),status=service.status,running=service.running,error=service.last_error,calibrated=len(service.settings.get('points',[]))==4,
                       fps=service.fps,vehicles=service.visible,count=len(service.visible),total_count=len(service.total_seen),
                       highest_speed=max(speeds) if speeds else None,overspeed_count=service.overspeed_count,
                       frame_shape=service.frame_shape,tracking_mode=service.settings.get('tracking_mode','vehicles'),configured=public_settings(service.settings))

@app.get('/api/settings')
def settings():return jsonify(public_settings(service.settings))

@app.post('/api/settings')
def update_settings():
    data=request.get_json(silent=True)
    if not isinstance(data,dict):return jsonify(error='Expected JSON object'),400
    try:
        new=service.settings.copy()
        for key in ['source_type','usb_index','rtsp_url','model','confidence','limit_kmh','width_m','length_m','points','image_size','max_display_width','save_overspeed','tracking_mode','motion_min_area','motion_sensitivity','pixels_per_meter','show_boxes','capture_width','capture_height','ai_every_n_frames','modbus_enabled','modbus_port','modbus_baudrate','modbus_slave_id']:
            if key in data:new[key]=data[key]
        if new['source_type'] not in ('usb','rtsp'):raise ValueError('Source must be USB or RTSP')
        if new['tracking_mode'] not in ('vehicles','universal'):raise ValueError('Invalid tracking mode')
        new['motion_min_area']=int(new['motion_min_area'])
        new['motion_sensitivity']=int(new['motion_sensitivity'])
        new['pixels_per_meter']=float(new['pixels_per_meter'])
        if not 20<=new['motion_min_area']<=25000:raise ValueError('Minimum moving area must be 20-25000 pixels')
        if not 1<=new['motion_sensitivity']<=5:raise ValueError('Motion sensitivity must be 1-5')
        if not 0<=new['pixels_per_meter']<=20000:raise ValueError('Pixels per metre must be 0-20000')
        new['usb_index']=int(new['usb_index'])
        if not 0<=new['usb_index']<=20:raise ValueError('USB index out of range')
        if new['model'] not in ALLOWED_MODELS:raise ValueError('Invalid model name')
        new['confidence']=float(new['confidence']);new['limit_kmh']=float(new['limit_kmh']);new['width_m']=float(new['width_m']);new['length_m']=float(new['length_m'])
        if not .05<=new['confidence']<=.95 or not 1<=new['limit_kmh']<=180:raise ValueError('Confidence or speed limit out of range')
        if not .5<=new['width_m']<=1000 or not .5<=new['length_m']<=1000:raise ValueError('Dimensions must be 0.5-1000 m')
        if not isinstance(new['points'],list) or len(new['points']) not in (0,4):raise ValueError('Select exactly four calibration points')
        if new['points']:
            make_homography(new['points'],new['width_m'],new['length_m'],(720,1280,3))
        if new['source_type']=='rtsp' and new['rtsp_url'] and not str(new['rtsp_url']).lower().startswith(('rtsp://','rtsps://')):raise ValueError('RTSP URL must start with rtsp://')
        new['image_size']=int(new['image_size']);new['max_display_width']=int(new['max_display_width'])
        new['capture_width']=int(new.get('capture_width',640));new['capture_height']=int(new.get('capture_height',360));new['ai_every_n_frames']=int(new.get('ai_every_n_frames',2))
        if new['capture_width'] not in (320,480,640,800,1280) or new['capture_height'] not in (240,360,480,720) or not 1<=new['ai_every_n_frames']<=10:raise ValueError('Invalid Pi capture/inference settings')
        if new['image_size'] not in (320,480,640,960,1280):raise ValueError('Invalid inference size')
        if not 320<=new['max_display_width']<=1920:raise ValueError('Invalid display width')
        new['save_overspeed']=bool(new['save_overspeed'])
        new['modbus_enabled']=bool(new.get('modbus_enabled',False))
        new['modbus_port']=str(new.get('modbus_port','')).strip()
        new['modbus_baudrate']=int(new.get('modbus_baudrate',9600))
        new['modbus_slave_id']=int(new.get('modbus_slave_id',1))
        bridge.configure(new['modbus_enabled'],new['modbus_port'],new['modbus_baudrate'],new['modbus_slave_id'])
        if not isinstance(new['show_boxes'],bool):raise ValueError('show_boxes must be true/false')
        CONFIG_FILE.write_text(json.dumps(new,indent=2),encoding='utf-8')
        with service.lock:service.settings=new
        return jsonify(ok=True,settings=public_settings(new),note='Restart camera if source/model changed')
    except (ValueError,TypeError,cv2.error) as e:return jsonify(error=str(e)),400

# Historic endpoint retained because the V17 browser startup readiness check uses it.
@app.get('/api/build')
def build_info():
    return jsonify(version='V17',commissioning_ui=True,manual_speed=True,port=os.environ.get('HESHAM_PORT','5056'))

@app.get('/api/modbus/status')
def modbus_status():
    return jsonify(bridge.status())

@app.get('/api/commission/status')
def commission_status():
    test=manual_state()
    return jsonify(**test,limit_kmh=float(service.settings.get('limit_kmh',30)))

@app.post('/api/commission/manual-speed')
def commission_set_manual_speed():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error='Expected a JSON object'), 400
    try:
        value=float(data['speed_kmh'])
        if not __import__('math').isfinite(value) or not 0 <= value <= 180:
            raise ValueError('Test speed must be within 0 to 180 km/h')
    except (KeyError,ValueError,TypeError):
        return jsonify(error='Provide numeric speed_kmh from 0 to 180'),400
    with manual_lock:
        manual_test.update(active=True,speed_kmh=value,expires_at=time.monotonic()+600,
                           started_at=datetime.now().isoformat(timespec='seconds'))
    logging.warning('MANUAL COMMISSIONING MODE ENABLED: %.1f km/h (auto-expires after 10 minutes)',value)
    return jsonify(ok=True,message='TEST MODE: synthetic speed and healthy heartbeat for up to 10 minutes',**manual_state())

@app.post('/api/commission/stop')
def commission_stop():
    with manual_lock:
        manual_test['active'] = False
    return jsonify(ok=True,**manual_state())

@app.post('/api/start')
def start():
    service.start();return jsonify(ok=True)

@app.post('/api/stop')
def stop():
    service.stop();return jsonify(ok=True)

@app.get('/api/raw.jpg')
def raw():
    with service.lock: frame=None if service.latest_frame is None else service.latest_frame.copy()
    if frame is None:return ('Camera frame not yet available',404)
    ok,b=cv2.imencode('.jpg',frame,[cv2.IMWRITE_JPEG_QUALITY,85])
    return Response(b.tobytes(),mimetype='image/jpeg',headers={'Cache-Control':'no-store'}) if ok else ('Could not encode',500)

@app.get('/video_feed')
def video_feed():
    def frames():
        previous=None
        while True:
            with service.lock:j=service.jpeg
            if j is not None and j is not previous:
                previous=j
                yield b'--frame\r\nContent-Type: image/jpeg\r\n\r\n'+j+b'\r\n'
            time.sleep(.08)
    return Response(frames(),mimetype='multipart/x-mixed-replace; boundary=frame',headers={'Cache-Control':'no-store'})

@app.get('/api/events')
def events():
    with db_connect() as db:
        rows=db.execute('SELECT id,time,track_id,vehicle,speed_kmh,limit_kmh,snapshot FROM events ORDER BY id DESC LIMIT 100').fetchall()
    return jsonify([dict(zip(['id','time','track_id','vehicle','speed_kmh','limit_kmh','snapshot'],r)) for r in rows])

@app.get('/api/export.csv')
def export_csv():
    out=io.StringIO();w=csv.writer(out)
    w.writerow(['ID','Timestamp','Track ID','Vehicle','Speed km/h','Limit km/h','Snapshot'])
    with db_connect() as db:
        for row in db.execute('SELECT id,time,track_id,vehicle,speed_kmh,limit_kmh,snapshot FROM events ORDER BY id DESC'):w.writerow(row)
    return Response(out.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=vehicle_speed_events.csv'})

@app.get('/snapshots/<path:filename>')
def snapshots(filename):return send_from_directory(SHOTS,filename)

def run_server():
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    bridge.start()
    if os.environ.get('HESHAM_AUTOSTART','0')=='1':
        service.start()
    # Watchdog: retain the original camera-stall and worker-failure behavior.
    # An external process manager may restart this browser server if it exits.
    def monitor():
        initial=time.monotonic();last_housekeeping=0.
        while True:
            time.sleep(10)
            if time.monotonic()-last_housekeeping>1800:
                last_housekeeping=time.monotonic()
                try:cleanup_storage()
                except Exception:logging.exception('Evidence cleanup failed')
            with service.lock:
                running=service.running
                thread_alive=bool(service.thread and service.thread.is_alive())
                age=time.monotonic()-service.last_frame_time if service.last_frame_time else None
                err=service.last_error
            if running and not thread_alive:
                logging.error('Vision thread died; restarting process');os._exit(12)
            if os.environ.get('HESHAM_AUTOSTART','0')=='1' and err:
                logging.error('Vision error: %s; restarting process',err);os._exit(13)
            if running and age is not None and age>float(os.environ.get('HESHAM_STALE_EXIT_SEC','100')):
                logging.error('Camera is stale for %.1f seconds; restarting process',age);os._exit(14)
            if os.environ.get('HESHAM_AUTOSTART','0')=='1' and not running and time.monotonic()-initial>90:
                logging.error('Autostart stopped unexpectedly');os._exit(15)
    threading.Thread(target=monitor,name='camera-watchdog',daemon=True).start()
    from waitress import serve
    host=os.environ.get('HESHAM_HOST','127.0.0.1')
    if host not in ('127.0.0.1','localhost') and not os.environ.get('HESHAM_PASSWORD'):
        raise RuntimeError('HESHAM_PASSWORD is required for network-accessible dashboard')
    serve(app,host=host,port=int(os.environ.get('HESHAM_PORT','5055')),threads=6,connection_limit=30,channel_timeout=30)

if __name__=='__main__':
    run_server()
