import threading
import requests
from src.application.telegram.config.settings import (
    BASE_API_URL,
    CHECKUP_INTERVAL_SECONDS,
    TELEGRAM_TOKEN,
)
from src.application.telegram.handlers.auth_handlers import (
    fetch_doctor,
    logged_doctors,
)

SERVICE_NAME = "CheckupMonitorService"


def send_telegram_message(chat_id: int, text: str) -> None:
    """Send a proactive message using Telegram HTTP API (thread-safe, no asyncio)."""
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": chat_id, "text": text}, timeout=5)
    except requests.RequestException as exc:
        print(f"[CheckupNotifier] Failed to send alert to {chat_id}: {exc}")


def _has_service(dt_doc: dict, service_name: str = SERVICE_NAME) -> bool:
    """Check whether a Digital Twin document has the target service registered."""
    services = dt_doc.get("services", [])
    if isinstance(services, dict):
        return service_name in services
    if isinstance(services, list):
        for item in services:
            if item == service_name:
                return True
            if isinstance(item, dict) and (
                item.get("name") == service_name or item.get("type") == service_name
            ):
                return True
    return False


def _find_checkup_dt_ids(db_service) -> list[str]:
    """Query MongoDB for all Digital Twin IDs that include CheckupMonitorService."""
    collections = db_service.db.list_collection_names()
    dt_collection = next(
        (name for name in ("digital_twins", "dts") if name in collections),
        None,
    )
    if not dt_collection:
        return []

    dt_ids = []
    for dt_doc in db_service.db[dt_collection].find({}):
        if _has_service(dt_doc):
            dt_ids.append(str(dt_doc["_id"]))
    return dt_ids


def _extract_patient_reports(payload: dict) -> list[dict]:
    """Extract patient checkup reports from the CheckupMonitorService API response."""
    result = payload.get("result", payload)
    if isinstance(result, dict):
        for key in ("patients", "reports", "results"):
            if isinstance(result.get(key), list):
                return result[key]
    elif isinstance(result, list):
        return result
    return []


def checkup_monitor_loop(
    db_service,
    stop_event: threading.Event,
    interval_seconds: int = CHECKUP_INTERVAL_SECONDS,
) -> None:
    """Periodically execute CheckupMonitorService on all relevant DTs and notify doctors."""
    notified_overdue: set[tuple[int, str]] = set()

    while not stop_event.wait(interval_seconds):
        if not logged_doctors:
            continue

        dt_ids = _find_checkup_dt_ids(db_service)
        if not dt_ids:
            continue

        # Aggregate checkup status for every monitored patient across all matching DTs
        reports_by_patient: dict[str, dict] = {}
        for dt_id in dt_ids:
            try:
                response = requests.get(
                    f"{BASE_API_URL}/api/dt-management/execute/{dt_id}/{SERVICE_NAME}",
                    timeout=5,
                )
                if response.status_code != 200:
                    continue
                for report in _extract_patient_reports(response.json()):
                    patient_id = report.get("patient_id") or report.get("_id")
                    if patient_id:
                        reports_by_patient[str(patient_id)] = report
            except requests.RequestException as exc:
                print(f"[CheckupNotifier] Error executing service on DT {dt_id}: {exc}")

        if not reports_by_patient:
            continue

        # Check every assigned patient for each logged-in doctor
        for chat_id, doctor_id in list(logged_doctors.items()):
            doctor = fetch_doctor(doctor_id)
            if not doctor:
                continue

            assigned_patients = doctor.get("data", {}).get("assigned_patients", [])

            for patient_id in assigned_patients:
                report = reports_by_patient.get(str(patient_id))
                if not report:
                    continue

                key = (chat_id, str(patient_id))
                needs_checkup = bool(report.get("needs_checkup", False))

                if needs_checkup:
                    if key not in notified_overdue:
                        minutes = report.get("minutes_since_last_visit", "N/A")
                        reason = report.get("reason") or report.get("status") or "Checkup overdue"
                        alert_text = (
                            f"CHECKUP ALERT - Patient {patient_id}\n"
                            f"Status: {reason}\n"
                            f"Minutes since last visit: {minutes}\n"
                            f"Use /vitals {patient_id} or /visits {patient_id} for details."
                        )
                        send_telegram_message(chat_id, alert_text)
                        notified_overdue.add(key)
                else:
                    # Reset alert flag once the doctor scans the RFID badge
                    notified_overdue.discard(key)


def start_checkup_notifier(
    db_service,
    interval_seconds: int = CHECKUP_INTERVAL_SECONDS,
) -> tuple[threading.Thread, threading.Event]:
    """Start the background checkup monitoring daemon thread."""
    stop_event = threading.Event()
    thread = threading.Thread(
        target=checkup_monitor_loop,
        args=(db_service, stop_event, interval_seconds),
        daemon=True,
        name="CheckupNotifierThread",
    )
    thread.start()
    return thread, stop_event