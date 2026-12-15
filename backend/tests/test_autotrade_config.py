import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.autotrade.config import AutoTradeConfig, AutoTradeEnv, AutoTradeSettingsService
from app.database.models import Base


def test_defaults_match_the_spec():
    c = AutoTradeConfig()
    assert (c.window_seconds, c.entry_min_ask, c.reentry_min_ask, c.max_ask, c.sell_price) == (100, 0.90, 0.87, 0.94, 0.98)


@pytest.mark.parametrize("bad", [{"max_ask": 0.98}, {"entry_min_ask": 0.94}, {"sell_price": 1.0}, {"min_seconds_left": 100},
                                 {"early_max_ask": 0.96}, {"early_min_ask": 0.93}, {"early_sell_price": 0.93}])
def test_invalid_settings_are_rejected(bad):
    with pytest.raises(ValueError):
        AutoTradeConfig(**bad)


def test_env_prefix(monkeypatch):
    monkeypatch.setenv("AT_MAX_ASK", "0.93")
    assert AutoTradeEnv().max_ask == 0.93


def test_update_persists_and_reset():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        service = AutoTradeSettingsService(AutoTradeConfig())
        service.update(session, {"max_ask": 0.93})
        with pytest.raises(ValueError):
            service.update(session, {"max_ask": 0.99})
        reloaded = AutoTradeSettingsService(AutoTradeConfig())
        reloaded.load(session)
        assert reloaded.get().max_ask == 0.93
        assert reloaded.reset(session).max_ask == 0.94


def test_early_phase_defaults_and_helpers():
    c = AutoTradeConfig()
    assert (c.early_seconds, c.early_min_ask, c.early_max_ask, c.early_sell_price) == (50, 0.87, 0.93, 0.96)
    assert (c.min_ask_at(0, 80), c.max_ask_at(80), c.sell_price_at(80)) == (0.87, 0.93, 0.96)
    assert (c.min_ask_at(0, 50), c.max_ask_at(50), c.sell_price_at(50)) == (0.90, 0.94, 0.98)
    assert c.min_ask_at(1, 50) == 0.87 and c.min_ask_at(0) == 0.90 and c.sell_price_at() == 0.98
