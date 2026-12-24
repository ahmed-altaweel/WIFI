"""Canonical MQTT topic builders and parsers for Vision Through WiFi."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

PREFIX = "vtw/devices"
SUBSCRIBE_ALL_DEVICES = f"{PREFIX}/+/+"


def device_command_topic(device_id: str) -> str:
    return f"{PREFIX}/{device_id}/command"


def device_register_topic(device_id: str) -> str:
    return f"{PREFIX}/{device_id}/register"


def device_heartbeat_topic(device_id: str) -> str:
    return f"{PREFIX}/{device_id}/heartbeat"


def device_status_topic(device_id: str) -> str:
    return f"{PREFIX}/{device_id}/status"


def device_scan_results_topic(device_id: str) -> str:
    return f"{PREFIX}/{device_id}/scan_results"


def device_ack_topic(device_id: str) -> str:
    return f"{PREFIX}/{device_id}/ack"


def device_events_topic(device_id: str) -> str:
    return f"{PREFIX}/{device_id}/events"


@dataclass
class ParsedDeviceTopic:
    device_id: str
    channel: str


def parse_device_topic(topic: str) -> Optional[ParsedDeviceTopic]:
    parts = topic.split("/")
    if len(parts) != 4 or parts[0] != "vtw" or parts[1] != "devices":
        return None
    return ParsedDeviceTopic(device_id=parts[2], channel=parts[3])
