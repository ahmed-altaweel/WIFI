"""Tests for Dynamic Data Schemas, Transmitter Mapping Safety, Security, Path Traversal, and MQTT ACLs."""

from __future__ import annotations

import hashlib
import json
import time

import httpx
import paho.mqtt.client as mqtt


def test_schema_crud_validation_mandatory_protection_and_versioning(live_stack):
    c = live_stack.client

    # Default schemas exist
    schemas = c.get("/api/schemas").json()
    assert len(schemas) >= 2
    default_schema = next(s for s in schemas if s["schema_id"] == "vtw-default-rssi-v1")
    assert default_schema["version"] == 1

    # Preview custom schema
    new_payload = {
        "name": "Lab Custom RSSI",
        "description": "Custom experiment schema",
        "output_formats": ["CSV", "JSONL"],
        "fields": [
            {"name": "Timestamp", "label": "Time", "data_type": "DateTime", "required": True, "source_type": "system", "source_key": "timestamp", "is_mandatory": True},
            {"name": "Session_ID", "label": "Session", "data_type": "UUID", "required": True, "source_type": "session", "source_key": "session_id", "is_mandatory": True},
            {"name": "Recording_ID", "label": "Rec", "data_type": "UUID", "required": True, "source_type": "session", "source_key": "recording_id", "is_mandatory": True},
            {"name": "Receiver_ID", "label": "RX", "data_type": "String", "required": True, "source_type": "session", "source_key": "receiver_id", "is_mandatory": True},
            {"name": "BSSID", "label": "BSSID", "data_type": "String", "required": True, "source_type": "wifi", "source_key": "bssid", "is_mandatory": True},
            {"name": "RSSI_dBm", "label": "RSSI", "data_type": "Float", "required": False, "source_type": "wifi", "source_key": "rssi_dbm", "is_mandatory": True},
            {"name": "Wall_Type", "label": "Wall", "data_type": "String", "required": True, "default_value": "Drywall", "source_type": "custom"},
        ],
    }
    prev = c.post("/api/schemas/preview", json=new_payload).json()
    assert prev["valid"] is True
    assert "Wall_Type" in prev["sample_csv"]

    created = c.post("/api/schemas", json=new_payload).json()
    sid = created["schema_id"]
    assert created["version"] == 1

    # Cannot delete mandatory field on update
    bad_update = json.loads(json.dumps(new_payload))
    bad_update["fields"] = [f for f in bad_update["fields"] if f["name"] != "BSSID"]
    r_bad = c.put(f"/api/schemas/{sid}", json=bad_update)
    assert r_bad.status_code == 400

    # Valid update bumps version and keeps immutable history
    good_update = json.loads(json.dumps(new_payload))
    good_update["fields"].append(
        {"name": "Distance_m", "label": "Distance", "data_type": "Float", "required": False, "default_value": 2.5, "source_type": "custom"}
    )
    updated = c.put(f"/api/schemas/{sid}", json=good_update).json()
    assert updated["version"] == 2
    versions = c.get(f"/api/schemas/{sid}/versions").json()
    assert [v["version"] for v in versions] == [2, 1]

    # Duplicate & delete unused
    dup = c.post(f"/api/schemas/{sid}/duplicate", json={}).json()
    assert dup["schema_id"] != sid
    assert c.delete(f"/api/schemas/{dup['schema_id']}").status_code == 200


def test_transmitter_mapping_refuses_silent_bssid_reassignment(live_stack):
    c = live_stack.client
    c.post("/api/devices/provision", json={"device_id": "rx-map"})

    r1 = c.put(
        "/api/devices/rx-map/networks/mapping",
        json={"bssid": "11:22:33:44:55:01", "ssid": "AP1", "transmitter_id": "TX1", "selected": True},
    )
    assert r1.status_code == 200

    # Attempting to map TX1 to a different BSSID without allow_reassign=True must fail with 409
    r2 = c.put(
        "/api/devices/rx-map/networks/mapping",
        json={"bssid": "11:22:33:44:55:99", "ssid": "AP_OTHER", "transmitter_id": "TX1", "selected": True},
    )
    assert r2.status_code == 409

    # Explicit allow_reassign=True succeeds
    r3 = c.put(
        "/api/devices/rx-map/networks/mapping",
        json={"bssid": "11:22:33:44:55:99", "ssid": "AP_OTHER", "transmitter_id": "TX1", "selected": True, "allow_reassign": True},
    )
    assert r3.status_code == 200


def test_security_auth_path_traversal_and_checksum_mismatch(live_stack):
    c = live_stack.client

    # Unauthenticated access rejected
    with httpx.Client(trust_env=False) as anon:
        unauth = anon.get(f"{live_stack.base_url}/api/devices")
        assert unauth.status_code == 401

    # Path traversal in storage browse & download rejected
    assert c.get("/api/storage/browse", params={"subdir": "../../etc"}).status_code == 403
    assert c.put("/api/storage/config", json={"destination_root": "C:/Windows/System32"}).status_code == 400

    # Device authentication & checksum mismatch rejection on upload
    prov = c.post("/api/devices/provision", json={"device_id": "rx-sec"}).json()

    # Wrong token rejected
    with httpx.Client(trust_env=False) as dev_cli:
        bad_init = dev_cli.post(
            f"{live_stack.base_url}/api/uploads/init",
            headers={"X-Device-ID": "rx-sec", "X-Device-Token": "wrong-token"},
            json={"recording_id": "r1", "session_id": "s1", "filename": "RSSI.csv", "expected_checksum": "0" * 64, "total_bytes": 10},
        )
        assert bad_init.status_code == 401

        # Create a session + recording so upload authorization succeeds, then test checksum mismatch rejection
        sess = c.post(
            "/api/sessions",
            json={
                "name": "Checksum Test Session",
                "selected_receivers": ["rx-sec"],
                "network_selections": {"rx-sec": [{"bssid": "11:22:33:44:55:66", "ssid": "AP"}]},
                "schema_id": "vtw-default-rssi-v1",
                "output_formats": ["CSV"],
            },
        ).json()
        # Insert recording directly via DB for upload test
        with live_stack.app.state.container.db_manager.session() as db:
            from app.database.models_orm import RecordingORM
            db.add(
                RecordingORM(
                    recording_id="rec-chk-1",
                    session_id=sess["session_id"],
                    device_id="rx-sec",
                    status="Stopped",
                    schema_version=1,
                )
            )
            db.flush()

        payload_bytes = b"Timestamp,SSID,BSSID\n2026-01-01T00:00:00,AP,11:22:33:44:55:66\n"
        wrong_sha = hashlib.sha256(b"corrupted").hexdigest()
        init_ok = dev_cli.post(
            f"{live_stack.base_url}/api/uploads/init",
            headers={"X-Device-ID": "rx-sec", "X-Device-Token": prov["device_token"]},
            json={
                "recording_id": "rec-chk-1",
                "session_id": sess["session_id"],
                "filename": "RSSI.csv",
                "format": "CSV",
                "expected_checksum": wrong_sha,
                "total_bytes": len(payload_bytes),
            },
        )
        assert init_ok.status_code == 200
        uid = init_ok.json()["upload_id"]
        dev_cli.put(
            f"{live_stack.base_url}/api/uploads/{uid}/chunk",
            params={"offset": 0},
            headers={"X-Device-ID": "rx-sec", "X-Device-Token": prov["device_token"], "Content-Type": "application/octet-stream"},
            content=payload_bytes,
        ).raise_for_status()
        comp_fail = dev_cli.post(
            f"{live_stack.base_url}/api/uploads/{uid}/complete",
            headers={"X-Device-ID": "rx-sec", "X-Device-Token": prov["device_token"]},
        )
        assert comp_fail.status_code == 422


def test_mqtt_acl_prevents_cross_device_control(live_stack):
    c = live_stack.client
    prov_a = c.post("/api/devices/provision", json={"device_id": "rx-acl-a"}).json()
    prov_b = c.post("/api/devices/provision", json={"device_id": "rx-acl-b"}).json()

    received_on_b = []

    def _on_msg(_client, _userdata, msg):
        received_on_b.append(msg.topic)

    # Connect receiver B legitimately to its own command topic
    client_b = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id="rx-acl-b")
    client_b.username_pw_set(prov_b["mqtt_username"], prov_b["mqtt_password"])
    client_b.on_message = _on_msg
    client_b.connect("127.0.0.1", live_stack.mqtt_port, 30)
    client_b.subscribe("vtw/devices/rx-acl-b/command", qos=1)
    client_b.loop_start()

    # Connect receiver A and attempt to publish a spoofed command to rx-acl-b
    client_a = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id="rx-acl-a")
    client_a.username_pw_set(prov_a["mqtt_username"], prov_a["mqtt_password"])
    client_a.connect("127.0.0.1", live_stack.mqtt_port, 30)
    client_a.loop_start()
    time.sleep(0.3)

    client_a.publish("vtw/devices/rx-acl-b/command", json.dumps({"action": "stop_recording"}), qos=1)
    time.sleep(0.4)

    client_a.loop_stop()
    client_a.disconnect()
    client_b.loop_stop()
    client_b.disconnect()

    assert len(received_on_b) == 0
