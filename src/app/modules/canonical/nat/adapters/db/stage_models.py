from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base, UUIDPrimaryKeyMixin


class CanonicalNatStageModel(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "canonical_nat_stage"
    __table_args__ = (
        UniqueConstraint("canonical_snapshot_id", "id", name="uq_nat_stage_id"),
        UniqueConstraint(
            "canonical_snapshot_id", "stage_key", name="uq_nat_stage_stage_key"
        ),
        UniqueConstraint(
            "canonical_snapshot_id", "position", name="uq_nat_stage_position"
        ),
        CheckConstraint("position >= 0", name="ck_nat_stage_position"),
        CheckConstraint(
            "rule_evaluation IN ('first_match', 'independent_sides')",
            name="ck_nat_stage_rule_evaluation",
        ),
        CheckConstraint(
            "evaluation_point IN ('combined', 'before_route', 'after_route_before_policy', 'after_policy')",
            name="ck_nat_stage_evaluation_point_value",
        ),
        CheckConstraint(
            "packet_basis IN ('original', 'stage_input')",
            name="ck_nat_stage_packet_basis_value",
        ),
        CheckConstraint(
            "egress_basis IN ('original_route', 'current_route', 'unavailable')",
            name="ck_nat_stage_egress_basis_value",
        ),
        CheckConstraint(
            "set_selection IN ('single', 'first_matching_scope')",
            name="ck_nat_stage_set_selection_value",
        ),
        CheckConstraint(
            "on_match IN ('next_stage', 'next_evaluation_point', 'finish_nat')",
            name="ck_nat_stage_on_match_value",
        ),
    )

    canonical_snapshot_id: Mapped[UUID] = mapped_column(
        ForeignKey("canonical_snapshot.id", ondelete="CASCADE"), nullable=False
    )
    stage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    evaluation_point: Mapped[str] = mapped_column(String(32), nullable=False)
    packet_basis: Mapped[str] = mapped_column(String(32), nullable=False)
    egress_basis: Mapped[str] = mapped_column(String(32), nullable=False)
    set_selection: Mapped[str] = mapped_column(String(32), nullable=False)
    on_match: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_evaluation: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="first_match"
    )


class CanonicalNatRuleSetModel(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "canonical_nat_rule_set"
    __table_args__ = (
        UniqueConstraint("canonical_snapshot_id", "id", name="uq_nat_rule_set_id"),
        UniqueConstraint(
            "canonical_snapshot_id",
            "stage_id",
            "set_key",
            name="uq_nat_rule_set_set_key",
        ),
        UniqueConstraint(
            "canonical_snapshot_id",
            "stage_id",
            "selection_rank",
            name="uq_nat_rule_set_selection_rank",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "stage_id"],
            ["canonical_nat_stage.canonical_snapshot_id", "canonical_nat_stage.id"],
            name="fk_nat_rule_set_stage_id",
            ondelete="CASCADE",
        ),
        CheckConstraint("selection_rank >= 0", name="ck_nat_rule_set_rank"),
    )

    canonical_snapshot_id: Mapped[UUID] = mapped_column(nullable=False)
    stage_id: Mapped[UUID] = mapped_column(nullable=False)
    set_key: Mapped[str] = mapped_column(String(255), nullable=False)
    selection_rank: Mapped[int] = mapped_column(Integer, nullable=False)


class CanonicalNatRuleSetScopeModel(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "canonical_nat_rule_set_scope"
    __table_args__ = (
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "rule_set_id"],
            [
                "canonical_nat_rule_set.canonical_snapshot_id",
                "canonical_nat_rule_set.id",
            ],
            name="fk_nat_rule_set_scope_rule_set_id",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "interface_id"],
            ["canonical_interface.canonical_snapshot_id", "canonical_interface.id"],
            name="fk_nat_rule_set_scope_interface_id",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "zone_id"],
            ["canonical_zone.canonical_snapshot_id", "canonical_zone.id"],
            name="fk_nat_rule_set_scope_zone_id",
            ondelete="NO ACTION",
        ),
        CheckConstraint(
            "num_nonnulls(interface_id, zone_id, routing_domain_key) = 1",
            name="ck_nat_rule_set_scope_selector",
        ),
        CheckConstraint(
            "side IN ('ingress', 'egress')", name="ck_nat_rule_set_scope_side_value"
        ),
        Index("ix_nat_rule_set_scope_owner", "canonical_snapshot_id", "rule_set_id"),
    )

    canonical_snapshot_id: Mapped[UUID] = mapped_column(nullable=False)
    rule_set_id: Mapped[UUID] = mapped_column(nullable=False)
    side: Mapped[str] = mapped_column(String(32), nullable=False)
    interface_id: Mapped[UUID | None] = mapped_column(nullable=True)
    zone_id: Mapped[UUID | None] = mapped_column(nullable=True)
    routing_domain_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
