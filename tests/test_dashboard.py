"""Tests for the exact-binding LP dashboard."""

from dataclasses import dataclass
from decimal import Decimal
import sys
from types import ModuleType
from unittest.mock import MagicMock, patch


@dataclass
class _FakeLPDashboardConfig:
    protocol: str
    token0: str
    token1: str
    fee_tier: str
    chain: str
    pool_address: str
    token0_address: str
    token1_address: str


templates = ModuleType("almanak.framework.dashboard.templates")
templates.LPDashboardConfig = _FakeLPDashboardConfig
templates.prepare_lp_session_state = MagicMock()
templates.render_lp_dashboard = MagicMock()
sys.modules.setdefault("streamlit", MagicMock())
sys.modules["almanak.framework.dashboard.templates"] = templates

from dashboard import ui


CONFIG = {
    "portfolio_pct": "0.10",
    "max_exposure_pct": "0.10",
    "range_half_width_pct": "0.10",
    "stop_loss_pct": "0.001",
    "max_slippage_bps": 50,
    "opportunity_id": "opportunity-1",
    "canonical_source": "source-1",
    "binding_attestations": {
        "pool": {"status": "VERIFIED", "version": 1, "fingerprint": "pool-hash"},
        "tokens": {"status": "VERIFIED", "version": 1, "fingerprint": "token-hash"},
        "yield_source_pool": {"status": "VERIFIED", "version": 1, "fingerprint": "yield-hash"},
    },
}


def test_lp_config_is_authoritative_exact_binding() -> None:
    config = ui._lp_config({"pool": "not-the-approved-pool", "fee_tier": 3000})

    assert config.protocol == "uniswap_v3"
    assert config.token0 == "WBTC"
    assert config.token1 == "WETH"
    assert config.fee_tier == "0.05%"
    assert config.chain == "ethereum"
    assert config.pool_address == ui.POOL
    assert config.token0_address == ui.WBTC
    assert config.token1_address == ui.WETH


def test_rate_and_percent_format_with_decimals() -> None:
    assert ui._rate("12.3456789") == "12.34567890 WETH/WBTC"
    assert ui._rate(None) == "Unavailable"
    assert ui._percent(Decimal("0.10")) == "10.00%"


def test_attestation_display_includes_status_version_and_fingerprint() -> None:
    value = ui._attestation_value(CONFIG["binding_attestations"], "pool")

    assert value == "VERIFIED v1 · pool-hash"


@patch.object(ui, "render_lp_dashboard")
@patch.object(ui, "prepare_lp_session_state")
@patch.object(ui.st, "columns")
@patch.object(ui.st, "title")
@patch.object(ui.st, "subheader")
def test_dashboard_renders_exact_binding_and_template(
    mock_subheader: MagicMock,
    mock_title: MagicMock,
    mock_columns: MagicMock,
    mock_prepare: MagicMock,
    mock_template: MagicMock,
) -> None:
    column = MagicMock()
    mock_columns.side_effect = lambda count: tuple(column for _ in range(count))
    state = {
        "position_id": "123",
        "entry_pair_rate": "20",
        "current_pair_rate": "21",
        "stop_pair_rate": "19.98",
    }
    mock_prepare.return_value = state

    ui.render_custom_dashboard("deployment-1", CONFIG, MagicMock(), {"ignored": "state"})

    mock_title.assert_called_once_with("Ethereum WBTC/WETH Exact LP")
    assert mock_subheader.call_count == 5
    mock_prepare.assert_called_once()
    prepared_config = mock_prepare.call_args.kwargs["config"]
    assert prepared_config.pool_address == ui.POOL
    mock_template.assert_called_once_with("deployment-1", CONFIG, state, prepared_config, api_client=mock_prepare.call_args.args[0])
    assert column.metric.call_count >= 11
