import requests
from telegram import Update
from telegram.ext import ContextTypes
from src.application.telegram.config.settings import BASE_API_URL
from src.application.telegram.handlers.auth_handlers import (
    check_auth,
    fetch_doctor,
    logged_doctors,
)

MEASURE_UNITS = {
    "temperature": "°C",
    "body_temperature": "°C",
    "humidity": "%",
}


def _authorize_patient_access(chat_id: int, patient_id: str) -> tuple[bool, str]:
    """Verify the doctor is logged in and assigned to the requested patient."""
    if not check_auth(chat_id):
        return False, "Please login first using /login <doctor_id> <license_number>."

    doctor_id = logged_doctors[chat_id]
    doctor = fetch_doctor(doctor_id)
    if not doctor:
        return False, "Unable to retrieve your doctor profile from the server."

    assigned = doctor.get("data", {}).get("assigned_patients", [])
    if patient_id not in assigned:
        return False, f"Access denied: patient '{patient_id}' is not assigned to you."

    return True, ""


def _extract_list(payload, candidate_keys: tuple[str, ...]) -> list:
    """Extract a list of records from list or dict API responses (including nested data)."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in candidate_keys:
            if isinstance(payload.get(key), list):
                return payload[key]
        nested = payload.get("data")
        if isinstance(nested, dict):
            for key in candidate_keys:
                if isinstance(nested.get(key), list):
                    return nested[key]
        return next((v for v in payload.values() if isinstance(v, list)), [])
    return []


async def patients_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for /patients - list all patients assigned to the logged-in doctor."""
    chat_id = update.effective_chat.id
    if not check_auth(chat_id):
        await update.message.reply_text(
            "Please login first using /login <doctor_id> <license_number>."
        )
        return

    doctor = fetch_doctor(logged_doctors[chat_id])
    if not doctor:
        await update.message.reply_text("Error retrieving assigned patients.")
        return

    assigned = doctor.get("data", {}).get("assigned_patients", [])
    if not assigned:
        await update.message.reply_text("You currently have no assigned patients.")
        return

    lines = "\n".join(f"- {pid}" for pid in assigned)
    await update.message.reply_text(f"Your assigned patients:\n{lines}")


async def profile_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for /profile <patient_id>."""
    if len(context.args) != 1:
        await update.message.reply_text("Usage: /profile <patient_id>")
        return

    patient_id = context.args[0]
    authorized, error_msg = _authorize_patient_access(update.effective_chat.id, patient_id)
    if not authorized:
        await update.message.reply_text(error_msg)
        return

    try:
        response = requests.get(
            f"{BASE_API_URL}/api/hospital/patients/{patient_id}",
            timeout=5,
        )
        if response.status_code != 200:
            await update.message.reply_text(f"Patient '{patient_id}' not found.")
            return

        payload = response.json()
        if isinstance(payload, list):
            patient = payload[0] if payload else {}
        elif isinstance(payload, dict):
            patient = payload.get("patient", payload)
        else:
            patient = {}

        profile = patient.get("profile", {})
        metadata = patient.get("metadata", {})
        emergency = profile.get("emergency_contact", {})

        full_name = f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip() or "N/A"
        emergency_rel = emergency.get("relationship", "")
        emergency_info = emergency.get("name", "N/A")
        if emergency_rel:
            emergency_info += f" ({emergency_rel})"
        if emergency.get("phone"):
            emergency_info += f" - {emergency['phone']}"

        text = (
            f"Patient Profile ({patient_id})\n"
            f"Name: {full_name}\n"
            f"Birth Date: {profile.get('birth_date', 'N/A')}\n"
            f"Gender: {profile.get('gender', 'N/A')}\n"
            f"Blood Type: {profile.get('blood_type', 'N/A')}\n"
            f"Room: {metadata.get('current_room_id', 'N/A')}\n"
            f"Status: {metadata.get('status', 'N/A')}\n"
            f"Emergency Contact: {emergency_info}"
        )
        await update.message.reply_text(text)
    except requests.RequestException as exc:
        await update.message.reply_text(f"Error contacting server: {exc}")


async def vitals_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for /vitals <patient_id> - show latest vital/environmental readings."""
    if len(context.args) != 1:
        await update.message.reply_text("Usage: /vitals <patient_id>")
        return

    patient_id = context.args[0]
    authorized, error_msg = _authorize_patient_access(update.effective_chat.id, patient_id)
    if not authorized:
        await update.message.reply_text(error_msg)
        return

    try:
        response = requests.get(
            f"{BASE_API_URL}/api/hospital/patients/{patient_id}/vitals",
            timeout=5,
        )
        if response.status_code != 200:
            await update.message.reply_text(f"Unable to fetch vitals for '{patient_id}'.")
            return

        readings = _extract_list(
            response.json(),
            ("measurements", "vitals", "data"),
        )
        if not readings:
            await update.message.reply_text(f"No vital measurements recorded for {patient_id}.")
            return

        latest = readings[-5:]
        lines = [f"Latest vitals for {patient_id}:"]
        for item in latest:
            m_type = item.get("measure_type") or item.get("type") or "metric"
            value = item.get("value", "N/A")
            unit = item.get("unit") or MEASURE_UNITS.get(m_type, "")
            ts = item.get("timestamp", "")
            value_str = f"{value} {unit}".strip()
            lines.append(
                f"- {m_type}: {value_str} ({ts})" if ts else f"- {m_type}: {value_str}"
            )

        await update.message.reply_text("\n".join(lines))
    except requests.RequestException as exc:
        await update.message.reply_text(f"Error contacting server: {exc}")


async def visits_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for /visits <patient_id> - show latest RFID-logged doctor visits."""
    if len(context.args) != 1:
        await update.message.reply_text("Usage: /visits <patient_id>")
        return

    patient_id = context.args[0]
    authorized, error_msg = _authorize_patient_access(update.effective_chat.id, patient_id)
    if not authorized:
        await update.message.reply_text(error_msg)
        return

    try:
        response = requests.get(
            f"{BASE_API_URL}/api/hospital/patients/{patient_id}/visits",
            timeout=5,
        )
        if response.status_code != 200:
            await update.message.reply_text(f"Unable to fetch visits for '{patient_id}'.")
            return

        visits = _extract_list(
            response.json(),
            ("doctor_visits", "visits", "data"),
        )
        if not visits:
            await update.message.reply_text(f"No visits recorded for {patient_id}.")
            return

        latest = visits[-5:]
        lines = [f"Latest visits for {patient_id}:"]
        for visit in latest:
            doc = visit.get("doctor_id", "unknown")
            ts = visit.get("timestamp", "N/A")
            notes = visit.get("notes", "")
            entry = f"- Doctor {doc} at {ts}"
            if notes:
                entry += f" ({notes})"
            lines.append(entry)

        await update.message.reply_text("\n".join(lines))
    except requests.RequestException as exc:
        await update.message.reply_text(f"Error contacting server: {exc}")