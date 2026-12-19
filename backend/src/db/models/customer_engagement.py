"""Persistent customer favourites and verified restaurant reviews."""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base


class RestaurantFavorite(Base):
    """A restaurant saved by one authenticated customer."""

    __tablename__ = "restaurant_favorites"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "restaurant_subdomain",
            name="uq_restaurant_favorites_user_subdomain",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    restaurant_subdomain: Mapped[str] = mapped_column(String(255), nullable=False)
    restaurant_name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class RestaurantReview(Base):
    """A review backed by a completed order owned by the reviewer."""

    __tablename__ = "restaurant_reviews"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id", "order_id"],
            ["order_history.user_id", "order_history.order_id"],
            ondelete="CASCADE",
            name="fk_restaurant_reviews_order_owner",
        ),
        UniqueConstraint("order_id", name="uq_restaurant_reviews_order"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="ck_restaurant_reviews_rating"),
        CheckConstraint(
            "length(trim(review_text)) BETWEEN 1 AND 1000",
            name="ck_restaurant_reviews_text_length",
        ),
        Index(
            "ix_restaurant_reviews_subdomain_created",
            "restaurant_subdomain",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    order_id: Mapped[str] = mapped_column(String(255), nullable=False)
    restaurant_subdomain: Mapped[str] = mapped_column(String(255), nullable=False)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    review_text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
