import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from modbus_bridge import Bridge,crc16,frame,register_values,speed_word,SPEED_INVALID


def snap(**kw):
    d=dict(healthy=True,camera_fresh=True,calibrated=True,running=True,
        speed=12.3,limit_kmh=20.0,overspeed=False,count=2,fps=15,frame_age_ms=100)
    d.update(kw)
    return d


class ModbusTests(unittest.TestCase):
    def setUp(self):
        self.written=[]
        self.state=snap()
        self.b=Bridge(lambda:self.state,self.written.append)
    def query(self,fc,addr,qty):
        return frame(bytes([1,fc])+addr.to_bytes(2,'big')+qty.to_bytes(2,'big'))
    def test_crc_standard(self):
        self.assertEqual(frame(bytes.fromhex('010300000002')),bytes.fromhex('010300000002C40B'))
    def test_read_heartbeat_and_speed(self):
        response=self.b.handle(self.query(3,0,4))
        self.assertEqual(response[0:3],b'\x01\x03\x08')
        self.assertEqual(int.from_bytes(response[7:9],'big'),123)
        self.assertEqual(crc16(response),0)
    def test_invalid_speed_is_not_zero(self):
        self.state=snap(healthy=False,speed=None)
        response=self.b.handle(self.query(4,2,1))
        self.assertEqual(response[3:5],b'\xff\xff')
        self.assertEqual(register_values(self.state,2)[1]&1,0)
    def test_freeze_on_fault(self):
        self.b.handle(self.query(3,0,1))
        a=self.b._beat
        self.state=snap(healthy=False)
        self.b.handle(self.query(3,0,1))
        self.assertEqual(self.b._beat,a)
    def test_fc6_write_setpoint(self):
        result=self.b.handle(self.query(6,20,250))
        self.assertEqual(result,self.query(6,20,250))
        self.assertEqual(self.written,[25.0])
    def test_fc16_write_setpoint(self):
        req=frame(bytes.fromhex('01100014000102')+bytes.fromhex('012c'))
        result=self.b.handle(req)
        self.assertEqual(result,frame(bytes.fromhex('011000140001')))
        self.assertEqual(self.written,[30.0])
    def test_reject_other_write_register(self):
        resp=self.b.handle(self.query(6,0,500))
        self.assertEqual(resp[2],2)
        self.assertEqual(self.written,[])
    def test_reject_out_of_range_setpoint(self):
        resp=self.b.handle(self.query(6,20,65535))
        self.assertEqual(resp[2],3)
        self.assertEqual(self.written,[])
    def test_reject_bad_crc(self):
        req=self.query(3,0,4)
        self.assertEqual(self.b.handle(req[:-1]+b'\x00'),b'')
    def test_sub_kmh_mh(self):
        a=register_values(snap(speed=.25),1)
        self.assertEqual(a[12],2500)
        self.assertEqual(a[13],1)
        self.assertEqual(a[2],2)
    def test_invalid_sub_kmh(self):
        a=register_values(snap(healthy=False,speed=None),1)
        self.assertEqual(a[12],SPEED_INVALID)
        self.assertEqual(a[13],0)
    def test_reject_unsupported_function(self):
        req=frame(bytes.fromhex('010100000001'))
        self.assertEqual(self.b.handle(req)[2],1)

if __name__=='__main__':unittest.main()
