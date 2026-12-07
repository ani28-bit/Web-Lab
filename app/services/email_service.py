import smtplib
from email.message import EmailMessage

from app.errors import ServiceUnavailable


class SMTPEmailSender:
    def __init__(self, config):
        self.config = config

    def send_verification_code(self, address, code):
        message = EmailMessage()
        message["Subject"] = "Verify your email address"
        message["From"] = self.config.EMAIL_FROM_ADDRESS
        message["To"] = address
        message.set_content(
            f"Your email verification code is {code}. "
            "It expires in 10 minutes."
        )
        self._send(message)

    def send_password_reset(self, address, token):
        message = EmailMessage()
        message["Subject"] = "Reset your password"
        message["From"] = self.config.EMAIL_FROM_ADDRESS
        message["To"] = address
        message.set_content(
            "Use this one-time token with POST /auth/reset-password "
            "to choose a new password. It expires in 30 minutes.\n\n"
            f"Reset token: {token}"
        )
        self._send(message)

    def _send(self, message):
        if not self.config.SMTP_HOST or not self.config.EMAIL_FROM_ADDRESS:
            raise ServiceUnavailable("Email delivery is not configured")
        try:
            with smtplib.SMTP(
                self.config.SMTP_HOST, self.config.SMTP_PORT, timeout=10
            ) as smtp:
                if self.config.SMTP_USE_TLS:
                    smtp.starttls()
                if self.config.SMTP_USERNAME:
                    smtp.login(self.config.SMTP_USERNAME, self.config.SMTP_PASSWORD)
                smtp.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise ServiceUnavailable("Email delivery failed") from exc
