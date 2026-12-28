from uuid import UUID

from sqlalchemy import (
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base, UUIDPrimaryKeyMixin


class CanonicalInterfaceModel(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "canonical_interface"
    __table_args__ = (
        UniqueConstraint("canonical_snapshot_id", "id", name="uq_interface_id"),
        UniqueConstraint(
            "canonical_snapshot_id", "interface_key", name="uq_interface_interface_key"
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "zone_id"],
            ["canonical_zone.canonical_snapshot_id", "canonical_zone.id"],
            name="fk_interface_zone_id",
            ondelete="NO ACTION",
        ),
    )

    canonical_snapshot_id: Mapped[UUID] = mapped_column(
        ForeignKey("canonical_snapshot.id", ondelete="CASCADE"), nullable=False
    )
    interface_key: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    hardware_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    addresses: Mapped[list[str]] = mapped_column(
        ARRAY(INET), default=list, nullable=False
    )
    zone_id: Mapped[UUID | None] = mapped_column(nullable=True)
