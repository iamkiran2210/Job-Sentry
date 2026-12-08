"""Production-ready SendPulse REST API integration for candidate email notifications.

Authenticates directly with `Authorization: Bearer <SENDPULSE_API_KEY>` (no OAuth):
  - `verify_auth()` / `verifyAuth()` -> `GET /user/info`
  - `send_email()` / `sendEmail()`   -> `POST /smtp/emails`

Reads configuration strictly from environment variables (or `.env` via pydantic-settings):
  - `SENDPULSE_API_KEY` (required to send; falls back to Audit Outbox when unset)
  - `SENDPULSE_API_FROM_EMAIL` (required; defaults to `devtest@sendpulseemail.com` for SMTP Test plan)
  - `SENDPULSE_API_FROM_NAME` (optional; defaults to `Job Sentry`)
  - `SENDPULSE_API_BASE_URL` (optional; defaults to `https://api.sendpulse.com`)
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
import hashlib
import html as html_lib
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any

import aiosmtplib
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("job_sentry.notifications")

DEFAULT_SENDPULSE_BASE_URL = "https://api.sendpulse.com"
DEFAULT_TEST_FROM_EMAIL = "devtest@sendpulseemail.com"
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

_KNOWN_SMTP_PROVIDERS: dict[str, tuple[str, int, bool]] = {
    "gmail.com": ("smtp.gmail.com", 587, True),
    "googlemail.com": ("smtp.gmail.com", 587, True),
    "outlook.com": ("smtp-mail.outlook.com", 587, True),
    "hotmail.com": ("smtp-mail.outlook.com", 587, True),
    "live.com": ("smtp-mail.outlook.com", 587, True),
    "office365.com": ("smtp.office365.com", 587, True),
    "zoho.com": ("smtp.zoho.com", 587, True),
    "zoho.in": ("smtp.zoho.in", 587, True),
    "yahoo.com": ("smtp.mail.yahoo.com", 587, True),
    "icloud.com": ("smtp.mail.me.com", 587, True),
    "proton.me": ("smtp.protonmail.ch", 587, True),
    "protonmail.com": ("smtp.protonmail.ch", 587, True),
    "protonmail.ch": ("smtp.protonmail.ch", 587, True),
    "pm.me": ("smtp.protonmail.ch", 587, True),
}


def infer_smtp_defaults(email: str | None) -> tuple[str | None, int, bool]:
    """Infer standard SMTP host, port, and STARTTLS flag from common email domains."""
    addr = (email or "").strip().lower()
    if "@" not in addr:
        return None, 587, True
    domain = addr.rsplit("@", 1)[1]
    return _KNOWN_SMTP_PROVIDERS.get(domain, (None, 587, True))


_LEGACY_SMTP_FALLBACK_KEY = "job-sentry-company-smtp-fallback-key"


def _fernet_for_secret(secret: str) -> Fernet:
    digest = hashlib.sha256(f"job-sentry-smtp:{secret}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _fernet() -> Fernet:
    raw_secret = (
        os.getenv("SMTP_ENCRYPTION_KEY")
        or os.getenv("JWT_SECRET")
        or os.getenv("JWT_SECRET_KEY")
        or ""
    ).strip()
    if not raw_secret:
        try:
            from app.core.config import settings

            raw_secret = (
                getattr(settings, "JWT_SECRET", "")
                or getattr(settings, "JWT_SECRET_KEY", "")
                or ""
            ).strip()
        except Exception:  # noqa: BLE001
            raw_secret = ""
    if not raw_secret:
        raw_secret = _LEGACY_SMTP_FALLBACK_KEY
    return _fernet_for_secret(raw_secret)


def encrypt_smtp_password(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_smtp_password(ciphertext: str | None) -> str | None:
    if not ciphertext:
        return None
    token = ciphertext.encode("ascii")
    try:
        return _fernet().decrypt(token).decode("utf-8")
    except (InvalidToken, ValueError):
        # Backwards-compatibility fallback for passwords encrypted prior to JWT_SECRET key binding
        try:
            return _fernet_for_secret(_LEGACY_SMTP_FALLBACK_KEY).decrypt(token).decode("utf-8")
        except (InvalidToken, ValueError):
            logger.warning("Failed to decrypt stored company SMTP password")
            return None


@dataclass(frozen=True)
class CompanyMailConfig:
    from_email: str
    from_name: str
    provider: str  # "auto" | "smtp" | "sendpulse"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_use_tls: bool = True

    @property
    def has_smtp_credentials(self) -> bool:
        return bool(self.from_email and self.smtp_host and self.smtp_password)


def extract_company_mail_config(company: Any | None) -> CompanyMailConfig | None:
    """Build a CompanyMailConfig from a Company ORM instance or dict when notification_email is set."""
    if company is None:
        return None
    getter = (lambda k, d=None: company.get(k, d)) if isinstance(company, dict) else (lambda k, d=None: getattr(company, k, d))
    raw_email = _clean(getter("notification_email"))
    if not raw_email or not _EMAIL_RE.match(raw_email):
        return None
    company_name = _clean(getter("name"))
    sender_name = _clean(getter("notification_sender_name")) or (
        f"{company_name} Hiring Team" if company_name else "Job Sentry Hiring Team"
    )
    provider = (_clean(getter("notification_provider")) or "auto").lower()
    if provider not in {"auto", "smtp", "sendpulse"}:
        provider = "auto"

    inferred_host, inferred_port, inferred_tls = infer_smtp_defaults(raw_email)
    smtp_host = _clean(getter("smtp_host")) or inferred_host
    raw_port = getter("smtp_port")
    smtp_port = int(raw_port) if raw_port else inferred_port
    smtp_username = _clean(getter("smtp_username")) or raw_email
    raw_plain = getter("smtp_password")
    smtp_password = (
        str(raw_plain)
        if raw_plain
        else decrypt_smtp_password(getter("smtp_password_encrypted"))
    )
    raw_tls = getter("smtp_use_tls")
    smtp_use_tls = inferred_tls if raw_tls is None else bool(raw_tls)
    return CompanyMailConfig(
        from_email=raw_email,
        from_name=sender_name,
        provider=provider,
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_username=smtp_username,
        smtp_password=smtp_password,
        smtp_use_tls=smtp_use_tls,
    )


class CompanySMTPError(RuntimeError):
    """Structured error raised when direct company SMTP delivery via aiosmtplib fails."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


async def send_email_smtp(
        *,
        mail_cfg: CompanyMailConfig,
        to_email: str,
        subject: str,
        html: str,
        text: str,
        to_name: str | None = None,
        timeout: float = 15.0,
        smtp_sender=None,
) -> dict[str, Any]:
    """Send a multipart email directly from the company's chosen email address using `aiosmtplib`."""
    if not mail_cfg.smtp_host or not mail_cfg.smtp_password:
        raise CompanySMTPError(
            f"Direct SMTP delivery for {mail_cfg.from_email} requires an SMTP host and password/app password in Company settings.",
            retryable=False,
        )

    msg = EmailMessage()
    msg["From"] = formataddr((mail_cfg.from_name, mail_cfg.from_email))
    msg["To"] = formataddr((to_name.strip()[:120], to_email.strip())) if to_name and to_name.strip() else to_email.strip()
    msg["Reply-To"] = mail_cfg.from_email
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    domain = mail_cfg.from_email.rsplit("@", 1)[1]
    msg["Message-ID"] = make_msgid(domain=domain)
    msg.set_content(text, subtype="plain", charset="utf-8")
    msg.add_alternative(html, subtype="html", charset="utf-8")

    use_implicit_tls = mail_cfg.smtp_port == 465
    start_tls = (not use_implicit_tls) and bool(mail_cfg.smtp_use_tls)
    send_fn = smtp_sender or aiosmtplib.send
    max_attempts = 1 if smtp_sender is not None else 3

    last_exc: CompanySMTPError | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            await send_fn(
                msg,
                hostname=mail_cfg.smtp_host,
                port=mail_cfg.smtp_port,
                username=mail_cfg.smtp_username or mail_cfg.from_email,
                password=mail_cfg.smtp_password,
                use_tls=use_implicit_tls,
                start_tls=start_tls,
                timeout=timeout,
            )
            return {
                "result": True,
                "message_id": msg["Message-ID"],
                "sender": mail_cfg.from_email,
            }
        except aiosmtplib.SMTPAuthenticationError as exc:
            host_low = (mail_cfg.smtp_host or "").lower()
            hint = (
                " For Gmail, enable 2-Step Verification and use a 16-character App Password."
                if "gmail" in host_low
                else " For Proton Mail, generate an SMTP submission token in Proton Mail Settings -> IMAP/SMTP -> SMTP submission (paid plan required)."
                if "proton" in host_low
                else ""
            )
            raise CompanySMTPError(
                f"SMTP authentication failed for {mail_cfg.from_email} ({exc.code}): verify username and app password.{hint}",
                retryable=False,
            ) from exc
        except aiosmtplib.SMTPRecipientsRefused as exc:
            raise CompanySMTPError(
                f"Recipient address {to_email} was refused by SMTP server.",
                retryable=False,
            ) from exc
        except (
            aiosmtplib.SMTPConnectError,
            aiosmtplib.SMTPServerDisconnected,
            aiosmtplib.SMTPTimeoutError,
            TimeoutError,
            OSError,
        ) as exc:
            last_exc = CompanySMTPError(
                f"SMTP connection error to {mail_cfg.smtp_host}:{mail_cfg.smtp_port} ({type(exc).__name__}): {str(exc)[:140]}",
                retryable=True,
            )
            if attempt >= max_attempts:
                raise last_exc from exc
        except aiosmtplib.SMTPException as exc:
            raise CompanySMTPError(
                f"SMTP error sending from {mail_cfg.from_email}: {str(exc)[:180]}",
                retryable=False,
            ) from exc
        await asyncio.sleep(0.7 * attempt)

    assert last_exc is not None
    raise last_exc


class SendPulseError(RuntimeError):
    """Structured error raised for non-2xx SendPulse REST API responses."""

    def __init__(
            self,
            message: str,
            *,
            status_code: int | None = None,
            retryable: bool = False,
            raw_body: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable
        self.raw_body = raw_body


class SendPulseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SENDPULSE_API_",
        env_file=".env",
        extra="ignore",
        populate_by_name=True,
    )

    key: SecretStr | None = Field(default=None)
    from_email: str = Field(default=DEFAULT_TEST_FROM_EMAIL)
    from_name: str = Field(default="Job Sentry")
    base_url: str = Field(default=DEFAULT_SENDPULSE_BASE_URL)
    timeout_seconds: float = Field(default=12.0)


def _clean(val: str | None) -> str:
    return (val or "").strip().strip('"').strip("'").strip()


def load_sendpulse_config() -> dict[str, Any] | None:
    """Read SendPulse settings from env / `.env`. Returns None if SENDPULSE_API_KEY is unset."""
    cfg = SendPulseSettings()
    raw_key = cfg.key.get_secret_value() if cfg.key is not None else ""
    api_key = _clean(raw_key)
    if not api_key:
        return None
    from_email = _clean(cfg.from_email) or DEFAULT_TEST_FROM_EMAIL
    from_name = _clean(cfg.from_name)
    base_url = (_clean(cfg.base_url) or DEFAULT_SENDPULSE_BASE_URL).rstrip("/")
    return {
        "api_key": api_key,
        "from_email": from_email,
        "from_name": from_name,
        "base_url": base_url,
        "timeout": max(3.0, float(cfg.timeout_seconds)),
    }


def _extract_error_message(resp: httpx.Response) -> tuple[str, Any]:
    body: Any = None
    try:
        body = resp.json() if resp.content else None
    except ValueError:
        body = (resp.text or "").strip()[:240]

    if isinstance(body, dict):
        msg = (
                body.get("message")
                or body.get("error_description")
                or body.get("error")
                or str(body)[:200]
        )
        return str(msg).strip()[:220], body
    if isinstance(body, str) and body:
        return body[:220], body
    return f"HTTP {resp.status_code}", body


def _raise_for_sendpulse_error(resp: httpx.Response, *, context: str) -> None:
    detail, body = _extract_error_message(resp)
    code = resp.status_code
    if code in {401, 403}:
        raise SendPulseError(
            f"SendPulse authentication failed ({context}, HTTP {code}): {detail}. Check SENDPULSE_API_KEY.",
            status_code=code,
            retryable=False,
            raw_body=body,
        )
    if code == 422:
        raise SendPulseError(
            f"SendPulse rejected request ({context}, HTTP 422): {detail}. "
            "Ensure SENDPULSE_API_FROM_EMAIL is a verified sender (or devtest@sendpulseemail.com on the SMTP Test plan).",
            status_code=code,
            retryable=False,
            raw_body=body,
        )
    if code == 429:
        raise SendPulseError(
            f"SendPulse rate limit or plan quota reached ({context}, HTTP 429): {detail}. Please retry later.",
            status_code=code,
            retryable=True,
            raw_body=body,
        )
    raise SendPulseError(
        f"SendPulse API error ({context}, HTTP {code}): {detail}",
        status_code=code,
        retryable=code >= 500,
        raw_body=body,
    )


async def verify_auth(
        *,
        config: dict[str, Any] | None = None,
        client: httpx.AsyncClient | None = None,
        transport=None,
) -> dict[str, Any]:
    """Verify SendPulse API key via `GET /user/info`."""
    cfg = config if config is not None else load_sendpulse_config()
    if cfg is None:
        raise SendPulseError(
            "SENDPULSE_API_KEY is not configured in environment.",
            status_code=None,
            retryable=False,
        )

    owned = client is None
    session = client or httpx.AsyncClient(
        timeout=cfg["timeout"],
        transport=transport,
        trust_env=False,
    )
    try:
        resp = await session.get(
            f"{cfg['base_url']}/user/info",
            headers={
                "Authorization": f"Bearer {cfg['api_key']}",
                "Accept": "application/json",
            },
        )
        if not (200 <= resp.status_code < 300):
            _raise_for_sendpulse_error(resp, context="GET /user/info")
        return resp.json() if resp.content else {"ok": True}
    except SendPulseError:
        raise
    except (httpx.TimeoutException, httpx.HTTPError, OSError) as exc:
        raise SendPulseError(
            f"SendPulse network error during GET /user/info ({type(exc).__name__}): {str(exc)[:160]}",
            retryable=True,
        ) from exc
    finally:
        if owned:
            await session.aclose()


async def send_email(
        *,
        to_email: str,
        subject: str,
        html: str,
        text: str,
        to_name: str | None = None,
        from_email: str | None = None,
        from_name: str | None = None,
        reply_to: str | None = None,
        config: dict[str, Any] | None = None,
        client: httpx.AsyncClient | None = None,
        transport=None,
) -> dict[str, Any]:
    """Send a transactional email via `POST /smtp/emails` using Bearer API key auth."""
    cfg = config if config is not None else load_sendpulse_config()
    if cfg is None:
        raise SendPulseError(
            "SENDPULSE_API_KEY is not configured in environment.",
            status_code=None,
            retryable=False,
        )

    resolved_from_email = _clean(from_email) or cfg["from_email"]
    if not resolved_from_email or "@" not in resolved_from_email:
        raise SendPulseError(
            "SENDPULSE_API_FROM_EMAIL is required and must be a valid verified email address.",
            status_code=422,
            retryable=False,
        )
    if not to_email or not _EMAIL_RE.match(to_email.strip()):
        raise SendPulseError(
            "Recipient email address is invalid.",
            status_code=422,
            retryable=False,
        )

    resolved_from_name = _clean(from_name) or cfg.get("from_name") or ""
    from_obj: dict[str, str] = {"email": resolved_from_email}
    if resolved_from_name:
        from_obj["name"] = resolved_from_name

    to_entry: dict[str, str] = {"email": to_email.strip()}
    if to_name and to_name.strip():
        to_entry["name"] = to_name.strip()[:120]

    email_obj: dict[str, Any] = {
        "subject": subject,
        "html": html,
        "text": text,
        "from": from_obj,
        "to": [to_entry],
    }
    clean_reply = _clean(reply_to)
    if clean_reply and _EMAIL_RE.match(clean_reply):
        email_obj["reply_to"] = clean_reply
    payload = {"email": email_obj}

    owned = client is None
    session = client or httpx.AsyncClient(
        timeout=cfg["timeout"],
        transport=transport,
        trust_env=False,
    )
    max_attempts = 1 if transport is not None else 3
    try:
        last_exc: SendPulseError | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                resp = await session.post(
                    f"{cfg['base_url']}/smtp/emails",
                    headers={
                        "Authorization": f"Bearer {cfg['api_key']}",
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    json=payload,
                )
                if not (200 <= resp.status_code < 300):
                    _raise_for_sendpulse_error(resp, context="POST /smtp/emails")
                data = resp.json() if resp.content else {"result": True}
                if isinstance(data, dict) and data.get("result") is False:
                    msg = str(data.get("message") or data.get("error") or "SendPulse rejected email")[:200]
                    raise SendPulseError(
                        f"SendPulse delivery rejected: {msg}",
                        status_code=resp.status_code,
                        retryable=False,
                        raw_body=data,
                    )
                return data
            except SendPulseError as exc:
                last_exc = exc
                if not exc.retryable or attempt >= max_attempts:
                    raise
            except (httpx.TimeoutException, httpx.HTTPError, OSError) as exc:
                last_exc = SendPulseError(
                    f"SendPulse network error during POST /smtp/emails ({type(exc).__name__}): {str(exc)[:160]}",
                    retryable=True,
                )
                if attempt >= max_attempts:
                    raise last_exc from exc
            await asyncio.sleep(0.7 * attempt)
        assert last_exc is not None
        raise last_exc
    finally:
        if owned:
            await session.aclose()


_SENDPULSE_SENDERS_CACHE: dict[str, tuple[float, list[str]]] = {}
_SENDPULSE_SENDERS_TTL_SECONDS = 300.0


async def fetch_sendpulse_verified_senders(
        *,
        config: dict[str, Any] | None = None,
        client: httpx.AsyncClient | None = None,
        transport=None,
) -> list[str]:
    """Return verified sender email addresses on the configured SendPulse account (cached 5m)."""
    cfg = config if config is not None else load_sendpulse_config()
    if cfg is None:
        return []
    cache_key = f"{cfg['base_url']}:{hashlib.sha256(cfg['api_key'].encode()).hexdigest()[:12]}"
    now = time.monotonic()
    if transport is None and client is None:
        cached = _SENDPULSE_SENDERS_CACHE.get(cache_key)
        if cached and now < cached[0]:
            return list(cached[1])
    owned = client is None
    session = client or httpx.AsyncClient(
        timeout=min(8.0, cfg["timeout"]),
        transport=transport,
        trust_env=False,
    )
    try:
        resp = await session.get(
            f"{cfg['base_url']}/smtp/senders",
            headers={
                "Authorization": f"Bearer {cfg['api_key']}",
                "Accept": "application/json",
            },
        )
        if not (200 <= resp.status_code < 300):
            return [cfg["from_email"]]
        raw = resp.json() if resp.content else []
        senders: list[str] = []
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, str) and "@" in entry:
                    senders.append(entry.strip().lower())
                elif isinstance(entry, dict) and isinstance(entry.get("email"), str):
                    senders.append(entry["email"].strip().lower())
        if not senders and cfg.get("from_email"):
            senders = [cfg["from_email"].lower()]
        if transport is None and client is None:
            _SENDPULSE_SENDERS_CACHE[cache_key] = (now + _SENDPULSE_SENDERS_TTL_SECONDS, senders)
        return senders
    except Exception:  # noqa: BLE001
        return [cfg["from_email"].lower()] if cfg.get("from_email") else []
    finally:
        if owned:
            await session.aclose()


# CamelCase aliases matching the requested API names
verifyAuth = verify_auth
sendEmail = send_email


def build_candidate_email(
        *,
        candidate_name: str | None,
        job_title: str,
        outcome: str,
        company_name: str | None = None,
        reply_email: str | None = None,
        score: float | None = None,  # noqa: ARG001 - scores are intentionally never disclosed to candidates
        feedback: str | None = None,
        include_score: bool = False,  # noqa: ARG001 - kept for API backward compatibility
) -> tuple[str, str, str]:
    clean_name = (candidate_name or "").strip()
    clean_role = (job_title or "this position").strip()
    clean_company = (company_name or "").strip()
    clean_reply = _clean(reply_email) if reply_email and _EMAIL_RE.match(_clean(reply_email)) else ""
    org_phrase = f" at {clean_company}" if clean_company else ""
    sender_org = clean_company or "Job Sentry"
    greeting = f"Dear {clean_name}," if clean_name else "Dear Applicant,"
    normalized = outcome.strip().lower()
    is_positive = normalized in {"shortlisted", "accepted", "accept", "advance", "strong_advance"}
    custom_note = (feedback or "").strip()

    if is_positive:
        subject = f"Next Steps: Your Application for {clean_role}{org_phrase}"
        badge_text = "Shortlisted · Next Stage"
        badge_bg = "#ECFDF5"
        badge_fg = "#047857"
        badge_border = "#A7F3D0"
        accent_color = "#059669"
        headline = "Congratulations — You Have Been Shortlisted"
        opening = (
            f"Thank you for applying for the {clean_role} position{org_phrase} and for taking the time "
            "to share your background with our team."
        )
        decision_body = (
            "Following a careful review of your application, we are pleased to inform you that you have "
            "been shortlisted to move forward to the next stage of our selection process."
        )
        next_steps_heading = "What Happens Next"
        next_steps = [
            "A member of our hiring team will contact you shortly to coordinate scheduling for the upcoming interview stage.",
            "Please keep an eye on your inbox (including your spam or promotions folder) for calendar invitations and interview details.",
            (
                f"If you have any scheduling preferences or questions in the meantime, please reply to {clean_reply}."
                if clean_reply
                else "If you have any scheduling preferences or questions in the meantime, simply reply to our hiring team."
            ),
        ]
        closing_line = (
            f"We appreciate your interest in joining {clean_company or 'our team'} and look forward to speaking with you soon."
        )
        signoff = "Warm regards,"
    else:
        subject = f"Update on Your Application for {clean_role}{org_phrase}"
        badge_text = "Selection Process Update"
        badge_bg = "#F1F5F9"
        badge_fg = "#334155"
        badge_border = "#CBD5E1"
        accent_color = "#475569"
        headline = f"Application Update — {clean_role}"
        opening = (
            f"Thank you for your interest in the {clean_role} position{org_phrase} and for the time and "
            "effort you invested in submitting your application."
        )
        decision_body = (
            "After careful review of all applications received for this stage of our selection process, "
            "we regret to inform you that we will not be moving forward with your application at this time. "
            "We received a strong pool of applicants and have chosen to proceed with candidates whose "
            "experience aligns most closely with our current requirements for this role."
        )
        next_steps_heading = "Stay Connected"
        next_steps = [
            f"We truly appreciate your interest in {clean_company or 'our organization'} and value the time you spent applying.",
            "We encourage you to keep an eye on our future openings and apply again whenever you see a role that matches your background and career goals.",
        ]
        closing_line = "We wish you every success in your job search and future professional endeavors."
        signoff = "Best regards,"

    # Plain-text version
    plain_lines = [
        greeting,
        "",
        opening,
        "",
        decision_body,
    ]
    if custom_note:
        plain_lines.extend(["", f"Additional Note from the Hiring Team:\n{custom_note}"])
    plain_lines.extend(["", f"{next_steps_heading}:"])
    for step in next_steps:
        plain_lines.append(f"  - {step}")
    plain_lines.extend(
        [
            "",
            closing_line,
            "",
            signoff,
            "Hiring & Talent Acquisition Team",
            sender_org,
        ]
    )
    if clean_reply:
        plain_lines.append(f"Contact: {clean_reply}")
    plain_body = "\n".join(plain_lines)

    # Structured, email-client-safe HTML version
    note_html = (
        '<div style="margin:20px 0;padding:14px 16px;background:#F8FAFC;border-left:3px solid '
        f'{accent_color};border-radius:6px;font-size:14px;color:#334155;">'
        '<div style="font-weight:600;color:#0F172A;margin-bottom:4px;">Note from the Hiring Team</div>'
        f"<div>{html_lib.escape(custom_note)}</div>"
        "</div>"
        if custom_note
        else ""
    )
    steps_items_html = "".join(
        f'<li style="margin:0 0 8px 0;color:#334155;">{html_lib.escape(step)}</li>'
        for step in next_steps
    )
    contact_html = (
        f'<br/><a href="mailto:{html_lib.escape(clean_reply)}" style="color:#4F46E5;text-decoration:none;">{html_lib.escape(clean_reply)}</a>'
        if clean_reply
        else ""
    )
    html_body = (
        '<div style="margin:0;padding:24px 12px;background:#F8FAFC;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,Helvetica,Arial,sans-serif;color:#0F172A;">'
        '<div style="max-width:600px;margin:0 auto;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;overflow:hidden;">'
        f'<div style="height:4px;background:{accent_color};"></div>'
        '<div style="padding:28px 32px;">'
        f'<div style="display:inline-block;padding:4px 12px;border-radius:999px;background:{badge_bg};color:{badge_fg};border:1px solid {badge_border};font-size:12px;font-weight:600;letter-spacing:0.01em;">'
        f"{html_lib.escape(badge_text)}</div>"
        f'<h2 style="margin:16px 0 8px 0;font-size:20px;line-height:1.35;color:#0F172A;font-weight:700;">{html_lib.escape(headline)}</h2>'
        f'<p style="margin:0 0 20px 0;font-size:13px;color:#64748B;">Position: <strong style="color:#334155;">{html_lib.escape(clean_role)}</strong>'
        + (f' &middot; {html_lib.escape(clean_company)}' if clean_company else '')
        + "</p>"
        f'<p style="margin:0 0 14px 0;font-size:15px;line-height:1.6;color:#1E293B;">{html_lib.escape(greeting)}</p>'
        f'<p style="margin:0 0 14px 0;font-size:15px;line-height:1.6;color:#334155;">{html_lib.escape(opening)}</p>'
        f'<p style="margin:0 0 18px 0;font-size:15px;line-height:1.6;color:#334155;">{html_lib.escape(decision_body)}</p>'
        f"{note_html}"
        '<div style="margin:20px 0;padding:16px 20px;background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;">'
        f'<div style="font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:#475569;margin-bottom:10px;">{html_lib.escape(next_steps_heading)}</div>'
        f'<ul style="margin:0;padding-left:18px;font-size:14px;line-height:1.55;">{steps_items_html}</ul>'
        "</div>"
        f'<p style="margin:18px 0 22px 0;font-size:15px;line-height:1.6;color:#334155;">{html_lib.escape(closing_line)}</p>'
        '<div style="padding-top:16px;border-top:1px solid #E2E8F0;font-size:14px;line-height:1.55;color:#475569;">'
        f"{html_lib.escape(signoff)}<br/>"
        '<strong style="color:#0F172A;">Hiring &amp; Talent Acquisition Team</strong><br/>'
        f"<span>{html_lib.escape(sender_org)}</span>"
        f"{contact_html}"
        "</div>"
        "</div>"
        "</div>"
        "</div>"
    )
    return subject, plain_body, html_body


async def send_candidate_notification(
        *,
        recipient_email: str | None,
        candidate_name: str | None,
        job_title: str,
        outcome: str,
        company_name: str | None = None,
        company: Any | None = None,
        score: float | None = None,
        feedback: str | None = None,
        include_score: bool = False,
        client: httpx.AsyncClient | None = None,
        transport=None,
        smtp_sender=None,
) -> dict[str, Any]:
    """Send candidate selection-process email from the company's chosen email address.

    Delivery priority:
      1. Company Direct SMTP via `aiosmtplib` when the company configured a sender email + SMTP credentials.
      2. SendPulse REST API using the company's selected sender email (falling back to the verified SendPulse
         sender with `Reply-To` set to the company's email if the custom domain is not verified in SendPulse).
      3. Audit Outbox when no delivery provider is configured.
    """
    company_mail = extract_company_mail_config(company)
    resolved_company_name = company_name or (
        (company.get("name") if isinstance(company, dict) else getattr(company, "name", None))
        if company is not None
        else None
    )
    subject, plain_body, html_body = build_candidate_email(
        candidate_name=candidate_name,
        job_title=job_title,
        outcome=outcome,
        company_name=resolved_company_name,
        reply_email=company_mail.from_email if company_mail else None,
        score=score,
        feedback=feedback,
        include_score=include_score,
    )
    timestamp = datetime.now(timezone.utc).isoformat()
    clean_recipient = (recipient_email or "").strip()
    if not clean_recipient or not _EMAIL_RE.match(clean_recipient):
        return {
            "delivered": False,
            "channel": "skipped",
            "reason": (
                "Candidate email address is not available"
                if not clean_recipient
                else f"Candidate email address '{clean_recipient}' is not a valid email format"
            ),
            "sender": company_mail.from_email if company_mail else None,
            "subject": subject,
            "preview": plain_body,
            "sent_at": timestamp,
        }
    recipient_email = clean_recipient

    # 1. Direct Company Email delivery via aiosmtplib
    use_company_smtp = bool(
        company_mail
        and (
            company_mail.provider == "smtp"
            or (company_mail.provider == "auto" and company_mail.has_smtp_credentials)
        )
    )
    if use_company_smtp and company_mail is not None:
        try:
            res = await send_email_smtp(
                mail_cfg=company_mail,
                to_email=recipient_email,
                to_name=candidate_name,
                subject=subject,
                html=html_body,
                text=plain_body,
                smtp_sender=smtp_sender,
            )
            msg_id = res.get("message_id")
            suffix = f" ({msg_id})" if msg_id else ""
            return {
                "delivered": True,
                "channel": "company_smtp",
                "reason": f"Email sent from {company_mail.from_email} via company SMTP{suffix}",
                "sender": company_mail.from_email,
                "recipient": recipient_email,
                "subject": subject,
                "preview": plain_body,
                "sent_at": timestamp,
            }
        except CompanySMTPError as exc:
            logger.warning(
                "Company SMTP email delivery failed",
                extra={"sender": company_mail.from_email, "retryable": exc.retryable},
            )
            return {
                "delivered": False,
                "channel": "smtp_failed",
                "reason": str(exc),
                "sender": company_mail.from_email,
                "recipient": recipient_email,
                "subject": subject,
                "preview": plain_body,
                "sent_at": timestamp,
            }

    # 2. SendPulse delivery (preferring company's selected sender email, or verified relay + Reply-To)
    cfg = load_sendpulse_config()
    if cfg is None:
        logger.info(
            "Candidate notification logged to audit outbox (no SMTP or SendPulse configured)",
            extra={"outcome": outcome, "job_title": job_title},
        )
        return {
            "delivered": False,
            "channel": "audit_outbox",
            "reason": (
                "No company SMTP credentials or SENDPULSE_API_KEY configured; notification recorded in Audit Outbox. "
                "Configure a company sender email & SMTP password in Company settings to deliver directly."
            ),
            "sender": company_mail.from_email if company_mail else None,
            "recipient": recipient_email,
            "subject": subject,
            "preview": plain_body,
            "sent_at": timestamp,
        }

    preferred_from = company_mail.from_email if company_mail else cfg["from_email"]
    preferred_name = company_mail.from_name if company_mail else cfg.get("from_name")
    reply_addr = company_mail.from_email if company_mail else None

    # SendPulse's SMTP Test plan silently rewrites unverified `from.email` addresses to
    # `devtest@sendpulseemail.com` while returning HTTP 200. Detect unverified senders upfront
    # so we always set `reply_to` and report the actual delivery sender honestly.
    verified_senders = (
        await fetch_sendpulse_verified_senders(config=cfg, client=client, transport=transport)
        if company_mail is not None and transport is None
        else [preferred_from.lower()]
    )
    sender_is_verified = preferred_from.lower() in verified_senders
    actual_from = preferred_from if sender_is_verified else cfg["from_email"]
    use_relay_reply_to = (
        company_mail is not None and actual_from.lower() != company_mail.from_email.lower()
    )

    try:
        res = await send_email(
            to_email=recipient_email,
            to_name=candidate_name,
            subject=subject,
            html=html_body,
            text=plain_body,
            from_email=actual_from,
            from_name=preferred_name,
            reply_to=reply_addr if use_relay_reply_to else None,
            config=cfg,
            client=client,
            transport=transport,
        )
        msg_id = res.get("id") if isinstance(res, dict) else None
        suffix = f" (id: {msg_id})" if msg_id else ""
        if use_relay_reply_to and company_mail is not None:
            reason = (
                f"Sent via SendPulse relay ({actual_from}) with Reply-To {company_mail.from_email}{suffix}. "
                f"Note: {company_mail.from_email} is not a verified SendPulse sender — to send directly from "
                f"{company_mail.from_email}, switch to Direct Company SMTP and add your email App Password."
            )
        else:
            reason = f"Email sent from {actual_from} via SendPulse{suffix}"
        return {
            "delivered": True,
            "channel": "sendpulse_relay" if use_relay_reply_to else "sendpulse",
            "reason": reason,
            "sender": actual_from,
            "reply_to": company_mail.from_email if use_relay_reply_to and company_mail else None,
            "recipient": recipient_email,
            "subject": subject,
            "preview": plain_body,
            "sent_at": timestamp,
        }
    except SendPulseError as exc:
        if (
            exc.status_code == 422
            and company_mail is not None
            and actual_from.lower() != cfg["from_email"].lower()
        ):
            try:
                res = await send_email(
                    to_email=recipient_email,
                    to_name=candidate_name,
                    subject=subject,
                    html=html_body,
                    text=plain_body,
                    from_email=cfg["from_email"],
                    from_name=preferred_name,
                    reply_to=company_mail.from_email,
                    config=cfg,
                    client=client,
                    transport=transport,
                )
                msg_id = res.get("id") if isinstance(res, dict) else None
                suffix = f" (id: {msg_id})" if msg_id else ""
                return {
                    "delivered": True,
                    "channel": "sendpulse_relay",
                    "reason": (
                        f"Sent via SendPulse relay ({cfg['from_email']}) with Reply-To {company_mail.from_email}{suffix}. "
                        f"To send directly from {company_mail.from_email}, use Direct Company SMTP with your App Password."
                    ),
                    "sender": cfg["from_email"],
                    "reply_to": company_mail.from_email,
                    "recipient": recipient_email,
                    "subject": subject,
                    "preview": plain_body,
                    "sent_at": timestamp,
                }
            except SendPulseError as fallback_exc:
                exc = fallback_exc

        logger.warning(
            "SendPulse email delivery failed",
            extra={"status_code": exc.status_code, "retryable": exc.retryable},
        )
        return {
            "delivered": False,
            "channel": "sendpulse_failed",
            "reason": str(exc),
            "sender": actual_from,
            "recipient": recipient_email,
            "subject": subject,
            "preview": plain_body,
            "sent_at": timestamp,
        }
