"""Central Controller FastAPI Application Factory and Lifecycle Management."""

from __future__ import annotations

import asyncio
import logging
import threading
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import audit, auth, devices, networks, processing, room_profiles, schemas, sessions, storage, uploads, ws
from app.core.config import Settings, get_settings
from app.core.logging_config import install_token_redaction_filters, setup_logging
from app.core.security import LoginAttemptThrottler, hash_password
from app.database.connection import DatabaseManager
from app.database.repositories.command_repo import UserRepository
from app.mqtt.broker_client import ControllerMQTTClient
from app.mqtt.embedded_broker import AsyncMQTTBroker, CredentialStore
from app.services.audit_service import AuditService
from app.services.communication_manager import CommunicationManager
from app.services.device_manager import DeviceManager
from app.services.network_manager import NetworkManager
from app.services.processing_manager import ProcessingManager
from app.services.quality_checker import QualityCheckerService
from app.services.room_profile_manager import RoomProfileManager
from app.services.schema_manager import SchemaManager
from app.services.session_manager import SessionManager
from app.services.storage_manager import StorageManager
from app.services.upload_manager import UploadManager
from app.services.websocket_manager import WebSocketManager

logger = logging.getLogger("vtw.controller.main")


class ServiceContainer:
    """Wires all Controller services and repositories cleanly."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.db_manager = DatabaseManager(settings.database_url)
        self.db_manager.create_tables()

        self.user_repo = UserRepository()
        self.state_lock = threading.RLock()
        self._setup_lock = threading.Lock()
        self._login_throttler = LoginAttemptThrottler(window_seconds=60.0, max_failures=5, max_keys=4096)
        self.ws_manager = WebSocketManager()
        self.audit_service = AuditService(self.db_manager)
        self.schema_manager = SchemaManager(self.db_manager)
        self.storage_manager = StorageManager(self.db_manager, settings)
        self.device_manager = DeviceManager(
            self.db_manager, settings, self.ws_manager, state_lock=self.state_lock
        )
        self.network_manager = NetworkManager(self.db_manager, self.ws_manager)
        self.upload_manager = UploadManager(
            self.db_manager, settings, self.storage_manager, self.ws_manager
        )
        self.mqtt_client = ControllerMQTTClient(
            host="127.0.0.1" if (settings.mqtt_embedded and settings.mqtt_host == "0.0.0.0") else settings.mqtt_host,
            port=settings.mqtt_port,
            username=settings.mqtt_username,
            password=settings.mqtt_password,
        )
        self.comm_manager = CommunicationManager(
            self.db_manager,
            settings,
            self.mqtt_client,
            self.device_manager,
            self.network_manager,
            self.ws_manager,
            state_lock=self.state_lock,
        )
        self.device_manager.set_comm_manager(self.comm_manager)
        self.session_manager = SessionManager(
            self.db_manager,
            self.schema_manager,
            self.storage_manager,
            self.comm_manager,
            self.ws_manager,
        )
        self.processing_manager = ProcessingManager(
            self.db_manager,
            settings,
            self.storage_manager,
            self.ws_manager,
        )
        self.room_profile_manager = RoomProfileManager(self.db_manager)
        self.quality_checker = QualityCheckerService(
            self.db_manager,
            settings,
            self.storage_manager,
        )

    def bootstrap(self) -> None:
        self.schema_manager.seed_defaults()
        self.processing_manager.seed_defaults()
        if self.settings.initial_admin_username and self.settings.initial_admin_password:
            with self.db_manager.session() as db:
                if self.user_repo.count(db) == 0:
                    self.user_repo.create(
                        db,
                        username=self.settings.initial_admin_username,
                        password_hash=hash_password(self.settings.initial_admin_password),
                        role="admin",
                    )
                    logger.info("Seeded initial admin user '%s' from environment.", self.settings.initial_admin_username)


async def _background_monitor(container: ServiceContainer, stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            await container.device_manager.sweep_stale_heartbeats()
            await container.comm_manager.sweep_command_timeouts()
        except Exception as exc:
            logger.error("Background monitor error: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            continue


def create_app(custom_settings: Optional[Settings] = None) -> FastAPI:
    setup_logging()
    install_token_redaction_filters()
    settings = custom_settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        install_token_redaction_filters()
        container = ServiceContainer(settings)
        container.bootstrap()
        app.state.container = container

        loop = asyncio.get_running_loop()
        container.processing_manager.set_event_loop(loop)
        embedded_broker: Optional[AsyncMQTTBroker] = None
        if settings.mqtt_enabled and settings.mqtt_embedded:
            store = CredentialStore(settings.mqtt_credentials_file)
            embedded_broker = AsyncMQTTBroker(
                host=settings.mqtt_bind_host,
                port=settings.mqtt_port,
                store=store,
            )
            try:
                await embedded_broker.start()
            except OSError as exc:
                logger.error(
                    "Failed to bind embedded MQTT broker on %s:%s (%s). "
                    "Another MQTT broker (e.g. previous broker.py or Mosquitto) is already using port %s. "
                    "Stop the other broker process, or set VTW_MQTT_EMBEDDED=false to use the external broker.",
                    settings.mqtt_bind_host,
                    settings.mqtt_port,
                    exc,
                    settings.mqtt_port,
                )
                raise

        if settings.mqtt_enabled:
            container.mqtt_client.start(loop, container.comm_manager.handle_mqtt_message)

        stop_event = asyncio.Event()
        monitor_task = asyncio.create_task(_background_monitor(container, stop_event))
        logger.info("Central Controller started on %s:%s", settings.host, settings.port)
        try:
            yield
        finally:
            stop_event.set()
            await monitor_task
            container.processing_manager.shutdown()
            if settings.mqtt_enabled:
                container.mqtt_client.stop()
            if embedded_broker is not None:
                await embedded_broker.stop()
            container.db_manager.close()
            logger.info("Central Controller shut down cleanly.")

    app = FastAPI(
        title=settings.app_name,
        version=settings.version,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=("*" not in settings.cors_origins),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health_check():
        c: ServiceContainer = app.state.container
        return {
            "status": "ok",
            "version": settings.version,
            "mqtt_connected": c.mqtt_client.is_connected,
        }

    app.include_router(auth.router)
    app.include_router(devices.router)
    app.include_router(networks.router)
    app.include_router(schemas.router)
    app.include_router(sessions.router)
    app.include_router(uploads.router)
    app.include_router(storage.router)
    app.include_router(processing.router)
    app.include_router(room_profiles.router)
    app.include_router(audit.router)
    app.include_router(ws.router)

    return app


app = create_app()
