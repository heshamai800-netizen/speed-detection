"""Modbus port integration: protect against fragmented Windows serial reads."""

import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modbus_bridge import Bridge, frame


class FragmentingSerial:
    """Fake serial port which returns at most one byte per read call."""

    def __init__(self, payload):
        self.pending = bytearray(payload)

    def read(self, count):
        if not self.pending:
            return b""
        take = min(count, 1)
        result = bytes(self.pending[:take])
        del self.pending[:take]
        return result


class SerialFramingTests(unittest.TestCase):
    def test_fragmented_fc03_request_is_reassembled(self):
        payload = frame(bytes.fromhex("01030000000E"))
        serial_port = FragmentingSerial(payload)
        first = Bridge._read_exact(serial_port, 2)
        remainder = Bridge._read_exact(serial_port, 6)
        self.assertEqual(first + remainder, payload)

    def test_fc06_response_keeps_expected_register(self):
        state = dict(healthy=True, camera_fresh=True, calibrated=True,
                     running=True, speed=25.0, limit_kmh=30.0,
                     overspeed=False, count=1, fps=15.0, frame_age_ms=20)
        recorded_limits = []
        bridge = Bridge(lambda: state, recorded_limits.append)
        response = bridge.handle(frame(bytes.fromhex("01060014012C")))
        self.assertEqual(response, frame(bytes.fromhex("01060014012C")))
        self.assertEqual(recorded_limits, [30.0])


if __name__ == "__main__":
    unittest.main()
