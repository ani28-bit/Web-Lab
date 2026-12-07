"""Outgoing email. Three interchangeable senders."""
import smtplib
import ssl
import sys
from dataclasses import dataclass
from email.message import EmailMessage


class MailError(Exception):
    pass


@dataclass
class Mail:
    to: str
    subject: str
    body: str


class ConsoleMailSender:
    def __init__(self):
        self.outbox = []

    def send(self, to, subject, body):
        print(
            f"\n----- EMAIL (console backend, development only) -----\n"
            f"To: {to}\nSubject: {subject}\n\n{body}\n"
            f"-----------------------------------------------------\n",
            file=sys.stdout,
            flush=True,
        )
        self.outbox.append(Mail(to, subject, body))


class MemoryMailSender:
    def __init__(self):
        self.outbox = []

    def send(self, to, subject, body):
        self.outbox.append(Mail(to, subject, body))

    def latest(self, to):
        return next(
            (m for m in reversed(self.outbox) if m.to == to),
            None,
        )


class SmtpMailSender:
    def __init__(
        self, host, port, username, password,
        security, sender, timeout=10
    ):
        self.host, self.port = host, port
        self.username, self.password = username, password
        self.security, self.sender, self.timeout = security, sender, timeout
        self.outbox = []

    def send(self, to, subject, body):
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)

        context = ssl.create_default_context()

        try:
            if self.security == "ssl":
                server = smtplib.SMTP_SSL(
                    self.host,
                    self.port,
                    timeout=self.timeout,
                    context=context,
                )
            else:
                server = smtplib.SMTP(
                    self.host,
                    self.port,
                    timeout=self.timeout,
                )

            with server:
                if self.security == "starttls":
                    server.starttls(context=context)

                if self.username:
                    server.login(self.username, self.password)

                server.send_message(message)

            # Save a copy only after successful email delivery.
            self.outbox.append(Mail(to, subject, body))

        except (smtplib.SMTPException, OSError) as e:
            raise MailError(type(e).__name__) from None


def build_mailer(config):
    if config.MAIL_BACKEND == "smtp":
        return SmtpMailSender(
            config.SMTP_HOST,
            config.SMTP_PORT,
            config.SMTP_USERNAME,
            config.SMTP_PASSWORD,
            config.SMTP_SECURITY,
            config.MAIL_FROM,
        )

    if config.MAIL_BACKEND == "memory":
        return MemoryMailSender()

    return ConsoleMailSender()