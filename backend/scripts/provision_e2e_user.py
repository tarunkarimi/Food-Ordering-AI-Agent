"""Provision the deterministic E2E authentication account."""

from pathlib import Path
from datetime import datetime, timezone
import os
import sys

# Make the backend project root importable when this file is executed directly.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from src.configs.config import config
from src.db_test_safety import resolve_test_database_url


E2E_EMAIL = "e2e-playwright@example.com"
E2E_PASSWORD = "E2EPassword123!"
BATCH12_CUSTOMER_EMAIL = "batch12-browser-customer@example.com"
BATCH12_STORE_EMAIL = "batch12-browser-store@example.com"
BATCH12_PARTNER_A_EMAIL = "batch12-browser-partner-a@example.com"
BATCH12_PARTNER_B_EMAIL = "batch12-browser-partner-b@example.com"
BATCH12_ADMIN_EMAIL = "batch12-browser-admin@example.com"
BATCH12_PASSWORD = "Batch12Browser123!"


def main() -> None:
    test_database_url = resolve_test_database_url(
        test_database_url=os.environ.get("TEST_DATABASE_URL"),
        test_database_name=os.environ.get("TEST_DATABASE_NAME"),
        confirmation=os.environ.get("TEST_DATABASE_CONFIRMATION"),
        application_database_url=config.DATABASE_URL,
    )

    # Import the ORM model only after the explicit target has passed the
    # fail-closed configuration check. This session factory is bound directly
    # to TEST_DATABASE_URL and never falls back to the application database.
    from src.db.models import User
    from src.db.models import DeliveryPartnerProfile, UserRoleAssignment
    from src.security.passwords import hash_password
    from src.services.login_throttle import reset_login_failures

    test_engine = create_engine(test_database_url, pool_pre_ping=True)
    TestSessionLocal = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
    )

    try:
        with TestSessionLocal() as db:
            user = db.scalar(
                select(User).where(User.email == E2E_EMAIL)
            )

            if user is None:
                user = User(
                    email=E2E_EMAIL,
                    phone=None,
                    password_hash=hash_password(E2E_PASSWORD),
                    email_verified=True,
                    phone_verified=False,
                    is_active=True,
                )
                db.add(user)
            else:
                user.password_hash = hash_password(E2E_PASSWORD)
                user.email_verified = True
                user.phone_verified = False
                user.is_active = True

            db.commit()
            db.refresh(user)

            reset_login_failures(db, user_id=user.id)

            grocery_subdomains = db.execute(
                __import__("sqlalchemy").text(
                    "SELECT subdomain FROM menu_backend.restaurants "
                    "WHERE cuisine_types @> ARRAY['grocery']::varchar[] ORDER BY subdomain"
                )
            ).scalars().all()
            accounts = {
                BATCH12_CUSTOMER_EMAIL: [],
                BATCH12_STORE_EMAIL: [
                    ("restaurant_owner", subdomain)
                    for subdomain in grocery_subdomains
                ] + [
                    ("restaurant_partner", subdomain)
                    for subdomain in grocery_subdomains
                ],
                BATCH12_PARTNER_A_EMAIL: [("delivery_partner", None)],
                BATCH12_PARTNER_B_EMAIL: [("delivery_partner", None)],
                BATCH12_ADMIN_EMAIL: [("administrator", None)],
            }
            for email, roles in accounts.items():
                account = db.scalar(select(User).where(User.email == email))
                if account is None:
                    account = User(
                        email=email,
                        phone=None,
                        password_hash=hash_password(BATCH12_PASSWORD),
                        email_verified=True,
                        is_active=True,
                    )
                    db.add(account)
                    db.flush()
                else:
                    account.password_hash = hash_password(BATCH12_PASSWORD)
                    account.email_verified = True
                    account.is_active = True
                for role, scope in roles:
                    assignment = db.scalar(
                        select(UserRoleAssignment).where(
                            UserRoleAssignment.user_id == account.id,
                            UserRoleAssignment.role == role,
                            UserRoleAssignment.restaurant_subdomain == scope,
                        )
                    )
                    if assignment is None:
                        db.add(UserRoleAssignment(
                            user_id=account.id,
                            role=role,
                            restaurant_subdomain=scope,
                            is_active=True,
                        ))
                if any(role == "delivery_partner" for role, _ in roles):
                    profile = db.get(DeliveryPartnerProfile, account.id)
                    if profile is None:
                        profile = DeliveryPartnerProfile(user_id=account.id)
                        db.add(profile)
                    profile.status = "approved"
                    profile.is_online = True
                    profile.vehicle_type = "bike"
                    profile.verified_at = datetime.now(timezone.utc)
                reset_login_failures(db, user_id=account.id)

            db.commit()

            print(
                "Isolated E2E customer, store, delivery-partner, administrator, "
                "and existing checkout accounts are ready in the explicitly verified test database."
            )
    finally:
        test_engine.dispose()


if __name__ == "__main__":
    main()
