# HESHAM AI Vehicle Speed Monitor - V17 Browser Source

A **local Flask web application**, not an executable. This edition preserves the V17
camera, dashboard, tracking, overspeed history, and PLC/HMI Modbus RTU commissioning
functions while removing EXE/installer and duplicate embedded-UI assets.

## Windows quick start

1. Extract the whole folder to a writable location. Use Python 3.11 or 3.12 (64-bit)
   where possible.
2. Double-click `RUN_WINDOWS_BROWSER.bat`. The script creates `.venv`, installs
   `requirements.txt`, starts the HTTP server, and opens the browser.
3. Open **http://127.0.0.1:5056/#commission** for commissioning or
   **http://127.0.0.1:5056/** for the complete dashboard.
4. In the PLC panel choose `COM9`, `9600`, and Modbus slave ID `1` if those match
   your bench hardware, then click **Save Modbus Settings**. Only ONE application
   can own the serial port at a time.
5. For **Vehicles Only** mode, run `INSTALL_AI_OPTIONAL.bat` once while online.
   YOLO weights are downloaded the first time that mode starts.

You can also run manually:

```bat
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
set HESHAM_HOST=127.0.0.1
set HESHAM_PORT=5056
.venv\Scripts\python.exe app.py
```

## Runtime files

- `app.py`: Flask routes, live camera processing, configuration, events, commissioning.
- `modbus_bridge.py`: Modbus RTU slave (PLC is the master).
- `speed_math.py`, `motion_tracking.py`, `speed_display.py`: speed and tracking helpers.
- `templates/index.html` and `static/`: editable browser frontend.
- `requirements.txt`: web/serial/core packages.
- `requirements-ai.txt`: optional Ultralytics + tracker for Vehicles Only.
- `data/`: local settings, SQLite events, and evidence screenshots (created at runtime).
- `models/`: local AI weight files (created at runtime).

## API and important registers

All V17 URLs remain available (`/api/status`, `/api/settings`, `/api/modbus/status`,
`/api/commission/status`, `/api/commission/manual-speed`, `/api/commission/stop`,
`/api/events`, `/api/export.csv`, `/video_feed`, and others).

Read FC03 starting at 40001 (zero-based address 0, 14 registers):

- `40001` -> PLC D200: heartbeat.
- `40002` -> PLC D201: device health bits.
- `40003` -> PLC D202, then D100: raw speed in 0.1 km/h.
- `40004` -> PLC D203: current limit in 0.1 km/h.
- `40021` (zero-based address 20) accepts FC06/FC16 speed limit from PLC D105.

The browser commissioning test may simulate speed for 10 minutes. It is *not*
a real camera measurement and **not** a certified industrial safety interlock.
Never connect unvalidated PLC outputs to production safety circuits.

## Troubleshooting

- **COM9 busy**: close CMD diagnostics and other Modbus programs.
- **Port open but no requests**: confirm the PLC is running/polling, wiring A/B,
  serial configuration, slave ID, and online status.
- **D202 stays zero**: observe the PLC ADPRW completion/error status and verify
  a CRC-valid response, not just an opened COM port.
- **HMI shows 6553.5**: `65535` (`0xFFFF`) is the intentional invalid-speed word.
  Use a separate invalid/communication-fault indicator; do not treat it as zero.
- **Camera doesn't start**: check USB index or RTSP URL and camera availability.
- **Vehicle model missing**: run `INSTALL_AI_OPTIONAL.bat`; first YOLO start
  needs internet to download the model.

## Validation and limits

Run `python -m unittest discover -s tests` from an environment with dependencies.
Camera speed needs measured ground-plane calibration; software cannot infer
certified km/h from an uncalibrated ordinary camera. Actual PLC/HMI, Windows
serial adapter and live camera hardware tests must be performed on site.
