"""Restaurant and Dish catalog ORM models preserving exact dataset IDs."""

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")


class Restaurant(Base):
    """Restaurant seeded from twiggy_genie_v1 (exact IDs R001..R120)."""

    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    city: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    cuisine: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)  # Untrusted text
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Float, index=True, nullable=False)
    open_hours: Mapped[str] = mapped_column(String(32), nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, index=True, nullable=False)
    price_band: Mapped[int] = mapped_column(Integer, nullable=False)

    dishes: Mapped[list["Dish"]] = relationship(
        back_populates="restaurant", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_restaurants_city_open_cuisine", "city", "is_open", "cuisine"),
    )


class Dish(Base):
    """Dish seeded from twiggy_genie_v1 (exact IDs D0001..D3000)."""

    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("restaurants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    veg_type: Mapped[str] = mapped_column(String(16), index=True, nullable=False)  # veg|egg|nonveg
    jain_friendly: Mapped[bool] = mapped_column(Boolean, index=True, nullable=False)
    spice_level: Mapped[int] = mapped_column(Integer, nullable=False)  # 0..5 in actual dataset
    allergens: Mapped[list[str] | None] = mapped_column(JSON_TYPE, nullable=True)  # NULL = unknown -> fail closed
    allergen_info_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    price: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    prep_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)

    restaurant: Mapped["Restaurant"] = relationship(back_populates="dishes")
