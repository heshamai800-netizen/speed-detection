"""Offline config utility. Use systemctl restart after modifying settings."""
import argparse
import json
import os
from pathlib import Path

p=argparse.ArgumentParser(description='HESHAM RS485 Modbus RTU configuration')
p.add_argument('--port',help='Serial port, e.g. /dev/ttyUSB0')
p.add_argument('--baud',type=int,choices=(9600,19200,38400,57600,115200))
p.add_argument('--slave',type=int)
g=p.add_mutually_exclusive_group()
g.add_argument('--enable',action='store_true')
g.add_argument('--disable',action='store_true')
p.add_argument('--show',action='store_true')
a=p.parse_args()
settings=Path(os.environ.get('HESHAM_DATA_DIR',Path(__file__).resolve().parent/'data'))/'settings.json'
settings.parent.mkdir(parents=True,exist_ok=True)
config=json.loads(settings.read_text()) if settings.exists() else {}
if a.port is not None: config['modbus_port']=a.port
if a.baud is not None: config['modbus_baudrate']=a.baud
if a.slave is not None:
    if not 1<=a.slave<=247:p.error('Slave ID must be in range 1..247')
    config['modbus_slave_id']=a.slave
if a.enable:config['modbus_enabled']=True
if a.disable:config['modbus_enabled']=False
if any((a.port is not None,a.baud is not None,a.slave is not None,a.enable,a.disable)):
    tmp=settings.with_suffix('.tmp')
    tmp.write_text(json.dumps(config,indent=2))
    tmp.replace(settings)
    print('Configuration saved. Restart service: sudo systemctl restart hesham-speed')
for k in ('modbus_enabled','modbus_port','modbus_baudrate','modbus_slave_id'):
    print(f'{k}={config.get(k,"not configured")}')
