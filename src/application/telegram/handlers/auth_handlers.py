import requests
from telegram import Update
from telegram.ext import ContextTypes
from src.application.telegram.config.settings import BASE_API_URL

# Maps Telegram chat_id -> authenticated doctor_id
logged_doctors = {}


def check_auth(chat_id: int) -> bool:
    """Return True if the Telegram chat is authenticated as a doctor."""
    return chat_id in logged_doctors


def fetch_doctor(doctor_id: str) -> dict | None:
    """Retrieve doctor details from the existing E-Hospital REST API."""
    try:
        response = requests.get(
            f"{BASE_API_URL}/api/hospital/doctors/{doctor_id}",
            timeout=5,
        )
        if response.status_code != 200:
            return None

        payload = response.json()

        # Handle list responses (e.g. from query_drs)
        if isinstance(payload, list):
            return payload[0] if payload else None

        if isinstance(payload, dict):
            if "doctor" in payload:
                return payload["doctor"] or None
            # Unwrap {"status": "success", "data": {<dr_document>}} without touching DR.data
            if "profile" not in payload and isinstance(payload.get("data"), dict):
                return payload["data"]
            return payload

        return None
    except requests.RequestException as exc:
        print(f"[Auth] Error fetching doctor {doctor_id}: {exc}")
        return None


async def login_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for /login <doctor_id> <license_number>."""
    if len(context.args) != 2:
        await update.message.reply_text(
            "Usage: /login <doctor_id> <license_number>\n"
            "Example: /login DOC001 LIC-12345"
        )
        return

    doctor_id, license_number = context.args[0], context.args[1]
    doctor = fetch_doctor(doctor_id)

    if not doctor:
        await update.message.reply_text(f"Doctor '{doctor_id}' not found.")
        return

    stored_license = str(doctor.get("profile", {}).get("license_number", ""))
    if stored_license != license_number:
        await update.message.reply_text("Invalid license number.")
        return

    chat_id = update.effective_chat.id
    logged_doctors[chat_id] = doctor_id

    doctor_name = doctor.get("profile", {}).get("name", doctor_id)
    assigned_patients = doctor.get("data", {}).get("assigned_patients", [])
    patients_text = (
        "\n".join(f"- {pid}" for pid in assigned_patients)
        if assigned_patients
        else "No patients assigned yet."
    )

    await update.message.reply_text(
        f"Login successful! Welcome Dr. {doctor_name}.\n\n"
        f"Your assigned patients:\n{patients_text}\n\n"
        "Automatic checkup alerts are now active for your patients."
    )


async def logout_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for /logout."""
    chat_id = update.effective_chat.id
    if chat_id in logged_doctors:
        del logged_doctors[chat_id]
        await update.message.reply_text(
            "You have been logged out. Automatic alerts paused."
        )
    else:
        await update.message.reply_text("You are not logged in.")