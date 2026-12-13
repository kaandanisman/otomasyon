"""Our own price list (pricing_db). Every price keeps its source and date (CLAUDE.md rule 5)."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, Index, Numeric, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.types import created_at_column


class PriceEntry(Base):
    __tablename__ = "price_entries"
    __table_args__ = (Index("ix_price_entries_key_date", "order_key", "price_date"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Normalised order number used for lookups (upper case, no spaces/dots/dashes).
    order_key: Mapped[str] = mapped_column(Text, nullable=False)
    order_number: Mapped[str] = mapped_column(Text, nullable=False)
    manufacturer: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)  # file / supplier / offer number
    price_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = created_at_column()
