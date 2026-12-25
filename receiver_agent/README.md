# Vision Through WiFi — Receiver Agent Application

The **Receiver Agent** is a standalone background Python application installed independently on each Windows or Linux Wi-Fi receiver computer. It has **zero dependency** on the Central Controller codebase, frontend, or local filesystem.

## Directory Structure

```
receiver_agent/
├── main.py                      Standalone GUI & CLI entrypoint
├── requirements.txt             Receiver-only Python dependencies
├── agent_config.example.json    Provisioned device configuration template
├── .env.example                 Optional environment-variable config
├── agent/                       Modular OOP Wi-Fi scanning, validation, storage, upload, MQTT, and GUI classes
├── dist/ReceiverAgent.exe       Built standalone Windows executable (after running build_exe.ps1)
└── scripts/                     Windows & Linux install, build, start, and boot-autostart scripts
```

## 1. Standalone Windows Executable (`.exe` + Built-in Configuration GUI)

1. Build the executable once on a Windows machine with Python:
   ```powershell
   .\receiver_agent\scripts\build_exe.ps1
   ```
   This produces `receiver_agent/dist/ReceiverAgent.exe`.
2. Copy **only `ReceiverAgent.exe`** to the receiver Windows computer (no Python or command line needed).
3. Double-click `ReceiverAgent.exe`:
   - The configuration & runtime GUI opens automatically.
   - Enter or edit `device_id`, `device_token`, `mqtt_host`, `controller_url`, and optional advanced settings (or click **لصق إعدادات JSON من لوحة التحكم** to import copied JSON and adjust fields in the UI).
   - Click **حفظ وتشغيل العميل** to save `agent_config.json` beside the `.exe` and start the agent immediately.

## 2. Independent Source Installation (Windows / Linux)

Copy only the `receiver_agent/` folder onto the receiver computer.

### Windows
```powershell
cd receiver_agent
.\scripts\install_windows.ps1
```

### Linux
```bash
cd receiver_agent
chmod +x scripts/install_linux.sh scripts/start_agent.sh
./scripts/install_linux.sh
```

## 2. Configuration

1. Provision a new receiver ID (e.g., `rx-01`) in the Central Controller Web UI (**Device Management → Provision Receiver**).
2. Copy `agent_config.example.json` to `agent_config.json` and paste the generated `device_id`, `device_token`, `mqtt_username`, `mqtt_password`, and the Central Computer's LAN IP (`mqtt_host` and `controller_url`).

## 3. Execution & Automatic Startup

- **Windows manual run:** `.\scripts\start_agent.ps1`
- **Windows autostart at boot (Admin PowerShell):** `.\scripts\install_autostart_windows.ps1`
- **Linux manual run:** `./scripts/start_agent.sh`
- **Linux systemd autostart:**
  ```bash
  sudo cp scripts/vision-wifi-agent.service /etc/systemd/system/
  sudo systemctl daemon-reload
  sudo systemctl enable --now vision-wifi-agent
  ```

## 4. Resilience, Local Storage & Logs

- Recordings are saved locally in `ReceiverData/<Session_ID>/<Recording_ID>/` (`RSSI.csv`/`JSON`/`JSONL`, `Schema.json`, `Recording_Metadata.json`).
- JSON-only recordings journal rows incrementally to disk (`RSSI.json.journal.tmp`) and finalize via streaming NDJSON-to-JSON conversion so memory remains bounded on long sessions and interrupted recordings recover automatically on agent startup.
- If the Central Controller temporarily disconnects, recording continues uninterrupted locally and pending uploads retry automatically with error classification (pausing permanent `401`/`403`/`400`/`422` errors with manual retry, re-initializing on offset/checksum conflicts, and archiving completed manifests).
- Local files are never discarded until the Controller confirms SHA-256 integrity.
- Heartbeats report `active_recording_id`, `active_session_id`, `clock_source`, `disk_free_bytes`, `upload_queue` counts (`total`, `pending`, `retry_wait`, `failed`, `completed`, `active`, `current_file`), and `last_upload_error`.
- `agent_config.json` is written atomically with restricted file permissions (`0o600` on POSIX), and `device_token` is masked by default in the Tkinter GUI.
- Agent logs: `receiver_agent/logs/receiver_agent.log` (rotating).

## 5. Troubleshooting

- **Windows `pywifi` returns 0 networks:** Enable Wi-Fi and allow Windows Location Services (`Settings → Privacy & Security → Location → Let apps access your location`).
- **Linux `iw`/`nmcli` permission denied:** Run under `systemd` (`root` or `CAP_NET_ADMIN`).
- **Cannot connect to Controller:** Verify `mqtt_host` and `controller_url` use the Central Computer's LAN IP and ports `1883` and `8000` are open in the Central Computer's firewall.
