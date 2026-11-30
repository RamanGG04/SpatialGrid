"""Periodic Admin Email Summary Service for SpatialGrid."""

from __future__ import annotations

import json
import os
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any

from sqlalchemy.orm import Session

from server.database import EmailConfig

DEFAULT_SENDER = "SpatialGridOfficial@gmail.com"
DEFAULT_RECEIVER = "ramanghadi04@gmail.com"
IST = timezone(timedelta(hours=5, minutes=30))


def get_or_create_email_config(db: Session) -> EmailConfig:
    """Fetch the singleton EmailConfig row, creating it with defaults if missing."""
    cfg = db.query(EmailConfig).first()
    if not cfg:
        cfg = EmailConfig(
            enabled=False,
            sender_email=DEFAULT_SENDER,
            receiver_email=DEFAULT_RECEIVER,
            saved_receivers=json.dumps([DEFAULT_RECEIVER]),
            interval_minutes=2.0,
            smtp_app_password=os.getenv("SPATIALGRID_SMTP_PASSWORD", ""),
            last_status="Auto-Email OFF (toggle ON to start 2-min schedule)",
        )
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def serialize_email_config(cfg: EmailConfig) -> dict[str, Any]:
    """Convert EmailConfig ORM row to a safe JSON-serializable dict (never leaks password)."""
    try:
        receivers = json.loads(cfg.saved_receivers or "[]")
    except Exception:
        receivers = [DEFAULT_RECEIVER]
    if cfg.receiver_email and cfg.receiver_email not in receivers:
        receivers.append(cfg.receiver_email)

    return {
        "enabled": bool(cfg.enabled),
        "sender_email": cfg.sender_email or DEFAULT_SENDER,
        "receiver_email": cfg.receiver_email or DEFAULT_RECEIVER,
        "saved_receivers": receivers,
        "interval_minutes": float(cfg.interval_minutes or 2.0),
        "has_password": bool(cfg.smtp_app_password or os.getenv("SPATIALGRID_SMTP_PASSWORD")),
        "last_sent_at": cfg.last_sent_at.isoformat() if cfg.last_sent_at else None,
        "last_status": cfg.last_status or "Idle",
    }


def build_report_body(state_dict: dict[str, Any]) -> tuple[str, str]:
    """Format a concise SpatialGrid occupancy & sensor summary email."""
    zones = state_dict.get("zones", [])
    total_occ = state_dict.get("total_occupancy", 0)
    armed = state_dict.get("armed", False)
    anomalies = state_dict.get("active_anomalies", [])
    any_occupied = any(z.get("presence") for z in zones)
    room_status = "OCCUPIED" if any_occupied else "EMPTY"

    online_nodes = sum(1 for z in zones for n in z.get("nodes", []) if n.get("online"))
    total_nodes = sum(len(z.get("nodes", [])) for z in zones)

    subject = f"[SpatialGrid] {room_status} — {total_occ} Person(s) | {online_nodes}/{total_nodes} Sensors"

    now_ist = datetime.now(IST)
    lines = [
        "SpatialGrid Automated Occupancy Summary",
        f"Timestamp: {now_ist.strftime('%Y-%m-%d %H:%M:%S IST')}",
        f"Room Status: {room_status}",
        f"Live People Count: {total_occ}",
        f"Connected Sensors: {online_nodes}/{total_nodes}",
        f"Security Mode: {'ARMED' if armed else 'Standby'}",
        f"Active Anomalies: {len(anomalies)}",
        "",
        "Zone Breakdown:",
    ]
    for z in zones:
        lines.append(
            f"  - {z.get('zone_id')}: {'Occupied' if z.get('presence') else 'Empty'} "
            f"({z.get('estimated_count', 0)} people, mean={z.get('mean_rssi', 0)} dBm, std={z.get('std_rssi', 0)})"
        )

    return subject, "\n".join(lines)


def send_summary_email(db: Session, state_dict: dict[str, Any]) -> dict[str, Any]:
    """Send the summary email via Gmail SMTP (465 SSL or 587 STARTTLS), or log offline."""
    cfg = get_or_create_email_config(db)
    sender = cfg.sender_email or DEFAULT_SENDER
    receiver = cfg.receiver_email or DEFAULT_RECEIVER
    raw_pw = cfg.smtp_app_password or os.getenv("SPATIALGRID_SMTP_PASSWORD", "")
    app_pw = raw_pw.replace(" ", "").strip()

    subject, body = build_report_body(state_dict)
    now = datetime.now(timezone.utc)
    now_ist = now.astimezone(IST)
    cfg.last_sent_at = now

    if not app_pw:
        cfg.last_status = f"Offline/Local log -> {receiver} (enter 16-char Gmail App Password to send live)"
        db.commit()
        return {"sent": False, "mode": "offline_log", "receiver": receiver, "subject": subject, "status": cfg.last_status}

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = receiver
    msg.set_content(body)

    last_err: Exception | None = None
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as smtp:
            smtp.login(sender, app_pw)
            smtp.send_message(msg)
        cfg.last_status = f"Sent OK to {receiver} at {now_ist.strftime('%I:%M:%S %p IST')}"
        db.commit()
        return {"sent": True, "mode": "smtp_ssl_465", "receiver": receiver, "subject": subject, "status": cfg.last_status}
    except Exception as exc:
        last_err = exc

    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=10) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(sender, app_pw)
            smtp.send_message(msg)
        cfg.last_status = f"Sent OK to {receiver} at {now_ist.strftime('%I:%M:%S %p IST')}"
        db.commit()
        return {"sent": True, "mode": "smtp_starttls_587", "receiver": receiver, "subject": subject, "status": cfg.last_status}
    except Exception as exc:
        cfg.last_status = f"SMTP error ({exc or last_err})"
        db.commit()
        return {"sent": False, "mode": "error", "receiver": receiver, "subject": subject, "status": cfg.last_status}


def send_custom_email(db: Session, receiver: str, subject: str, body: str) -> dict[str, Any]:
    """Send an arbitrary alert email using the configured SpatialGridOfficial@gmail.com sender."""
    cfg = get_or_create_email_config(db)
    sender = cfg.sender_email or DEFAULT_SENDER
    target = (receiver or cfg.receiver_email or DEFAULT_RECEIVER).strip()
    raw_pw = cfg.smtp_app_password or os.getenv("SPATIALGRID_SMTP_PASSWORD", "")
    app_pw = raw_pw.replace(" ", "").strip()

    if not app_pw:
        return {"sent": False, "mode": "offline_log", "receiver": target, "subject": subject}

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = target
    msg.set_content(body)

    for use_ssl in (True, False):
        try:
            if use_ssl:
                with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as smtp:
                    smtp.login(sender, app_pw)
                    smtp.send_message(msg)
                return {"sent": True, "mode": "smtp_ssl_465", "receiver": target, "subject": subject}
            else:
                with smtplib.SMTP("smtp.gmail.com", 587, timeout=10) as smtp:
                    smtp.ehlo()
                    smtp.starttls()
                    smtp.ehlo()
                    smtp.login(sender, app_pw)
                    smtp.send_message(msg)
                return {"sent": True, "mode": "smtp_starttls_587", "receiver": target, "subject": subject}
        except Exception:
            continue
    return {"sent": False, "mode": "error", "receiver": target, "subject": subject}
