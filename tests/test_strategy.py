import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from almanak.framework.market.models import TokenBalance
from almanak.framework.market.testing import seeded
from almanak.framework.teardown import TeardownAssetPolicy
from strategy import EthereumWbtcWethExactLpStrategy

T0 = datetime(2026, 1, 1, tzinfo=UTC)
ROOT = Path(__file__).parent.parent


def load_config():
    return json.loads((ROOT / "config.json").read_text())


def make_strategy(config=None):
    config = config or load_config()
    return EthereumWbtcWethExactLpStrategy(
        config=config,
        chain="ethereum",
        wallet_address="0x" + "1" * 40,
    )


def market(wbtc_price=Decimal("60000"), weth_price=Decimal("2000"), wbtc_balance=Decimal("1"), weth_balance=Decimal("30"), timestamp=T0):
    return seeded(
        chain="ethereum",
        wallet_address="0x" + "1" * 40,
        prices={
            "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599": wbtc_price,
            "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2": weth_price,
        },
        balances={
            "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599": TokenBalance("WBTC", wbtc_balance, wbtc_balance * wbtc_price),
            "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2": TokenBalance("WETH", weth_balance, weth_balance * weth_price),
        },
        timestamp=timestamp,
    )


def test_rejects_changed_pool_binding():
    config = load_config()
    config["pool"] = "0x0000000000000000000000000000000000000001"
    with pytest.raises(ValueError, match="pool does not match"):
        make_strategy(config)


def test_open_uses_exact_pool_canonical_order_and_ten_percent_cap():
    strategy = make_strategy()
    result = strategy.decide(market())
    assert result.intent_type.value == "LP_OPEN"
    assert result.pool == "0x4585fe77225b41b697c938b018e2ac67ac5a20c0"
    assert result.protocol == "uniswap_v3"
    assert result.chain == "ethereum"
    assert result.amount0 == Decimal("0.1")
    assert result.amount1 == Decimal("3")
    assert result.range_lower == Decimal("27")
    assert result.range_upper == Decimal("33")
    assert result.max_slippage == Decimal("0.005")
    assert result.require_two_sided_minimums is True


def test_insufficient_balanced_inventory_holds_without_swap():
    strategy = make_strategy()
    result = strategy.decide(market(wbtc_balance=Decimal("0.01"), weth_balance=Decimal("30")))
    assert result.intent_type.value == "HOLD"
    assert "swaps are prohibited" in result.reason


def test_stop_loss_closes_at_point_one_percent_boundary():
    strategy = make_strategy()
    strategy._position_id = "123"
    strategy._entry_pair_rate = Decimal("30")
    strategy._opened_at = T0
    above_stop = strategy.decide(market(wbtc_price=Decimal("59950")))
    assert above_stop.intent_type.value == "HOLD"
    at_stop = strategy.decide(market(wbtc_price=Decimal("59940")))
    assert at_stop.intent_type.value == "LP_CLOSE"
    assert at_stop.position_id == "123"
    assert at_stop.pool == "0x4585fe77225b41b697c938b018e2ac67ac5a20c0"


def test_manual_teardown_closes_exact_position_and_keeps_outputs():
    strategy = make_strategy()
    strategy._position_id = "123"
    intents = strategy.generate_teardown_intents()
    assert len(intents) == 1
    assert intents[0].intent_type.value == "LP_CLOSE"
    assert intents[0].position_id == "123"
    assert intents[0].pool == "0x4585fe77225b41b697c938b018e2ac67ac5a20c0"
    profile = strategy.get_teardown_profile()
    assert profile.natural_exit_assets == ["WBTC", "WETH"]
    assert profile.preferred_asset_policy == TeardownAssetPolicy.KEEP_OUTPUTS


def test_open_state_round_trip_preserves_exact_position():
    strategy = make_strategy()
    opening = strategy.decide(market())
    strategy.on_intent_executed(opening, True, SimpleNamespace(position_id=999))
    restored = make_strategy()
    restored.load_persistent_state(strategy.get_persistent_state())
    assert restored._position_id == "999"
    assert restored._entry_pair_rate == Decimal("30")
    assert restored.generate_teardown_intents()[0].position_id == "999"
