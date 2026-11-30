from telegram import Update
from telegram.ext import ContextTypes


async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for the /start command."""
    await update.message.reply_text(
        "Hello! Welcome to the E-Hospital Doctor Assistant.\n"
        "Use /login <doctor_id> <license_number> to authenticate.\n"
        "Use /help to view all available commands."
    )


async def help_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for the /help command."""
    help_text = (
        "Available commands:\n\n"
        "Authentication:\n"
        "/start - Start the bot\n"
        "/help - Show this help message\n"
        "/login <doctor_id> <license_number> - Login as a doctor\n"
        "/logout - Close your session\n\n"
        "Patient Monitoring (logged-in doctors only):\n"
        "/patients - List your assigned patients\n"
        "/profile <patient_id> - View patient profile\n"
        "/vitals <patient_id> - View latest vital measurements\n"
        "/visits <patient_id> - View latest recorded visits"
    )
    await update.message.reply_text(help_text)


async def echo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Fallback handler for unrecognized text messages."""
    await update.message.reply_text(
        "Unknown command. Use /help to see the available commands."
    )