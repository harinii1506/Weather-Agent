from __future__ import annotations

import smtplib
import time
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any

from weather_email_agent.src.config import settings
from weather_email_agent.src.utils.validators import validate_email


class EmailService:
    def __init__(self, smtp_factory: Any = smtplib.SMTP, retries: int = 2):
        self.smtp_factory = smtp_factory
        self.retries = retries

    @staticmethod
    def build_message(sender: str, recipient: str, subject: str, text: str, html: str) -> EmailMessage:
        sender, recipient = validate_email(sender), validate_email(recipient)
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = sender
        message["To"] = recipient
        message.set_content(text)
        message.add_alternative(html, subtype="html")
        return message

    def send(self, sender: str, recipient: str, password: str, subject: str, text: str, html: str) -> None:
        message = self.build_message(sender, recipient, subject, text, html)
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                with self.smtp_factory("smtp.gmail.com", 587, timeout=settings.smtp_timeout) as smtp:
                    smtp.ehlo()
                    smtp.starttls()
                    smtp.ehlo()
                    smtp.login(sender, password)
                    smtp.send_message(message)
                return
            except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, TimeoutError, OSError) as exc:
                last_error = exc
                if attempt < self.retries:
                    time.sleep(min(2 ** attempt, 4))
                else:
                    break
            except smtplib.SMTPException as exc:
                # Authentication and recipient errors are not presumed transient.
                last_error = exc
                break
        raise RuntimeError(f"SMTP did not accept the message ({type(last_error).__name__}).") from last_error

    def test_connection(self, sender: str, password: str) -> None:
        sender = validate_email(sender)
        with self.smtp_factory("smtp.gmail.com", 587, timeout=settings.smtp_timeout) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(sender, password)
