"""Configurable notifications for archive events (Telegram, SMTP Email, and structured log)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.message import EmailMessage
import json
import os
from pathlib import Path
import smtplib
from typing import Any, Callable
from urllib import request


NOTIFICATION_EVENTS = {
    "export_detected",
    "import_succeeded",
    "import_failed",
    "chronology_conflict",
    "missing_photographs",
    "storage_error",
    "backup_failed",
}


@dataclass(frozen=True)
class NotificationConfig:
    """Notification settings populated from env or project_settings."""

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = "archive@samefaceeveryday.local"
    email_to: str = ""
    enabled_events: set[str] = field(default_factory=lambda: set(NOTIFICATION_EVENTS))
    log_path: Path | None = None

    @classmethod
    def from_env(cls, log_path: Path | None = None) -> "NotificationConfig":
        """Build the config from environment variables.

        NOTIFICATION_CHANNEL picks the outbound channels: `telegram`, `email`, `both`
        (or a comma list), or `none` for the local log only. Unset or unrecognised means
        every channel that has credentials.
        """
        channel_raw = os.environ.get("NOTIFICATION_CHANNEL", "").strip().lower()
        channels = {c.strip() for c in channel_raw.replace("+", ",").split(",") if c.strip()}
        if "both" in channels or "all" in channels:
            channels = {"telegram", "email"}
        known = channels & {"telegram", "email", "none"}
        use_telegram = not known or "telegram" in known
        use_email = not known or "email" in known
        port_raw = os.environ.get("SMTP_PORT", "").strip()
        return cls(
            telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", "") if use_telegram else "",
            telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", "") if use_telegram else "",
            smtp_host=os.environ.get("SMTP_HOST", "") if use_email else "",
            smtp_port=int(port_raw) if port_raw.isdigit() else 587,
            smtp_user=os.environ.get("SMTP_USER", ""),
            smtp_password=os.environ.get("SMTP_PASSWORD", ""),
            email_from=os.environ.get("ALERT_EMAIL_FROM", "") or os.environ.get("SMTP_USER", "") or "archive@samefaceeveryday.local",
            email_to=os.environ.get("ALERT_EMAIL_TO", "") if use_email else "",
            log_path=log_path,
        )


@dataclass(frozen=True)
class NotificationResult:
    """Delivery trace for a dispatched notification."""

    event_type: str
    title: str
    channels_attempted: list[str]
    channels_succeeded: list[str]
    errors: dict[str, str]


class NotificationDispatcher:
    """Sends alerts via Telegram and/or SMTP while always logging locally."""

    def __init__(
        self,
        config: NotificationConfig,
        http_post: Callable[[str, bytes, dict[str, str]], int] | None = None,
        smtp_factory: Callable[[str, int], Any] | None = None,
    ) -> None:
        self.config = config
        self._http_post = http_post or self._default_http_post
        self._smtp_factory = smtp_factory or (lambda host, port: smtplib.SMTP(host, port, timeout=15))

    @staticmethod
    def _default_http_post(url: str, body: bytes, headers: dict[str, str]) -> int:
        req = request.Request(url, data=body, headers=headers, method="POST")
        with request.urlopen(req, timeout=15) as resp:
            return int(resp.status)

    def notify(
        self,
        event_type: str,
        title: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> NotificationResult:
        if event_type not in NOTIFICATION_EVENTS:
            raise ValueError(f"Unknown notification event: {event_type!r}")
        if event_type not in self.config.enabled_events:
            return NotificationResult(event_type, title, [], [], {})

        attempted: list[str] = []
        succeeded: list[str] = []
        errors: dict[str, str] = {}

        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            "title": title,
            "message": message,
            "metadata": metadata or {},
        }

        if self.config.log_path is not None:
            attempted.append("log")
            try:
                self.config.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.config.log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(payload) + "\n")
                succeeded.append("log")
            except Exception as exc:
                errors["log"] = str(exc)

        if self.config.telegram_bot_token and self.config.telegram_chat_id:
            attempted.append("telegram")
            try:
                url = f"https://api.telegram.org/bot{self.config.telegram_bot_token}/sendMessage"
                body = json.dumps(
                    {
                        "chat_id": self.config.telegram_chat_id,
                        "text": f"[{event_type.upper()}] {title}\n\n{message}",
                    }
                ).encode("utf-8")
                status = self._http_post(url, body, {"Content-Type": "application/json"})
                if 200 <= status < 300:
                    succeeded.append("telegram")
                else:
                    errors["telegram"] = f"HTTP {status}"
            except Exception as exc:
                errors["telegram"] = str(exc)

        if self.config.smtp_host and self.config.email_to:
            attempted.append("email")
            try:
                msg = EmailMessage()
                msg["Subject"] = f"[SAME.FACE.EVERYDAY] {title}"
                msg["From"] = self.config.email_from
                msg["To"] = self.config.email_to
                msg.set_content(f"Event: {event_type}\n\n{message}\n\nMetadata:\n{json.dumps(metadata or {}, indent=2)}")
                with self._smtp_factory(self.config.smtp_host, self.config.smtp_port) as server:
                    if hasattr(server, "starttls"):
                        server.starttls()
                    if self.config.smtp_user and self.config.smtp_password:
                        server.login(self.config.smtp_user, self.config.smtp_password)
                    server.send_message(msg)
                succeeded.append("email")
            except Exception as exc:
                errors["email"] = str(exc)

        return NotificationResult(
            event_type=event_type,
            title=title,
            channels_attempted=attempted,
            channels_succeeded=succeeded,
            errors=errors,
        )
