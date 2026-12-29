"""HESHAM Modbus RTU slave: single-master RS485, Modbus function 03/04/06/16.
Safe communication bridge, NOT a safety-rated controller.
"""
import logging
import math
import threading
import time

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None
    list_ports = None

# 40001..40012 are readable; 40021 is writable (zero-based offset 20).
# Speed 0.1 km/h per count; 0xFFFF means invalid (never encode invalid as zero).
REG_COUNT = 32
SPEED_INVALID = 0xFFFF


def crc16(data):
    crc=0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def frame(payload):
    return payload + crc16(payload).to_bytes(2, 'little')


def speed_word(value):
    if value is None or not math.isfinite(float(value)) or value < 0:
        return SPEED_INVALID
    return min(65534, round(float(value)*10))


def register_values(snapshot, beat):
    """snapshot must already be a consistent copy of the vision state."""
    out=[0]*REG_COUNT
    healthy=bool(snapshot['healthy'])
    speed=snapshot.get('speed')
    out[0]=beat
    # bits: 0=healthy,1=camera fresh,2=calibrated,3=speed valid,4=overspeed
    status=(1 if healthy else 0) | (2 if snapshot['camera_fresh'] else 0) | (4 if snapshot['calibrated'] else 0)
    if healthy and speed is not None: status |= 8
    if healthy and snapshot['overspeed']: status |= 16
    out[1]=status
    out[2]=speed_word(speed) if healthy else SPEED_INVALID
    out[3]=speed_word(snapshot['limit_kmh'])
    out[4]=1 if healthy and snapshot['overspeed'] else 0
    out[5]=min(65535,max(0,int(snapshot['count'])))
    out[6]=min(65535,max(0,round(float(snapshot['fps'])*10)))
    out[7]=min(65535,max(0,int(snapshot['frame_age_ms'])))
    # faults: 1=not running,2=stale camera,4=not calibrated,8=serial fault (local)
    out[8]=(0 if snapshot['running'] else 1) | (0 if snapshot['camera_fresh'] else 2) | (0 if snapshot['calibrated'] else 4)
    out[9]=1 if snapshot['running'] else 0
    out[10]=0x0103  # protocol map version 1.3
    out[11]=int(time.time())%65536  # telemetry timestamp (not a heartbeat)
    # Sub-km/h resolution: 40013 is speed in 0.1 m/h increments;
    # 40014 unit: 0=no measured speed,1=m/h,2=km/h.
    if healthy and speed is not None:
        out[12]=min(65534,round(speed*10000)) if speed<1 else SPEED_INVALID
        out[13]=1 if speed<1 else 2
    else:
        out[12]=SPEED_INVALID
        out[13]=0
    out[20]=speed_word(snapshot['limit_kmh'])
    return out


class Bridge:
    def __init__(self, snapshot, apply_limit):
        self.snapshot=snapshot
        self.apply_limit=apply_limit
        self._lock=threading.Lock()
        self._state={'enabled':False,'port':'','baudrate':9600,'slave_id':1}
        self._stop=threading.Event()
        self._thread=None
        self._beat=0
        self._last_increment=0.
        self._last_error='Disabled'
        self._connected=False
        self._last_request=0.
        self._reads=0
        self._writes=0
        self._confirmed_port=''
        self._last_valid_request=0.
        self._port_trying=''

    def configure(self, enabled=False, port='', baudrate=9600, slave_id=1):
        baudrate=int(baudrate); slave_id=int(slave_id)
        if baudrate not in (9600,19200,38400,57600,115200):raise ValueError('Unsupported baud rate')
        if not 1<=slave_id<=247:raise ValueError('Slave ID must be 1..247')
        if len(str(port))>160:raise ValueError('Port too long')
        with self._lock:
            self._state={'enabled':bool(enabled),'port':str(port),'baudrate':baudrate,'slave_id':slave_id}
            self._confirmed_port=''
            self._last_valid_request=0.

    def status(self):
        with self._lock:
            return dict(self._state,serial_available=serial is not None,connected=self._connected,
                        last_error=self._last_error,heartbeat=self._beat,
                        last_request_age_s=round(time.monotonic()-self._last_request,1) if self._last_request else None,
                        reads=self._reads,writes=self._writes,
                        confirmed_port=self._confirmed_port,
                        port_trying=self._port_trying,
                        plc_responding=bool(self._last_valid_request and time.monotonic()-self._last_valid_request<6),
                        available_ports=[p.device for p in list_ports.comports()] if list_ports else [])

    def start(self):
        if self._thread and self._thread.is_alive():return
        self._thread=threading.Thread(target=self._worker,name='modbus-rtu',daemon=True)
        self._thread.start()

    def _candidate_ports(self, wanted):
        if wanted and wanted.lower() not in ('auto', '*'):
            # Comma-separated explicit priority list is also supported.
            return [x.strip() for x in wanted.split(',') if x.strip()]
        if not list_ports:return []
        ports=list(list_ports.comports())
        # Prefer USB/serial adapters but let the operator override when several exist.
        ports.sort(key=lambda x:(0 if ('USB' in (x.description or '').upper() or
                                      'CH340' in (x.description or '').upper() or
                                      'CP210' in (x.description or '').upper() or
                                      x.vid is not None) else 1,x.device))
        return [x.device for x in ports]

    def _worker(self):
        while not self._stop.is_set():
            with self._lock:cfg=self._state.copy(); confirmed=self._confirmed_port
            if not cfg['enabled']:
                with self._lock:self._connected=False;self._last_error='Disabled'
                self._stop.wait(1.0);continue
            if serial is None:
                with self._lock:self._connected=False;self._last_error='Install pyserial package'
                self._stop.wait(3.0);continue
            choices=self._candidate_ports(cfg['port'])
            if not choices:
                with self._lock:self._connected=False;self._last_error='No serial ports found'
                self._stop.wait(2.0);continue
            # Keep already-confirmed connection first if it still exists.
            if confirmed in choices:choices=[confirmed]+[x for x in choices if x!=confirmed]
            for port in choices:
                if self._stop.is_set():break
                with self._lock:
                    if self._state!=cfg:break
                    self._port_trying=port
                    self._last_error='Waiting for PLC Modbus requests on '+port
                try:
                    with serial.Serial(port,cfg['baudrate'],bytesize=8,parity='N',stopbits=1,timeout=.15,write_timeout=.5) as conn:
                        with self._lock:self._connected=True
                        deadline=time.monotonic()+(8.0 if port==confirmed else 3.0)
                        while not self._stop.is_set():
                            with self._lock: current=self._state.copy()
                            if current!=cfg:break
                            # In auto mode, move on after grace time without valid PLC requests.
                            if cfg['port'].lower() in ('','auto','*') and time.monotonic()>deadline:break
                            # Read a complete RTU request. pyserial read(n) may
                            # return fewer than n bytes when a timeout expires.
                            # Do not interpret a partial frame as a CRC failure.
                            first = self._read_exact(conn, 2)
                            if len(first) != 2 or first[0] != cfg['slave_id']:
                                continue
                            function_code = first[1]
                            if function_code in (3, 4, 6):
                                remainder = self._read_exact(conn, 6)
                            elif function_code == 16:
                                header = self._read_exact(conn, 5)
                                if len(header) != 5 or header[4] > 64:
                                    continue
                                remainder = header + self._read_exact(conn, header[4] + 2)
                            else:
                                # Unsupported function codes are rare for this PLC.
                                # Read the standard 6-byte request tail so the
                                # existing Modbus exception handling can respond.
                                remainder = self._read_exact(conn, 6)
                            request = first + remainder
                            if len(request) < 8 or crc16(request[:-2]) != int.from_bytes(request[-2:], 'little'):
                                continue
                            response=self.handle(request,cfg['slave_id'])
                            if response:
                                conn.write(response);conn.flush()
                                with self._lock:
                                    self._confirmed_port=port
                                    self._last_valid_request=time.monotonic()
                                    self._last_error=''
                                deadline=time.monotonic()+8.0
                except Exception as exc:
                    logging.warning('Modbus RS485 %s: %s',port,exc)
                    with self._lock:self._last_error=f'{port}: {str(exc)[:150]}'
                finally:
                    with self._lock:self._connected=False
                if self._state!=cfg:break
            self._stop.wait(.5)

    @staticmethod
    def _read_exact(connection, count, deadline_s=0.9):
        """Collect a serial frame section even if Windows returns fragments.

        The deadline is intentionally bounded so a disconnected device cannot
        stall the background Modbus worker indefinitely.
        """
        received = bytearray()
        deadline = time.monotonic() + deadline_s
        while len(received) < count and time.monotonic() < deadline:
            part = connection.read(count - len(received))
            if part:
                received.extend(part)
        return bytes(received)

    def _registers(self):
        snap=self.snapshot()
        now=time.monotonic()
        with self._lock:
            # Freeze heartbeat when unhealthy. PLC must supervise change *and* health bit.
            if snap['healthy'] and now-self._last_increment>=1:
                self._beat=(self._beat+1)&0xFFFF
                self._last_increment=now
            beat=self._beat
        return register_values(snap,beat)

    def handle(self, req, slave_id=1):
        """Process one CRC-verified Modbus request and return a response frame.

        40003 supplies speed as tenths of km/h; 40021 accepts the HMI limit.
        The PC remains a Modbus RTU slave, and the PLC is the master.
        """
        if len(req)<8 or req[0]!=slave_id or crc16(req[:-2])!=int.from_bytes(req[-2:],'little'):return b''
        fc=req[1]
        with self._lock:self._last_request=time.monotonic()
        try:
            if fc in (3,4):
                if len(req)!=8:return b''
                addr=int.from_bytes(req[2:4],'big');qty=int.from_bytes(req[4:6],'big')
                if qty<1 or qty>32 or addr+qty>REG_COUNT:return frame(bytes([slave_id,fc|128,2]))
                registers=self._registers()
                data=b''.join(v.to_bytes(2,'big') for v in registers[addr:addr+qty])
                with self._lock:self._reads+=1
                return frame(bytes([slave_id,fc,len(data)])+data)
            if fc in (6,16):
                if fc==6 and len(req)!=8:return b''
                if fc==16:
                    if len(req)<11:return b''
                    addr=int.from_bytes(req[2:4],'big');qty=int.from_bytes(req[4:6],'big')
                    if qty!=1 or req[6]!=2 or len(req)!=11:return frame(bytes([slave_id,fc|128,3]))
                    value=int.from_bytes(req[7:9],'big')
                else:
                    addr=int.from_bytes(req[2:4],'big');qty=1;value=int.from_bytes(req[4:6],'big')
                if addr!=20:return frame(bytes([slave_id,fc|128,2]))
                if not 10<=value<=1800:return frame(bytes([slave_id,fc|128,3]))
                self.apply_limit(value/10.0)
                with self._lock:self._writes+=1
                return frame(req[:6])
            return frame(bytes([slave_id,fc|128,1]))
        except (ValueError,TypeError,OverflowError) as exc:
            logging.warning('Modbus processing error: %s',exc)
            return frame(bytes([slave_id,fc|128,4]))
