"""Shared packet columns for canonical NAT rules and saved target policies."""

from collections.abc import Iterable

import pandas as pd
import streamlit as st

from app.modules.mapping.application.nat.models import NatRuleProjection

_TABLE_COLUMNS = {
    "Seq number": ("Rule", "Seq number"),
    "Name": ("Rule", "Name"),
    "Status": ("Rule", "Status"),
    "Source zone": ("Original packet", "Source zone"),
    "Destination zone": ("Original packet", "Destination zone"),
    "Source address": ("Original packet", "Source address"),
    "Destination address": ("Original packet", "Destination address"),
    "Service": ("Original packet", "Service"),
    "Translated source address": ("Translated packet", "Source address"),
    "Translated destination address": ("Translated packet", "Destination address"),
    "Translated source port": ("Translated packet", "Source port"),
    "Translated destination port": ("Translated packet", "Destination port"),
    "SNAT mode": ("NAT modes", "SNAT mode"),
    "DNAT mode": ("NAT modes", "DNAT mode"),
    "NAT type": ("", "NAT type"),
}


def nat_table(rows: list[dict[str, object]], *, report: bool = False) -> pd.DataFrame:
    columns = _TABLE_COLUMNS.copy()
    if report:
        for field in ("Migration result", "Placement", "Related policy", "Reason"):
            columns[field] = ("Migration", field)
    else:
        columns["Description"] = ("", "Description")
    table = pd.DataFrame(rows, columns=list(columns))
    table.columns = pd.MultiIndex.from_tuples(list(columns.values()))
    return table


def pinned_rule_columns():
    # Streamlit positional keys count the hidden index as column zero.
    return {f"_pos:{i}": st.column_config.TextColumn(pinned=True) for i in range(1, 4)}


def render_partial_nat_warning(rules: Iterable[NatRuleProjection]) -> None:
    partial = [item for item in rules if item.pair_warning]
    if len(partial) == 1:
        item = partial[0]
        st.warning(f"{item.target['name']} · {item.pair_warning}")
    elif partial:
        st.warning(
            f"Частичная миграция для {len(partial)} пар NAT. "
            "Готово только одно направление в каждой паре. Подробности в Issues."
        )
