"""Exact-binding WBTC/WETH Uniswap V3 liquidity strategy."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from almanak.framework.intents import AnyIntent, Intent
from almanak.framework.market import MarketSnapshot
from almanak.framework.market.errors import MarketSnapshotError
from almanak.framework.strategies import IntentStrategy, almanak_strategy

POOL = "0x4585fe77225b41b697c938b018e2ac67ac5a20c0"
WBTC = "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
FEE_TIER = 500
ATTESTATIONS = {
    "pool": "5548a0fdfbe8e4b993e250b21bac7db12e0560f7567a65b1d5bf7b781d6b3a38",
    "tokens": "3dc08d6019cbdf84b4b8d47f2a503c2a1e4fbbc1b0142b8e7250ccf82702b11c",
    "yield_source_pool": "acc1814efd06170c2bb4bd739fc08c0afd2ce05884ccc6b85e8330acd396dc63",
}
OPPORTUNITY_ID = "5b0b09d9-29b9-468b-b0bd-23efde28e414"
CANONICAL_SOURCE = "defillama:d59a5728-d391-4989-86f6-a94e11e0eb3b"


@almanak_strategy(
    name="ethereum_wbtc_weth_exact_lp",
    description="Exact-binding WBTC/WETH Uniswap V3 LP with no-swap exits",
    version="1.0.0",
    author="Almanak",
    tags=["lp", "uniswap-v3", "wbtc", "weth", "exact-binding"],
    supported_chains=["ethereum"],
    supported_protocols=["uniswap_v3"],
    intent_types=["LP_OPEN", "LP_CLOSE", "HOLD"],
    default_chain="ethereum",
    quote_asset="USD",
)
class EthereumWbtcWethExactLpStrategy(IntentStrategy):
    chain_id = 1
    _position_id: str | None = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.pool = self._config("pool", POOL)
        self.protocol = self._config("protocol", "uniswap_v3")
        self.chain_id = int(self._config("chain_id", 1))
        self.base_token = self._config("base_token", "WBTC")
        self.base_token_address = self._config("base_token_address", WBTC)
        self.quote_token = self._config("quote_token", "WETH")
        self.quote_token_address = self._config("quote_token_address", WETH)
        self.fee_tier = int(self._config("fee_tier", FEE_TIER))
        self.portfolio_pct = self._decimal("portfolio_pct", "0.10")
        self.max_exposure_pct = self._decimal("max_exposure_pct", "0.10")
        self.range_half_width_pct = self._decimal("range_half_width_pct", "0.10")
        self.stop_loss_pct = self._decimal("stop_loss_pct", "0.001")
        self.max_slippage_bps = int(self._config("max_slippage_bps", 50))
        self.max_slippage = Decimal(self.max_slippage_bps) / Decimal("10000")
        self.time_horizon_hours = int(self._config("time_horizon_hours", 8760))
        self.teardown_policy = str(self._config("teardown_policy", "MANUAL"))
        self.force_action = str(self._config("force_action", "")).lower()
        self._position_id: str | None = None
        self._entry_pair_rate: Decimal | None = None
        self._opened_at: datetime | None = None
        self._campaign_started_at: datetime | None = None
        self._stopped = False
        self._close_reason: str | None = None
        self._validate_exact_binding()

    def _config(self, key: str, default: Any) -> Any:
        if isinstance(self.config, dict):
            return self.config.get(key, default)
        return getattr(self.config, key, default)

    def _decimal(self, key: str, default: str) -> Decimal:
        try:
            return Decimal(str(self._config(key, default)))
        except (ArithmeticError, TypeError, ValueError) as exc:
            raise ValueError(f"Exact binding validation failed: {key} must be decimal") from exc

    def _validate_exact_binding(self) -> None:
        failures: list[str] = []
        if self.chain != "ethereum" or self.chain_id != 1:
            failures.append("chain must be Ethereum chainId 1")
        if self.protocol != "uniswap_v3":
            failures.append("protocol must be uniswap_v3")
        if self.pool.lower() != POOL:
            failures.append("pool does not match approved exact address")
        if self.fee_tier != FEE_TIER:
            failures.append("fee tier must be 500")
        if self.base_token != "WBTC" or self.base_token_address.lower() != WBTC:
            failures.append("base token must be exact WBTC binding")
        if self.quote_token != "WETH" or self.quote_token_address.lower() != WETH:
            failures.append("quote token must be exact WETH binding")
        if self._config("opportunity_id", OPPORTUNITY_ID) != OPPORTUNITY_ID:
            failures.append("opportunity id does not match approved record")
        if self._config("canonical_source", CANONICAL_SOURCE) != CANONICAL_SOURCE:
            failures.append("canonical source does not match approved record")
        attestations = self._config("binding_attestations", {})
        for name, fingerprint in ATTESTATIONS.items():
            record = attestations.get(name, {}) if isinstance(attestations, dict) else {}
            if record.get("fingerprint") != fingerprint or record.get("status") != "VERIFIED" or record.get("version") != 1:
                failures.append(f"{name} attestation must be VERIFIED version 1 with approved fingerprint")
        if not (Decimal("0") < self.portfolio_pct <= Decimal("0.10")):
            failures.append("portfolio_pct must be within (0, 0.10]")
        if not (Decimal("0") < self.max_exposure_pct <= Decimal("0.10")):
            failures.append("max_exposure_pct must be within (0, 0.10]")
        if not (Decimal("0") < self.range_half_width_pct < Decimal("1")):
            failures.append("range_half_width_pct must be within (0, 1)")
        if not (Decimal("0") < self.stop_loss_pct < Decimal("1")):
            failures.append("stop_loss_pct must be within (0, 1)")
        if self.max_slippage_bps != 50 or self.max_slippage >= self.range_half_width_pct:
            failures.append("entry slippage must be 50 bps and fit inside range")
        if self.time_horizon_hours != 8760 or self.teardown_policy != "MANUAL":
            failures.append("exit policy must be MANUAL with 8760 hour horizon")
        if failures:
            raise ValueError("Exact binding validation failed: " + "; ".join(failures))

    def _pair_rate(self, market: MarketSnapshot) -> Decimal:
        wbtc_price = Decimal(str(market.price(self.base_token_address)))
        weth_price = Decimal(str(market.price(self.quote_token_address)))
        if wbtc_price <= 0 or weth_price <= 0:
            raise ValueError("WBTC/WETH prices must be positive")
        return wbtc_price / weth_price

    def _open_intent(self, market: MarketSnapshot, pair_rate: Decimal) -> AnyIntent:
        wbtc = market.balance(self.base_token_address)
        weth = market.balance(self.quote_token_address)
        wbtc_usd = Decimal(str(wbtc.balance_usd))
        weth_usd = Decimal(str(weth.balance_usd))
        eligible_usd = wbtc_usd + weth_usd
        target_usd = eligible_usd * min(self.portfolio_pct, self.max_exposure_pct)
        if target_usd <= 0:
            return Intent.hold(reason="No eligible WBTC/WETH capital for exact LP")
        half_usd = target_usd / Decimal("2")
        wbtc_price = Decimal(str(market.price(self.base_token_address)))
        weth_price = Decimal(str(market.price(self.quote_token_address)))
        amount0 = half_usd / wbtc_price
        amount1 = half_usd / weth_price
        if amount0 <= 0 or amount1 <= 0 or amount0 > Decimal(str(wbtc.balance)) or amount1 > Decimal(str(weth.balance)):
            return Intent.hold(reason="Insufficient balanced WBTC/WETH inventory; swaps are prohibited")
        intent = Intent.lp_open(
            pool=self.pool,
            amount0=amount0,
            amount1=amount1,
            range_lower=pair_rate * (Decimal("1") - self.range_half_width_pct),
            range_upper=pair_rate * (Decimal("1") + self.range_half_width_pct),
            protocol=self.protocol,
            chain="ethereum",
            max_slippage=self.max_slippage,
            require_two_sided_minimums=True,
        )
        self._assert_intent_binding(intent)
        self._pending_entry_pair_rate = pair_rate
        return intent

    def _close_intent(self, reason: str) -> AnyIntent:
        if self._position_id is None:
            return Intent.hold(reason="Close requested but no exact tracked LP position exists")
        self._close_reason = reason
        intent = Intent.lp_close(
            position_id=self._position_id,
            pool=self.pool,
            collect_fees=True,
            protocol=self.protocol,
            chain="ethereum",
        )
        self._assert_intent_binding(intent)
        return intent

    def _assert_intent_binding(self, intent: AnyIntent) -> None:
        if getattr(intent, "pool", None) != POOL or getattr(intent, "protocol", None) != "uniswap_v3":
            raise ValueError("Exact binding validation failed: intent target changed")
        if getattr(intent, "chain", None) != "ethereum":
            raise ValueError("Exact binding validation failed: intent chain changed")
        if intent.intent_type.value == "LP_CLOSE" and getattr(intent, "position_id", None) != self._position_id:
            raise ValueError("Exact binding validation failed: close must use tracked NFT")
        if intent.intent_type.value == "LP_OPEN":
            if getattr(intent, "max_slippage", None) != Decimal("0.005") or not getattr(intent, "require_two_sided_minimums", False):
                raise ValueError("Exact binding validation failed: unsafe LP entry")

    def decide(self, market: MarketSnapshot) -> AnyIntent:
        self._validate_exact_binding()
        try:
            pair_rate = self._pair_rate(market)
        except (MarketSnapshotError, ValueError, ArithmeticError) as exc:
            return Intent.hold(reason=f"Exact LP monitoring data unavailable: {exc}")
        timestamp = getattr(market, "timestamp", None) or datetime.now(UTC)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=UTC)
        if self._campaign_started_at is None:
            self._campaign_started_at = timestamp
        if self.force_action == "close":
            return self._close_intent("manual")
        if self.force_action == "open":
            return self._open_intent(market, pair_rate)
        if self._position_id is not None:
            if self._entry_pair_rate is None or self._opened_at is None:
                return Intent.hold(reason="Tracked LP state incomplete; refusing blind exit")
            if pair_rate <= self._entry_pair_rate * (Decimal("1") - self.stop_loss_pct):
                return self._close_intent("stop_loss")
            return Intent.hold(reason=f"Exact LP {self._position_id} remains above stop threshold")
        if self._stopped:
            return Intent.hold(reason="Stop loss executed; manual restart required")
        if timestamp >= self._campaign_started_at + timedelta(hours=self.time_horizon_hours):
            return Intent.hold(reason="Campaign horizon reached; manual teardown required")
        return self._open_intent(market, pair_rate)

    def on_intent_executed(self, intent: AnyIntent, success: bool, result: Any) -> None:
        if not success:
            return
        if intent.intent_type.value == "LP_OPEN":
            position_id = getattr(result, "position_id", None) if result is not None else None
            if position_id is None:
                return
            self._position_id = str(position_id)
            self._entry_pair_rate = getattr(self, "_pending_entry_pair_rate", None)
            self._opened_at = datetime.now(UTC)
        elif intent.intent_type.value == "LP_CLOSE":
            self._stopped = self._close_reason == "stop_loss"
            self._position_id = None
            self._entry_pair_rate = None
            self._opened_at = None
            self._close_reason = None

    def get_persistent_state(self) -> dict[str, Any]:
        return {
            "position_id": self._position_id,
            "entry_pair_rate": str(self._entry_pair_rate) if self._entry_pair_rate is not None else None,
            "opened_at": self._opened_at.isoformat() if self._opened_at is not None else None,
            "campaign_started_at": self._campaign_started_at.isoformat() if self._campaign_started_at is not None else None,
            "stopped": self._stopped,
            "binding_fingerprint_set": ATTESTATIONS,
        }

    def load_persistent_state(self, state: dict[str, Any]) -> None:
        self._position_id = str(state["position_id"]) if state.get("position_id") is not None else None
        self._entry_pair_rate = Decimal(state["entry_pair_rate"]) if state.get("entry_pair_rate") else None
        self._opened_at = datetime.fromisoformat(state["opened_at"]) if state.get("opened_at") else None
        self._campaign_started_at = datetime.fromisoformat(state["campaign_started_at"]) if state.get("campaign_started_at") else None
        self._stopped = bool(state.get("stopped", False))
        if state.get("binding_fingerprint_set") not in (None, ATTESTATIONS):
            raise ValueError("Exact binding validation failed: persisted attestation changed")

    def get_open_positions(self):
        from almanak.framework.teardown import PositionInfo, PositionType, TeardownPositionSummary

        positions = []
        if self._position_id is not None:
            positions.append(PositionInfo(
                position_type=PositionType.LP,
                position_id=self._position_id,
                chain="ethereum",
                protocol="uniswap_v3",
                value_usd=Decimal("0"),
                details={
                    "pool": POOL,
                    "fee_tier": FEE_TIER,
                    "tokens": ["WBTC", "WETH"],
                    "valuation_status": "no_path",
                    "value_usd_unknown": True,
                    "attestations": self._config("binding_attestations", {}),
                },
            ))
        return TeardownPositionSummary(
            deployment_id=getattr(self, "deployment_id", "ethereum_wbtc_weth_exact_lp"),
            timestamp=datetime.now(UTC),
            positions=positions,
        )

    def generate_teardown_intents(self, mode: Any = None, market: MarketSnapshot | None = None) -> list[AnyIntent]:
        self._validate_exact_binding()
        if self._position_id is None:
            return []
        return [self._close_intent("manual")]

    def get_teardown_profile(self):
        from almanak.framework.teardown import TeardownAssetPolicy, TeardownProfile

        return TeardownProfile(
            natural_exit_assets=["WBTC", "WETH"],
            original_entry_assets=["WBTC", "WETH"],
            recommended_target=None,
            estimated_steps=1,
            chains_involved=["ethereum"],
            has_lp_positions=True,
            preferred_asset_policy=TeardownAssetPolicy.KEEP_OUTPUTS,
        )

    def get_status(self) -> dict[str, Any]:
        stop_rate = None
        if self._entry_pair_rate is not None:
            stop_rate = self._entry_pair_rate * (Decimal("1") - self.stop_loss_pct)
        return {
            "strategy": "ethereum_wbtc_weth_exact_lp",
            "chain": "ethereum",
            "pool": POOL,
            "position_id": self._position_id,
            "entry_pair_rate": str(self._entry_pair_rate) if self._entry_pair_rate is not None else None,
            "stop_pair_rate": str(stop_rate) if stop_rate is not None else None,
            "stopped": self._stopped,
            "teardown_policy": "MANUAL",
        }
