# HESHAM Speed Monitor V13 — RS485 Modbus RTU PLC/HMI integration

## Important commissioning requirement

This application is **not a certified safety system**. Do not use camera speed, serial heartbeat, or this software as the only protective function for machinery/personnel. The PLC must independently determine communication timeouts and place equipment in its engineered safe state. Y000 and Y001 are *indication outputs* here (healthy/fault); use separate safety-rated hardware for protective stops.

**Hardware topology (recommended):** Pi 4 USB port → isolated USB/RS485 adapter → PLC RS485 interface (master). HMI is connected to the PLC using its normal HMI/PLC interface (Ethernet or separate serial link). HMI writes a PLC setpoint tag; PLC forwards it to Pi via Modbus FC06/FC16. **Do not configure both PLC and HMI as simultaneous Modbus RTU masters on the same two-wire bus.**

The Pi software is a Modbus RTU **slave**. It does not directly force Y000/Y001. The PLC ladder must read status and heartbeat and manage its own digital outputs. For a Mitsubishi Q-series PLC, check the exact RS485 module/protocol configuration and physical Y addresses in GX Works before deploying. Many Mitsubishi outputs use octal addressing (Y0/Y1), not decimal-looking Y000/Y001.

## Wiring and setup

- USB/RS485 A(+) ↔ PLC RS485 A(+); B(-) ↔ B(-); use isolated adapter where feasible. Some vendors reverse their A/B naming: follow terminal markings/manual.
- Shared reference/shield/termination/120Ω as specified by module vendor, not indiscriminately at every node.
- **Do not connect 12/24 V industrial power to Pi GPIO or the USB adapter signal conductors.**
- Default RTU: 9600 baud, 8 data bits, no parity, 1 stop bit (8N1), Slave ID 1. Both ends must match.
- Pi: `ls -l /dev/serial/by-id/` to identify stable adapter port; `/dev/ttyUSB0` may change after reboot.
- Dashboard: **PLC / Modbus** → enable → choose serial port → select baud/ID → Save. The dashboard must report `RS485 CONNECTED`; this only means COM port opened. Verify polling counters and PLC registers to prove link is operational.
- Pi serial access: install script adds `hesham-speed` service account to `dialout` group.

## Zero-based Modbus address map

PLC/HMI tools may show `40001` or `0` for the same Modbus PDU address. Check the device convention before use. Read with **FC03** (holding registers) or **FC04** (read input register alias); values are 16-bit unsigned. **FC06/FC16 write only 40021**.

| Modbus holding | PDU offset (decimal) | Direction | Data / scale |
|---|---:|---|---|
| 40001 | 0 | Read | Heartbeat counter 0–65535 wraps; advances at most once per second when healthy **and polled** |
| 40002 | 1 | Read | Flags: bit0 healthy; bit1 camera fresh; bit2 calibrated; bit3 valid speed; bit4 overspeed |
| 40003 | 2 | Read | Highest active object speed in **0.1 km/h** units; `65535` invalid |
| 40004 | 3 | Read | Active maximum-speed setpoint in **0.1 km/h** units |
| 40005 | 4 | Read | Overspeed event state: 1 if an active detected object exceeds setpoint |
| 40006 | 5 | Read | Active tracked object count |
| 40007 | 6 | Read | Processing FPS ×10 |
| 40008 | 7 | Read | Latest camera frame age in milliseconds, saturated at 65535 |
| 40009 | 8 | Read | Fault flags: bit0 not running, bit1 camera not fresh, bit2 not calibrated |
| 40010 | 9 | Read | Camera process running (1/0), *not sufficient to declare healthy* |
| 40011 | 10 | Read | Register map version `0x0103` |
| 40012 | 11 | Read | Timestamp modulo 65536 (not a heartbeat) |
| 40013 | 12 | Read | Speed below 1 km/h in **0.1 m/h** units; `65535` otherwise/invalid |
| 40014 | 13 | Read | Display unit: 0 invalid/no speed; 1 m/h; 2 km/h |
| 40021 | 20 | **Read/Write** | Maximum speed setpoint in 0.1 km/h, **10–1800** (1.0–180.0 km/h) |

Examples: speed 15.7 km/h → 40003=157, 40014=2. Speed 0.25 km/h (=250 m/h) → 40013=2500, 40014=1. No tracked object OR no calibration → 40003=65535; never treat this as 0 km/h.

## PLC heartbeat watchdog (logic specification, NOT an importable ladder)

A PLC manufacturer/installer must implement and test these operations in the chosen PLC model:

1. Every 200–500 ms, PLC Modbus master reads contiguous 40001–40014. Require a successful, CRC-validated transaction with the expected slave ID.
2. Compare the new 40001 heartbeat against the previous heartbeat with wraparound permitted; counter must change at least once within a **configurable 3–5 second** window under normal conditions. A successful read with unchanged value is NOT proof of health.
3. Require `40002.bit0 == 1`, `bit1 == 1`, `bit2 == 1`, and 40009 == 0; also check active connection. A valid speed reading (`bit3`) is optional while the road is empty.
4. Define `PLC_HEALTHY = valid_poll AND heartbeat_fresh AND healthy_bit AND no_fault_bits`.
5. On healthy: `Y000=ON`, `Y001=OFF`. On any fault/timeout, including first startup before first valid exchange: `Y000=OFF`, `Y001=ON`.
6. Provide a PLC-owned startup/recovery delay and a manual fault acknowledgement if demanded by your risk assessment. **Never let the Pi directly decide whether a machine safety contactor can energize.**
7. When HMI setpoint changes and passes PLC range check, write to **40021** via FC06 or FC16. Read 40004 back and confirm it matches. The Pi saves changes persistently; dashboard displays the new limit on next status refresh. Avoid repeatedly sending stale HMI values after reboot.
8. For motor/forklift protective interlocking, use a separate certified sensing/control chain and site-approved safety logic; a network/PC heartbeat cannot substitute for it.

## Pi terminal commands

```bash
sudo systemctl status hesham-speed
sudo journalctl -u hesham-speed -f
ls -l /dev/serial/by-id/
# Use stable serial path in place of /dev/ttyUSB0 when possible
sudo -u hesham-speed env HESHAM_DATA_DIR=/var/lib/hesham-speed /opt/hesham-speed/.venv/bin/python /opt/hesham-speed/modbus_cli.py --enable --port /dev/ttyUSB0 --baud 9600 --slave 1
sudo systemctl restart hesham-speed
# Disable serial interface
sudo -u hesham-speed env HESHAM_DATA_DIR=/var/lib/hesham-speed /opt/hesham-speed/.venv/bin/python /opt/hesham-speed/modbus_cli.py --disable
sudo systemctl restart hesham-speed
```

Do not configure serial settings via both the dashboard and CLI at the same time. Stop the application before an offline edit or use the dashboard when it is running.

## Site acceptance tests

- Confirm slave ID, 9600/8N1, CRC checked, byte order and register base with an actual Modbus master.
- With camera live and calibrated: ensure heartbeat changes and 40002 healthy bit is ON.
- Unplug camera: PLC Y000 must switch OFF and Y001 ON within the engineered timeout.
- Stop process/power off Pi: PLC independently detects missing frames and switches to fault state.
- Disconnect RS485 A/B: same fault behavior; reconnect and verify recovery policy.
- Set HMI limit 12.5 km/h → PLC writes 125 to 40021 → Pi readback 40004 =125 and dashboard updates.
- Confirm overspeed events with a calibrated reference target and verify no fault signal is mistaken for safe/healthy.
- Reboot Pi, cycle PLC supply, disconnect/reconnect USB adapter, and run an endurance pilot while reviewing logs, port errors and temperature.

**Not verified in this ZIP:** Pi 4 ARM64 runtime inference FPS, USB-RS485 hardware, Mitsubishi PLC ladder/serial module, actual HMI screen and electrical outputs. Do not put Y000/Y001 into an operational safety circuit without PLC commissioning and validation.
