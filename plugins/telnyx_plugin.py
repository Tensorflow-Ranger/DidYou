"""
Telnyx voice-call plugin (TeXML). Drop-in alternative to TwilioCallPlugin.

Telnyx TeXML is TwiML-compatible, so the existing /voice and /handle-input
webhooks in server.py are reused unchanged. Only the call-creation request differs.
"""
import logging
import re
from typing import Optional

import requests
from base64 import urlsafe_b64encode

from config import Config
from plugins import PlatformPlugin

logger = logging.getLogger(__name__)

_E164 = re.compile(r"^\+[1-9]\d{6,14}$")


class TelnyxCallPlugin(PlatformPlugin):
    """Places reminder calls through Telnyx TeXML. Channel name: 'call'."""

    def __init__(self, config: Config) -> None:
        self._api_key = config.TELNYX_API_KEY
        self._phone = config.TELNYX_PHONE
        self._connection_id = config.TELNYX_CONNECTION_ID
        self._base_url = config.BASE_URL
        self._running = False

    @property
    def name(self) -> str:
        return "telnyx_call"

    @property
    def channel_name(self) -> str:
        return "call"

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self) -> None:
        if not (self._api_key and self._phone and self._connection_id):
            raise ValueError("TELNYX_API_KEY, TELNYX_PHONE and TELNYX_CONNECTION_ID must be set")
        self._running = True
        logger.info("Telnyx call plugin started (TeXML)")

    def stop(self) -> None:
        self._running = False

    def send_message(self, target: str, message: str, **kwargs) -> Optional[str]:
        """Start a voice call to target. Returns the call SID, or None on failure."""
        if not _E164.match(target or ""):
            logger.error("Invalid phone for Telnyx: target does not match E.164 format")
            return None

        task_id = kwargs.get("task_id")
        if not self._base_url or not task_id:
            logger.error("Cannot make call: BASE_URL or task_id missing")
            return None

        try:
            resp = requests.post(
                f"https://api.telnyx.com/v2/texml/calls/{self._connection_id}",
                data={
                    "To": target,
                    "From": self._phone,
                    "Url": f"{self._base_url}/voice?task_id={task_id}&msg={urlsafe_b64encode((kwargs.get('task_text') or '').encode()).decode()}",
                    "StatusCallback": f"{self._base_url}/call-status?task_id={task_id}",
                    "StatusCallbackEvent": "completed",
                },
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=10,
            )
            if resp.status_code in (200, 201):
                sid = resp.json().get("call_sid")
                logger.info(f"Telnyx call initiated to ***{target[-4:]}: {sid}")
                return sid or "telnyx-call"
            logger.error(f"Telnyx call failed: {resp.status_code} {resp.text[:300]}")
            return None
        except Exception as e:
            logger.error(f"Error making Telnyx call: {e}")
            return None
