"""Durable, idempotent order notification outbox and configurable delivery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import smtplib
from typing import Callable
from uuid import uuid4

import requests
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.configs.config import config
from src.db.models import CustomerNotification, NotificationDelivery, NotificationPreference, User


class NotificationDeliveryError(Exception):
    """Provider error without sensitive destination or credential details."""


NotificationSender = Callable[[str, User, CustomerNotification], None]


EVENT_COPY: dict[str, tuple[str, str, bool]] = {
    "order_placed": ("Order received", "Your order {order_id} has been placed.", True),
    "payment_succeeded": ("Payment confirmed", "Payment for order {order_id} was confirmed.", True),
    "payment_failed": ("Payment needs attention", "Payment for order {order_id} failed. You can retry from order details.", True),
    "restaurant_accepted": ("Order accepted", "The restaurant accepted order {order_id}.", False),
    "restaurant_rejected": ("Order declined", "The restaurant declined order {order_id}. Contact support if you need help.", True),
    "preparing": ("Order is being prepared", "The restaurant started preparing order {order_id}.", False),
    "ready_for_pickup": ("Order ready for pickup", "Order {order_id} is ready for pickup.", False),
    "delivery_assigned": ("Delivery partner assigned", "A delivery partner was assigned to order {order_id}.", False),
    "delivery_accepted": ("Delivery accepted", "A delivery partner accepted order {order_id}.", False),
    "picked_up": ("Order picked up", "Your order {order_id} has been picked up.", False),
    "out_for_delivery": ("Order on the way", "Your order {order_id} is out for delivery.", False),
    "delivered": ("Order delivered", "Order {order_id} was marked delivered.", True),
    "failed_delivery": ("Delivery needs attention", "Delivery for order {order_id} could not be completed. Support can help.", True),
    "cancelled": ("Order cancelled", "Order {order_id} was cancelled.", True),
    "refund_initiated": ("Refund requested", "A refund for order {order_id} is awaiting provider confirmation.", True),
    "refund_completed": ("Refund completed", "The refund for order {order_id} was confirmed.", True),
    "refund_failed": ("Refund needs attention", "The refund for order {order_id} could not be completed. Support can help.", True),
    "substitution_proposed": ("Substitute proposed", "The store proposed a replacement for an item in order {order_id}.", False),
    "substitution_approved": ("Substitute approved", "Your replacement choice for order {order_id} was saved.", False),
    "substitution_rejected": ("Substitute declined", "The proposed replacement for order {order_id} was declined.", False),
    "order_changed": ("Order updated", "There is an update to order {order_id}.", False),
    "support_created": ("Support request received", "We received your support request about {order_id}.", False),
    "support_updated": ("Support request updated", "There is an update to your support request for {order_id}.", True),
}


def queue_order_notification(
    db: Session, *, user_id: int, order_id: str | None, event_type: str, event_key: str | None = None,
    title: str | None = None, body: str | None = None, critical: bool | None = None,
) -> CustomerNotification:
    """Persist an event and its opted-in channel jobs in the caller's transaction."""
    default_title, default_body, default_critical = EVENT_COPY.get(
        event_type, EVENT_COPY["order_changed"]
    )
    key = event_key or f"{order_id or 'account'}:{event_type}"
    existing = db.scalar(select(CustomerNotification).where(
        CustomerNotification.user_id == user_id, CustomerNotification.event_key == key
    ))
    if existing is not None:
        return existing
    notification = CustomerNotification(
        id=str(uuid4()), user_id=user_id, order_id=order_id, event_key=key,
        event_type=event_type, title=title or default_title,
        body=(body or default_body).format(order_id=order_id or "your account"),
        critical=default_critical if critical is None else critical,
    )
    try:
        with db.begin_nested():
            db.add(notification)
            db.flush()
    except IntegrityError:
        existing = db.scalar(select(CustomerNotification).where(
            CustomerNotification.user_id == user_id, CustomerNotification.event_key == key
        ))
        if existing is None:
            raise
        return existing
    preference = db.get(NotificationPreference, user_id)
    user = db.get(User, user_id)
    if preference is not None and user is not None:
        channels = []
        if preference.email_enabled and user.email_verified and user.email:
            channels.append("email")
        if preference.sms_enabled and user.phone_verified and user.phone:
            channels.append("sms")
        for channel in channels:
            db.add(NotificationDelivery(notification_id=notification.id, channel=channel))
    return notification


def _configured_sender(channel: str, user: User, notification: CustomerNotification) -> None:
    if not config.NOTIFICATION_EXTERNAL_DELIVERY_ENABLED:
        raise NotificationDeliveryError("external_delivery_disabled")
    if channel == "email":
        if not all((config.SMTP_HOST, config.SMTP_USERNAME, config.SMTP_PASSWORD, config.SMTP_FROM, user.email)):
            raise NotificationDeliveryError("email_provider_unconfigured")
        message = EmailMessage()
        message["Subject"] = notification.title
        message["From"] = config.SMTP_FROM
        message["To"] = user.email
        message.set_content(notification.body)
        try:
            with smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=8) as smtp:
                smtp.login(config.SMTP_USERNAME, config.SMTP_PASSWORD)
                smtp.send_message(message)
            return
        except (OSError, smtplib.SMTPException):
            raise NotificationDeliveryError("email_provider_failure") from None
    if channel == "sms":
        if not all((config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN, config.TWILIO_FROM_NUMBER, user.phone)):
            raise NotificationDeliveryError("sms_provider_unconfigured")
        try:
            response = requests.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{config.TWILIO_ACCOUNT_SID}/Messages.json",
                auth=(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN),
                data={"From": config.TWILIO_FROM_NUMBER, "To": user.phone, "Body": f"{notification.title}: {notification.body}"},
                timeout=8,
            )
            if not response.ok:
                raise NotificationDeliveryError("sms_provider_failure")
            return
        except requests.RequestException:
            raise NotificationDeliveryError("sms_provider_failure") from None
    raise NotificationDeliveryError("unsupported_channel")


def dispatch_notification_outbox(db: Session, *, limit: int = 25, sender: NotificationSender | None = None) -> int:
    """Claim and deliver due channel jobs with leases and bounded exponential retry."""
    if limit < 1:
        return 0
    now = datetime.now(timezone.utc)
    db.query(NotificationDelivery).filter(
        NotificationDelivery.status == "processing", NotificationDelivery.next_attempt_at <= now
    ).update({NotificationDelivery.status: "pending", NotificationDelivery.processing_token: None}, synchronize_session=False)
    db.commit()
    sender = sender or _configured_sender
    sent = 0
    for _ in range(limit):
        job = db.scalar(select(NotificationDelivery).where(
            NotificationDelivery.status.in_(("pending", "failed")),
            NotificationDelivery.attempts < 8,
            NotificationDelivery.next_attempt_at <= now,
        ).order_by(NotificationDelivery.id).limit(1).with_for_update(skip_locked=True))
        if job is None:
            break
        notification = db.get(CustomerNotification, job.notification_id)
        user = db.get(User, notification.user_id) if notification is not None else None
        token = str(uuid4())
        job.status = "processing"
        job.processing_token = token
        job.attempts += 1
        job.last_attempt_at = now
        job.next_attempt_at = now + timedelta(minutes=2)
        db.commit()
        try:
            if notification is None or user is None:
                raise NotificationDeliveryError("recipient_unavailable")
            sender(job.channel, user, notification)
            current = db.scalar(select(NotificationDelivery).where(NotificationDelivery.id == job.id).with_for_update())
            if current is not None and current.processing_token == token:
                current.status = "sent"
                current.sent_at = datetime.now(timezone.utc)
                current.processing_token = None
                current.last_error = None
                sent += 1
        except NotificationDeliveryError as exc:
            current = db.scalar(select(NotificationDelivery).where(NotificationDelivery.id == job.id).with_for_update())
            if current is not None and current.processing_token == token:
                current.last_error = str(exc)[:80]
                current.processing_token = None
                if str(exc) == "external_delivery_disabled":
                    current.status = "skipped"
                elif current.attempts >= 8:
                    current.status = "failed"
                else:
                    current.status = "pending"
                    current.next_attempt_at = now + timedelta(seconds=min(3600, 2 ** min(current.attempts, 11)))
        db.commit()
    return sent


def notification_delivery_health(db: Session) -> dict[str, int]:
    rows = db.execute(select(NotificationDelivery.status, func.count()).group_by(NotificationDelivery.status)).all()
    counts = {status: int(count) for status, count in rows}
    return {"pending": counts.get("pending", 0) + counts.get("processing", 0), "sent": counts.get("sent", 0), "failed": counts.get("failed", 0), "skipped": counts.get("skipped", 0)}
