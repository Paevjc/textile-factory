"""Optional phone alert. The caller checks session consent before sending."""
import os
import re

import httpx

MESSAGE = "Grinch mode: An unfamiliar hand may have removed clothing. Check Scan."


def _settings():
    """Keep routing and credentials in the server environment only."""
    topic = os.getenv("TEXTILE_GRINCH_NTFY_TOPIC", "")
    token = os.getenv("TEXTILE_GRINCH_NTFY_TOKEN", "")
    # Short, guessable topics are unsuitable for anonymous subscriptions.
    if re.fullmatch(r"[-_A-Za-z0-9]{24,64}", topic) and re.fullmatch(r"[-_A-Za-z0-9]{0,256}", token):
        return topic, token
    return None


def configured() -> bool:
    """Expose only whether the local console can offer phone alerts."""
    return _settings() is not None


def notify(*, transport=None) -> bool:
    """Send one generic alert and report acceptance without logging errors."""
    settings = _settings()
    if settings is None:
        return False
    topic, token = settings
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    # Put the topic in JSON so the request URL never contains a secret.
    try:
        with httpx.Client(transport=transport, timeout=5, trust_env=False, follow_redirects=False) as client:
            with client.stream("POST", "https://ntfy.sh/", headers=headers,
                               json={"topic": topic, "message": MESSAGE}) as response:
                return response.is_success
    except httpx.HTTPError:
        return False
