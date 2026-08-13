"""Dashboard for the exact-binding WBTC/WETH Uniswap V3 LP strategy."""

from decimal import Decimal, InvalidOperation
from typing import Any

import streamlit as st
from almanak.framework.dashboard.templates import (
    LPDashboardConfig,
    prepare_lp_session_state,
    render_lp_dashboard,
)

POOL = "0x4585fe77225b41b697c938b018e2ac67ac5a20c0"
WBTC = "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
FEE_TIER = 500
ATTESTATION_NAMES = ("pool", "tokens", "yield_source_pool")


def _decimal(value: Any) -> Decimal | None:
    """Return a safe decimal representation for display values."""
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _rate(value: Any) -> str:
    amount = _decimal(value)
    return f"{amount:,.8f} WETH/WBTC" if amount is not None else "Unavailable"


def _percent(value: Any) -> str:
    amount = _decimal(value)
    return f"{amount * Decimal('100'):,.2f}%" if amount is not None else "Unavailable"


def _attestation_value(attestations: Any, name: str) -> str:
    record = attestations.get(name, {}) if isinstance(attestations, dict) else {}
    fingerprint = record.get("fingerprint", "Unavailable")
    status = record.get("status", "UNVERIFIED")
    version = record.get("version", "?")
    return f"{status} v{version} · {fingerprint}"


def _lp_config(strategy_config: dict[str, Any]) -> LPDashboardConfig:
    return LPDashboardConfig(
        protocol="uniswap_v3",
        token0="WBTC",
        token1="WETH",
        fee_tier="0.05%",
        chain="ethereum",
        pool_address=POOL,
        token0_address=WBTC,
        token1_address=WETH,
    )


def _render_exact_binding(strategy_config: dict[str, Any], session_state: dict[str, Any]) -> None:
    """Render strategy-owned controls that the generic LP template cannot infer."""
    st.subheader("Authoritative exact binding")
    st.caption("This dashboard displays the approved target; it does not permit retargeting or swaps.")
    pool_col, fee_col, chain_col = st.columns(3)
    pool_col.metric("Pool", "WBTC/WETH")
    fee_col.metric("Fee tier", "500 (0.05%)")
    chain_col.metric("Chain / protocol", "Ethereum / Uniswap V3")
    st.code(POOL, language=None)

    st.subheader("Binding attestations")
    attestations = strategy_config.get("binding_attestations", {})
    for name in ATTESTATION_NAMES:
        st.write(f"**{name.replace('_', ' ').title()}:** {_attestation_value(attestations, name)}")
    st.write(f"**Opportunity ID:** {strategy_config.get('opportunity_id', 'Unavailable')}")
    st.write(f"**Canonical source:** {strategy_config.get('canonical_source', 'Unavailable')}")

    st.subheader("Allocation and risk state")
    allocation_col, exposure_col, range_col, slippage_col = st.columns(4)
    allocation_col.metric("Portfolio allocation cap", _percent(strategy_config.get("portfolio_pct")))
    exposure_col.metric("Maximum exposure", _percent(strategy_config.get("max_exposure_pct")))
    range_col.metric("Range half-width", _percent(strategy_config.get("range_half_width_pct")))
    slippage_col.metric("Entry slippage cap", f"{strategy_config.get('max_slippage_bps', 'Unavailable')} bps")

    position_id = session_state.get("position_id", session_state.get("current_position_id"))
    entry_rate = session_state.get("entry_pair_rate")
    current_rate = session_state.get("current_pair_rate", session_state.get("current_rate"))
    stop_rate = session_state.get("stop_pair_rate")
    if stop_rate is None:
        entry = _decimal(entry_rate)
        stop_loss = _decimal(strategy_config.get("stop_loss_pct"))
        if entry is not None and stop_loss is not None:
            stop_rate = entry * (Decimal("1") - stop_loss)

    st.subheader("Position and stop monitoring")
    position_col, entry_col, current_col, stop_col = st.columns(4)
    position_col.metric("Position ID", str(position_id) if position_id is not None else "No active position")
    entry_col.metric("Entry rate", _rate(entry_rate))
    current_col.metric("Current rate", _rate(current_rate))
    stop_col.metric("Stop rate", _rate(stop_rate))

    st.subheader("Exit and teardown")
    st.warning(
        "Manual teardown only: close the tracked LP NFT and collect fees. "
        "Outputs remain WBTC and WETH; no swap or conversion is produced."
    )
    st.write("**Teardown policy:** MANUAL · **Natural exit assets:** WBTC, WETH · **Swap intents:** none")
    if session_state.get("stopped", False):
        st.error("Stop loss has executed. Manual restart is required; the strategy does not re-enter automatically.")
    elif position_id is None:
        st.info("No tracked LP position is active. Any future entry requires balanced WBTC and WETH inventory.")
    else:
        st.success("Tracked LP position is active. A manual teardown closes only this position ID.")


def render_custom_dashboard(
    deployment_id: str,
    strategy_config: dict[str, Any],
    api_client: Any,
    session_state: dict[str, Any],
) -> None:
    """Render exact-binding controls followed by the framework LP dashboard."""
    st.title("Ethereum WBTC/WETH Exact LP")
    config = _lp_config(strategy_config)
    session_state = prepare_lp_session_state(
        api_client,
        session_state=session_state or {},
        config=config,
        deployment_id=deployment_id,
    )
    _render_exact_binding(strategy_config, session_state)
    render_lp_dashboard(deployment_id, strategy_config, session_state, config, api_client=api_client)
