import asyncio
import nest_asyncio
from flask import Flask
from flask_cors import CORS
from pyngrok import ngrok
from pyngrok.exception import PyngrokNgrokError
from telegram.ext import Application, CommandHandler, MessageHandler, filters

from src.virtualization.digital_replica.schema_registry import SchemaRegistry
from src.services.database_service import DatabaseService
from src.digital_twin.dt_factory import DTFactory
from src.application.api import register_api_blueprints
from config.config_loader import ConfigLoader

# --- Existing E-Hospital imports (keep exact names from your E-Hospital branch) ---
from src.application.e_hospital_api import register_e_hospital_blueprint
from src.application.mqtt_handler import HospitalMQTTHandler
# ----------------------------------------------------------------------------------

# --- Step 8: Telegram Doctor Interface imports ---
from src.application.telegram.config.settings import (
    TELEGRAM_TOKEN,
    NGROK_TOKEN,
    SERVER_HOST,
    SERVER_PORT,
    WEBHOOK_PATH,
)
from src.application.telegram.routes.webhook_routes import webhook, init_routes
from src.application.telegram.checkup_notifier import start_checkup_notifier
from src.application.telegram.handlers.base_handlers import (
    start_handler,
    help_handler,
    echo_handler,
)
from src.application.telegram.handlers.auth_handlers import (
    login_handler,
    logout_handler,
)
from src.application.telegram.handlers.patient_handlers import (
    patients_handler,
    profile_handler,
    vitals_handler,
    visits_handler,
)

nest_asyncio.apply()


class FlaskServer:
    def __init__(self):
        self.app = Flask(__name__)
        CORS(self.app)
        self.loop = None
        self.telegram_app = None
        self.public_url = None
        self.notifier_stop_event = None
        self._init_components()
        self._register_blueprints()

    def _init_components(self):
        """Initialize all required components and store them in app config."""
        schema_registry = SchemaRegistry()
        schema_registry.load_schema("doctor", "src/virtualization/templates/doctor.yaml")
        schema_registry.load_schema("patient", "src/virtualization/templates/patient.yaml")
        schema_registry.load_schema("room", "src/virtualization/templates/room.yaml")

        db_config = ConfigLoader.load_database_config()
        connection_string = ConfigLoader.build_connection_string(db_config)

        db_service = DatabaseService(
            connection_string=connection_string,
            db_name=db_config["settings"]["name"],
            schema_registry=schema_registry,
        )
        db_service.connect()

        dt_factory = DTFactory(db_service, schema_registry)

        self.app.config["SCHEMA_REGISTRY"] = schema_registry
        self.app.config["DB_SERVICE"] = db_service
        self.app.config["DT_FACTORY"] = dt_factory

        # Existing E-Hospital MQTT handler (keep your existing constructor arguments)
        mqtt_handler = HospitalMQTTHandler(self.app)
        mqtt_handler.start()
        self.app.config["MQTT_HANDLER"] = mqtt_handler

    def _register_blueprints(self):
        """Register all API blueprints."""
        register_api_blueprints(self.app)
        register_e_hospital_blueprint(self.app)
        self.app.register_blueprint(webhook)

    def _setup_telegram_handlers(self, application: Application):
        """Register all Telegram bot command and message handlers."""
        application.add_handler(CommandHandler("start", start_handler))
        application.add_handler(CommandHandler("help", help_handler))
        application.add_handler(CommandHandler("login", login_handler))
        application.add_handler(CommandHandler("logout", logout_handler))
        application.add_handler(CommandHandler("patients", patients_handler))
        application.add_handler(CommandHandler("profile", profile_handler))
        application.add_handler(CommandHandler("vitals", vitals_handler))
        application.add_handler(CommandHandler("visits", visits_handler))
        application.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, echo_handler)
        )

    def run(self, host=SERVER_HOST, port=SERVER_PORT, debug=True, use_reloader=False):
        """Run the Flask server with Telegram webhook, ngrok tunnel, and checkup notifier."""
        try:
            # Initialize persistent event loop and Telegram Application
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)

            self.telegram_app = Application.builder().token(TELEGRAM_TOKEN).build()
            self._setup_telegram_handlers(self.telegram_app)

            self.loop.run_until_complete(self.telegram_app.initialize())
            self.loop.run_until_complete(self.telegram_app.start())

            # Configure ngrok tunnel and Telegram webhook
            try:
                ngrok.set_auth_token(NGROK_TOKEN)
            except PyngrokNgrokError as exc:
                if "already set" not in str(exc).lower():
                    raise

            self.public_url = ngrok.connect(port).public_url
            webhook_url = f"{self.public_url}{WEBHOOK_PATH}"
            print(f"Webhook URL: {webhook_url}")
            self.loop.run_until_complete(self.telegram_app.bot.set_webhook(webhook_url))

            init_routes(self.telegram_app, self.loop)

            # Start background thread polling CheckupMonitorService for all DTs in MongoDB
            _, self.notifier_stop_event = start_checkup_notifier(
                self.app.config["DB_SERVICE"]
            )

            # Keep threaded=True (internal HTTP calls) and use_reloader=False (single ngrok/MQTT)
            self.app.run(
                host=host,
                port=port,
                debug=debug,
                threaded=True,
                use_reloader=use_reloader,
            )
        finally:
            if self.notifier_stop_event:
                self.notifier_stop_event.set()
            if self.public_url:
                ngrok.disconnect(self.public_url)
            if self.telegram_app and self.loop:
                if self.telegram_app.running:
                    self.loop.run_until_complete(self.telegram_app.stop())
                self.loop.run_until_complete(self.telegram_app.shutdown())
            if self.loop and not self.loop.is_closed():
                self.loop.close()
            if "MQTT_HANDLER" in self.app.config:
                self.app.config["MQTT_HANDLER"].stop()
            if "DB_SERVICE" in self.app.config:
                self.app.config["DB_SERVICE"].disconnect()


if __name__ == "__main__":
    server = FlaskServer()
    server.run()