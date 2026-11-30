"""高优先级 Bug 回归测试 (移植自上游 99b4ad9a, 仅保留 fork 适用子集):
- Bug #6: share_capital 缺失 announce_date 不回退 period_end (防未来函数)
- Bug #7: 策略选股排序 nulls_last=True + 矩阵升序策略不二次反转

上游同提交中的 Bug #4 (hfq 共享矩阵二次后复权) / #5 (minute_replay._trigger_hhmm
时区) / #8 (模拟盘定版估值) 依赖 fork 不存在的 price_basis、minute_replay 与
paper 模块, 不适用本仓库, 未移植。
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from app.share_capital import apply_historical_float_shares
from app.strategy.engine import StrategyDataContext, StrategyEngine


# ── Bug #6: share_capital 缺失 announce_date 不回退 period_end ─────────
def test_share_capital_does_not_leak_period_end_without_announce_date():
    rows = pl.DataFrame({
        "symbol": ["000001.SZ", "000001.SZ"],
        "date": [date(2025, 2, 10), date(2025, 5, 10)],
        "float_shares": [100.0, 100.0],
    })
    # 年报 period_end=2024-12-31 但缺 announce_date → 不得泄露到 2025-02-10
    shares_missing_ann = pl.DataFrame({
        "symbol": ["000001.SZ", "000001.SZ"],
        "period_end": ["2024-12-31", "2025-03-31"],
        "announce_date": [None, "2025-04-28"],
        "float_shares": [200.0, 300.0],
    })
    out = apply_historical_float_shares(rows, shares_missing_ann, today=date(2026, 1, 1))
    assert out["float_shares"].to_list() == [100.0, 300.0]

    # 完全不含 announce_date 列时安全回退原值, 不按 period_end 生效
    shares_no_col = shares_missing_ann.drop("announce_date")
    out_no_col = apply_historical_float_shares(rows, shares_no_col, today=date(2026, 1, 1))
    assert out_no_col["float_shares"].to_list() == [100.0, 100.0]


# ── Bug #7: 选股排序 nulls_last + 矩阵升序策略不二次反转 ───────────────
def test_polars_strategy_sort_puts_null_scores_last(tmp_path: Path):
    strat_dir = tmp_path / "strats"
    strat_dir.mkdir()
    (strat_dir / "s_null.py").write_text(
        '''
import polars as pl

META = {
    "id": "s_null",
    "name": "s_null",
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "order_by": "custom_metric",
    "descending": True,
    "limit": 2,
}
EXECUTION_BACKEND = "polars_expr"

def filter(df, params):
    return pl.lit(True)
''',
        encoding="utf-8",
    )
    engine = StrategyEngine(strategy_dirs=[strat_dir])
    current = pl.DataFrame({
        "symbol": ["A", "B", "C"],
        "close": [10.0, 10.0, 10.0],
        "volume": [1e6, 1e6, 1e6],
        "amount": [5e8, 5e8, 5e8],
        "custom_metric": [None, 80.0, 95.0],
    })
    ctx = StrategyDataContext(asset_type="stock", timeframe="1d", as_of=date(2026, 1, 5), current=current)
    res = engine.run("s_null", ctx, overrides={"basic_filter": {"enabled": False}})
    assert [r["symbol"] for r in res.rows] == ["C", "B"]


def test_matrix_strategy_ascending_order_not_double_reversed(tmp_path: Path):
    """descending=False 策略由 build_matrix_score 取负后, _run_matrix_strategy 应按数值最小的标的排第一。"""
    strat_dir = tmp_path / "strats"
    strat_dir.mkdir()
    (strat_dir / "s_asc.py").write_text(
        '''
import numpy as np
from app.backtest.matrix import MarketDataMatrix, SignalMatrix, make_signal_matrix

META = {
    "id": "s_asc",
    "name": "s_asc",
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "order_by": "close",
    "descending": False,
    "limit": 2,
}
EXECUTION_BACKEND = "matrix_native"

class _AscMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset()

    def required_warmup_bars(self, params: dict) -> int:
        return 0

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        entry = np.ones(market.shape, dtype=np.uint8)
        return make_signal_matrix(market.shape, entry=entry)

MATRIX_STRATEGY = _AscMatrixStrategy()
''',
        encoding="utf-8",
    )
    engine = StrategyEngine(strategy_dirs=[strat_dir])
    day = date(2026, 1, 5)
    history = pl.DataFrame({
        "symbol": ["LOW", "MID", "HIGH"],
        "date": [day, day, day],
        "open": [5.0, 15.0, 30.0],
        "high": [5.5, 15.5, 30.5],
        "low": [4.5, 14.5, 29.5],
        "close": [5.0, 15.0, 30.0],
        "volume": [1e6, 1e6, 1e6],
        "amount": [5e8, 5e8, 5e8],
        "name": ["低价", "中价", "高价"],
    })
    ctx = StrategyDataContext(
        asset_type="stock", timeframe="1d", as_of=day, current=history, history=history,
    )
    res = engine.run("s_asc", ctx, overrides={"basic_filter": {"enabled": False}})
    assert [r["symbol"] for r in res.rows] == ["LOW", "MID"]
