"""Entrypoint for the standalone Vision Through WiFi Receiver Agent (GUI and CLI)."""

from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path

# Allow running as `python main.py` directly from receiver_agent/
ROOT_DIR = Path(__file__).resolve().parent
if not getattr(sys, "frozen", False) and str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv

from agent.agent import ReceiverAgent
from agent.config import AgentConfig, default_config_path, get_app_dir
from agent.gui import configure_agent_logging, launch_gui


def configure_logging(config: AgentConfig) -> None:
    configure_agent_logging(config)


def run_headless(config_path: str | None) -> None:
    if config_path:
        config = AgentConfig.from_file(Path(config_path))
    else:
        default_cfg = default_config_path()
        config = AgentConfig.from_file(default_cfg) if default_cfg.exists() else AgentConfig.from_env()
    configure_logging(config)

    agent = ReceiverAgent(config)

    def _shutdown(*_):
        agent.stop()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    agent.start()
    try:
        agent.wait_forever()
    finally:
        agent.stop()


def main() -> None:
    load_dotenv(dotenv_path=get_app_dir() / ".env")
    parser = argparse.ArgumentParser(description="Vision Through WiFi Receiver Agent")
    parser.add_argument("--config", type=str, default=None, help="Path to device agent_config.json")
    parser.add_argument("--gui", action="store_true", help="Force launch the configuration & runtime GUI")
    parser.add_argument("--headless", action="store_true", help="Run in headless CLI/service mode without GUI")
    args = parser.parse_args()

    if args.gui or (not args.headless and args.config is None):
        launch_gui(config_path=Path(args.config) if args.config else None)
        return

    run_headless(args.config)


if __name__ == "__main__":
    main()
