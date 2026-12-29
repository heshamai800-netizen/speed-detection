# HESHAM Speed Monitor - Local Browser PLC Test

Run **RUN_WINDOWS_BROWSER.bat**. Open http://127.0.0.1:5055 (the launcher opens it).

1. In PLC / HMI Modbus settings, enable Modbus RTU, use port `auto`, baud `9600`, slave ID `1`, Save.
2. Connect Windows USB-RS485 adapter A/B to the PLC RS485-1 A/B. Use correct polarity, ground/reference, termination and isolated adapter as warranted.
3. PLC must be Modbus master. Software is slave and **cannot actively probe a PLC**: it scans serial ports and regards a port as confirmed only after a valid request of slave ID 1. Beware multiple unrelated devices on COM ports. You can enter a fixed port or prioritized `COM3,COM5` instead.
4. On **PLC / HMI Commissioning Test**, enter `12.5` and select Send Test Speed. The app exposes holding register 40003 value `125` (zero-based offset 2). Value `0.5` produces `5`. Speed invalid is 65535.
5. PLC ladder FC03 starting at offset 0, 14 registers (K14) reads 40001 heartbeat, 40002 status, 40003 speed etc. PLC should copy value offset2 into D100; HMI D100 gain 0.1.
6. HMI writes D105 setpoint x10 into PLC; PLC must send FC06 holding register offset `20` (40021) to the app. Read back app limit at 40004 (offset 3). Example D105=200 -> 20 km/h. The app supports write validation 1.0–180.0 km/h. **Do not assume V6 ladder's write sequence is verified; observe bridge `writes` counter and application limit to confirm.**
7. Stop Test / 10 minute timeout / restart clears synthetic data. Under test, heartbeat advances despite missing camera; never use for machinery safety and keep Y000/Y001 disconnected and M400 OFF.

**Important:** Physical PLC outputs cannot be certified by software alone. A valid serial connection requires an actual Modbus request. If more than one COM port exists, AUTO tries each; Windows may refuse opening ports used by other software.

For camera AI vehicle detection, install optional dependencies using INSTALL_AI_OPTIONAL.bat and start camera using the UI. Calibration still required for physical speed.
