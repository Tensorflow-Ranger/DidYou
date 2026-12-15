"""
Flask server - Twilio voice/SMS webhooks only.
Slimmed down from the original 768-line server.py.
parse_reminder moved to parser.py, WhatsApp moved to plugins/whatsapp_plugin.py.
"""
from flask import Flask, request, abort
from functools import wraps
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import logging
import traceback
import base64
import os

from config import load_config
from db import (
    get_task,
    complete_task,
    log_call,
    snooze_task,
)
from scheduler import get_next_interval

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

_config = load_config()
# Twilio's signature check can't validate Telnyx webhooks (different scheme), so it is
# skipped when Telnyx handles the calls. TODO: verify Telnyx's Ed25519 signature instead.
TWILIO_AUTH_TOKEN = None if _config.VOICE_PROVIDER == "telnyx" else _config.TWILIO_AUTH_TOKEN
DEBUG_MODE = os.getenv("FLASK_DEBUG", "false").lower() == "true"


@app.before_request
def log_request():
    """Log all incoming requests for debugging."""
    logger.info(f">>> {request.method} {request.path}")
    logger.debug(f"    Args: {dict(request.args)}")
    logger.debug(f"    Form: {dict(request.form)}")


def validate_twilio_request(f):
    """Validate incoming requests are genuinely from Twilio (HMAC-SHA1)."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if DEBUG_MODE:
            return f(*args, **kwargs)

        if not TWILIO_AUTH_TOKEN:
            logger.warning("TWILIO_AUTH_TOKEN not set, skipping validation")
            return f(*args, **kwargs)

        try:
            from twilio.request_validator import RequestValidator
            validator = RequestValidator(TWILIO_AUTH_TOKEN)
        except ImportError:
            logger.warning("twilio package not installed, skipping validation")
            return f(*args, **kwargs)

        url = request.url
        if request.headers.get('X-Forwarded-Proto') == 'https':
            url = url.replace('http://', 'https://', 1)

        signature = request.headers.get('X-Twilio-Signature', '')

        if validator.validate(url, request.form, signature):
            return f(*args, **kwargs)
        else:
            logger.error(f"Invalid Twilio signature for {request.path}")
            abort(403)

    return decorated_function


# ============================================================================
# Voice Call Endpoints
# ============================================================================

def _decode_msg(encoded):
    """Decode the base64url task text the call plugins put in the /voice URL (survives signature checks)."""
    if not encoded:
        return None
    try:
        return base64.urlsafe_b64decode(encoded.encode()).decode() or None
    except Exception:
        return None


@app.route("/voice", methods=["GET", "POST"])
@validate_twilio_request
def voice():
    """Initial voice prompt when call is answered."""
    try:
        from twilio.twiml.voice_response import VoiceResponse, Gather
    except ImportError:
        return "Twilio not installed", 500

    task_id = request.args.get("task_id")
    logger.info(f"Voice endpoint called for task_id={task_id}")

    try:
        task = get_task(int(task_id)) if task_id else None
        # One-time tasks are deleted once the call is placed, so fall back to the text passed in the URL
        task_message = (task["message"] if task else None) or _decode_msg(request.args.get("msg")) or "your task"

        response = VoiceResponse()
        # Outside the Gather so nothing on the line can cut the task name off
        response.say(f"Reminder: {task_message}.", voice="Polly.Joanna-Neural")
        # Keypad only: speech recognition picked up noise and the prompt itself, overriding keypresses
        gather = Gather(
            num_digits=1,
            input="dtmf",
            timeout=8,
            action=f"/handle-input?task_id={task_id}",
        )
        gather.say(
            "Press 1 if you completed it. "
            "Press 2 to be reminded later.",
            voice="Polly.Joanna-Neural"
        )
        response.append(gather)
        # Reached only when nothing was pressed
        response.redirect(f"/handle-input?task_id={task_id}", method="POST")

        return str(response), 200, {'Content-Type': 'text/xml'}

    except Exception as e:
        logger.error(f"Error in /voice: {e}")
        logger.error(traceback.format_exc())
        from twilio.twiml.voice_response import VoiceResponse as VR
        response = VR()
        response.say("Sorry, there was an error. Please try again later.")
        return str(response), 200, {'Content-Type': 'text/xml'}


@app.route("/handle-input", methods=["POST"])
@validate_twilio_request
def handle_input():
    """Handle keypad input from the call."""
    try:
        from twilio.twiml.voice_response import VoiceResponse
    except ImportError:
        return "Twilio not installed", 500

    task_id = request.args.get("task_id")
    digit = request.form.get("Digits")

    logger.info(f"Handle-input for task_id={task_id}, digit={digit}")

    try:
        response = VoiceResponse()
        task_complete = digit == "1"

        if task_complete and task_id:
            is_recurring, next_time, streak = complete_task(int(task_id))
            if is_recurring:
                response.say(
                    f"Great job! That's a {streak} day streak! I'll remind you again {next_time}.",
                    voice="Polly.Joanna-Neural"
                )
            else:
                response.say(
                    "Great job! Task marked as complete. Have a wonderful day!",
                    voice="Polly.Joanna-Neural"
                )
            log_call(int(task_id), "", "call", "completed_by_user")
        else:
            reply = "No problem." if digit else "I didn't hear anything."
            response.say(f"{reply} I'll remind you again later.", voice="Polly.Joanna-Neural")
            task = get_task(int(task_id)) if task_id else None
            if task:
                minutes = get_next_interval(task["attempts"] or 0)
                snooze_task(task["id"], datetime.now(ZoneInfo(_config.DEFAULT_TIMEZONE)) + timedelta(minutes=minutes))
                log_call(task["id"], "", "call", "snoozed" if digit else "no_input")

        return str(response), 200, {'Content-Type': 'text/xml'}

    except Exception as e:
        logger.error(f"Error in /handle-input: {e}")
        response = VoiceResponse()
        response.say("Sorry, there was an error processing your response.")
        return str(response), 200, {'Content-Type': 'text/xml'}


@app.route("/amd-status", methods=["POST"])
@validate_twilio_request
def amd_status():
    """Handle Answering Machine Detection callback."""
    task_id = request.args.get("task_id")
    answered_by = request.form.get("AnsweredBy", "unknown")
    call_sid = request.form.get("CallSid")

    logger.info(f"AMD status for task_id={task_id}: {answered_by}")
    if task_id:
        log_call(int(task_id), "", "call", f"amd:{answered_by}", call_sid)

    return "", 200


@app.route("/call-status", methods=["POST"])
@validate_twilio_request
def call_status():
    """Handle call status callbacks."""
    task_id = request.args.get("task_id")
    status = request.form.get("CallStatus")
    call_sid = request.form.get("CallSid")

    logger.info(f"Call status for task_id={task_id}: {status}")
    if task_id:
        log_call(int(task_id), "", "call", f"status:{status}", call_sid)

    return "", 200


@app.route("/message-status", methods=["POST"])
@validate_twilio_request
def message_status():
    """Handle SMS status callbacks."""
    message_sid = request.form.get("MessageSid")
    status = request.form.get("MessageStatus")
    logger.info(f"SMS status: {message_sid} -> {status}")
    return "", 200


@app.route("/health", methods=["GET"])
def health():
    """Health check endpoint."""
    return {"status": "ok"}, 200
