"""Auto Trade settings: AT_* env defaults plus dashboard overrides.

Overrides live in the existing bot_settings table under "at_<field>" keys, which the main bot's
SettingsService ignores, so the two systems cannot change each other's settings.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config.settings import ROOT_DIR
from app.database.models import BotSetting

logger = logging.getLogger(__name__)
PREFIX = "at_"


class AutoTradeConfig(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    window_seconds: int = Field(100, ge=1, le=300)
    min_seconds_left: int = Field(0, ge=0, le=299)
    entry_min_ask: float = Field(0.90, ge=0.01, le=0.98)
    reentry_min_ask: float = Field(0.87, ge=0.01, le=0.98)
    max_ask: float = Field(0.94, ge=0.02, le=0.98)
    sell_price: float = Field(0.98, ge=0.03, le=0.99)
    # Early phase: while seconds_left > early_seconds (up to window_seconds) the band and the sell price
    # below apply instead of the ones above. early_seconds 0 = no early phase.
    early_seconds: int = Field(50, ge=0, le=299)
    early_min_ask: float = Field(0.87, ge=0.01, le=0.98)
    early_max_ask: float = Field(0.93, ge=0.02, le=0.98)
    early_sell_price: float = Field(0.96, ge=0.03, le=0.99)
    trade_amount_usdc: float = Field(1.0, gt=0, le=100000)
    stop_loss_pct: float = Field(15.0, ge=0, le=99)
    max_entries_per_market: int = Field(0, ge=0, le=1000)
    max_daily_loss: float = Field(2.0, ge=0)
    daily_profit_target: float = Field(5.0, ge=0)
    min_gap_usd: float = Field(30.0, ge=0, le=1_000_000)
    min_history_seconds: float = Field(2.0, ge=0, le=120)

    # Gap trend guard: UP is not bought when the gap (TWAP60 - price to beat), falling at its recent rate, would drop
    # below min_gap_usd before the market ends (DOWN: rising). Projected at most 30 s ahead. A move against the side
    # of at most min_move (USD over the lookback) is ignored as noise; 0 = every adverse move is projected.
    gap_trend_guard_enabled: bool = True
    gap_trend_lookback_seconds: float = Field(5, gt=0, le=120)
    gap_trend_min_move_usd: float = Field(2.0, ge=0, le=1_000_000)

    crash_guard_enabled: bool = True
    crash_lookback_seconds: float = Field(5, gt=0, le=120)
    crash_drop: float = Field(0.10, gt=0, le=1)
    crash_cooldown_seconds: float = Field(10, ge=0, le=300)

    flip_guard_enabled: bool = True
    flip_lookback_seconds: float = Field(30, gt=0, le=120)
    flip_other_side_min: float = Field(0.80, gt=0.5, le=0.999)
    flip_cooldown_seconds: float = Field(15, ge=0, le=300)

    chop_guard_enabled: bool = True
    chop_window_seconds: float = Field(10, gt=0, le=120)
    chop_min_move: float = Field(0.02, gt=0, le=1)
    chop_max_swings: int = Field(3, ge=1, le=100)
    chop_min_path: float = Field(0.08, gt=0, le=10)
    chop_max_er: float = Field(0.25, ge=0, le=1)
    calm_seconds: float = Field(3, ge=0, le=60)
    calm_range: float = Field(0.02, ge=0, le=1)

    max_spread: float = Field(0.05, ge=0, le=1)

    min_z: float = Field(0.4, ge=0, le=10)
    vol_short_seconds: float = Field(20, ge=5, le=600)
    vol_long_seconds: float = Field(120, ge=10, le=600)
    vol_spike_ratio: float = Field(2.0, ge=0, le=100)

    jump_guard_enabled: bool = True
    jump_lookback_seconds: float = Field(3, gt=0, le=60)
    jump_min_move: float = Field(0.05, gt=0, le=1)
    jump_z: float = Field(6, ge=0, le=100)

    feature_log_file: str = Field("data/autotrade_features.csv", max_length=260)

    @model_validator(mode="after")
    def _check_ranges(self) -> "AutoTradeConfig":
        if not (self.entry_min_ask < self.max_ask and self.reentry_min_ask < self.max_ask):
            raise ValueError("entry_min_ask and reentry_min_ask must be below max_ask")
        if not self.max_ask < self.sell_price:
            raise ValueError("max_ask must be below sell_price")
        if not self.early_min_ask < self.early_max_ask < self.early_sell_price:
            raise ValueError("early_min_ask must be below early_max_ask, which must be below early_sell_price")
        if self.min_seconds_left >= self.window_seconds:
            raise ValueError("min_seconds_left must be below window_seconds")
        if self.vol_short_seconds >= self.vol_long_seconds:
            raise ValueError("vol_short_seconds must be below vol_long_seconds")
        return self

    # ---- phase helpers: seconds_left None = the normal (late) values
    def is_early(self, seconds_left: float | None) -> bool:
        return seconds_left is not None and self.early_seconds > 0 and seconds_left > self.early_seconds

    def min_ask_at(self, completed_cycles: int, seconds_left: float | None = None) -> float:
        if self.is_early(seconds_left):
            return self.early_min_ask
        return self.reentry_min_ask if completed_cycles > 0 else self.entry_min_ask

    def max_ask_at(self, seconds_left: float | None = None) -> float:
        return self.early_max_ask if self.is_early(seconds_left) else self.max_ask

    def sell_price_at(self, seconds_left: float | None = None) -> float:
        return self.early_sell_price if self.is_early(seconds_left) else self.sell_price


class AutoTradeEnv(AutoTradeConfig, BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=PREFIX, env_file=str(ROOT_DIR / ".env"), env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )


# the log path is a server file: it comes from .env only, never from the API
OVERRIDABLE = tuple(k for k in AutoTradeConfig.model_fields if k != "feature_log_file")


class AutoTradeSettingsService:
    def __init__(self, defaults: AutoTradeConfig | None = None) -> None:
        self._defaults = (defaults or AutoTradeEnv()).model_dump()
        self._overrides: dict[str, Any] = {}

    def load(self, session: Session) -> None:
        self._overrides = {}
        for key in OVERRIDABLE:
            row = session.get(BotSetting, PREFIX + key)
            if row is not None:
                self._overrides[key] = row.value

    def get(self) -> AutoTradeConfig:
        try:
            return AutoTradeConfig(**{**self._defaults, **self._overrides})
        except ValidationError as exc:
            logger.error("Saved Auto Trade settings are invalid, using .env values: %s", str(exc)[:300])
            return AutoTradeConfig(**self._defaults)

    def update(self, session: Session, changes: dict[str, Any]) -> AutoTradeConfig:
        clean = {k: v for k, v in changes.items() if k in OVERRIDABLE and v is not None}
        if not clean:
            raise ValueError("no supported settings supplied")
        valid = AutoTradeConfig(**{**self._defaults, **self._overrides, **clean})
        for key in clean:
            value = getattr(valid, key)
            row = session.get(BotSetting, PREFIX + key)
            if row is None:
                session.add(BotSetting(key=PREFIX + key, value=value))
            else:
                row.value = value
            self._overrides[key] = value
        session.commit()
        return self.get()

    def reset(self, session: Session) -> AutoTradeConfig:
        session.execute(delete(BotSetting).where(BotSetting.key.in_([PREFIX + k for k in OVERRIDABLE])))
        session.commit()
        self._overrides = {}
        return self.get()
