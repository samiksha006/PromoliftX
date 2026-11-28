"""Weekly demand forecasting with rolling-origin evaluation against simple baselines.

Series: weekly non-fuel net sales, full weeks only (week 1 and 102 are partial). There is no calendar anchor, so no
seasonality is modelled or claimed. Models: naive, 8-week mean, ETS(A,N,N), ETS(A,Ad,N). The best model by rolling MAE is used
for the forecast; prediction intervals come from the ETS model (or residual spread for the baselines).
"""

from __future__ import annotations

import warnings
from typing import Any, Mapping

import numpy as np
import pandas as pd
from statsmodels.tsa.exponential_smoothing.ets import ETSModel

MODELS = ["naive", "mean of last 8 weeks", "ETS(A,N,N)", "ETS(A,Ad,N)"]


def _fit_predict(name: str, y: np.ndarray, h: int) -> np.ndarray:
    if name == "naive":
        return np.repeat(y[-1], h)
    if name == "mean of last 8 weeks":
        return np.repeat(y[-8:].mean(), h)
    trend = "add" if name == "ETS(A,Ad,N)" else None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=UserWarning)           # statsmodels optimiser chatter on short series
        res = ETSModel(pd.Series(np.asarray(y, dtype=float)), error="add", trend=trend, damped_trend=trend is not None).fit(disp=False)
    return np.asarray(res.forecast(h))


def rolling_evaluation(y: np.ndarray, initial: int, horizon: int, step: int) -> pd.DataFrame:
    scale = np.mean(np.abs(np.diff(y[:initial])))                      # MASE scale: in-sample one-step naive MAE
    rows = []
    for origin in range(initial, len(y) - horizon + 1, step):
        train, actual = y[:origin], y[origin:origin + horizon]
        for m in MODELS:
            f = _fit_predict(m, train, horizon)
            err = actual - f
            rows.append({"model": m, "origin_week_index": origin, "mae": np.mean(np.abs(err)), "rmse": np.sqrt(np.mean(err ** 2)),
                         "mape": np.mean(np.abs(err) / np.abs(actual)) * 100, "mase": np.mean(np.abs(err)) / scale})
    d = pd.DataFrame(rows)
    out = d.groupby("model").agg(mae=("mae", "mean"), rmse=("rmse", "mean"), mape_pct=("mape", "mean"), mase=("mase", "mean"), origins=("origin_week_index", "nunique")).reset_index()
    out["rank_by_mae"] = out["mae"].rank(method="min").astype(int)
    return out.sort_values("rank_by_mae").reset_index(drop=True)


def forecast_future(y: np.ndarray, best: str, horizon: int, first_future_week: int) -> pd.DataFrame:
    weeks = np.arange(first_future_week, first_future_week + horizon)
    if best.startswith("ETS"):
        trend = "add" if best == "ETS(A,Ad,N)" else None
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=UserWarning)
            res = ETSModel(pd.Series(np.asarray(y, dtype=float)), error="add", trend=trend, damped_trend=trend is not None).fit(disp=False)
            pred = res.get_prediction(start=len(y), end=len(y) + horizon - 1)
            f95, f80 = pred.summary_frame(alpha=0.05), pred.summary_frame(alpha=0.20)
        return pd.DataFrame({"WEEK_NO": weeks, "forecast": f95["mean"].to_numpy(), "lo80": f80["pi_lower"].to_numpy(), "hi80": f80["pi_upper"].to_numpy(),
                             "lo95": f95["pi_lower"].to_numpy(), "hi95": f95["pi_upper"].to_numpy(), "model": best})
    f = _fit_predict(best, y, horizon)
    resid = np.std(np.diff(y), ddof=1) / np.sqrt(2)
    steps = np.sqrt(np.arange(1, horizon + 1))
    return pd.DataFrame({"WEEK_NO": weeks, "forecast": f, "lo80": f - 1.2816 * resid * steps, "hi80": f + 1.2816 * resid * steps,
                         "lo95": f - 1.96 * resid * steps, "hi95": f + 1.96 * resid * steps, "model": best})


def run_forecast(series: pd.Series, cfg: Mapping[str, Any], label: str) -> dict[str, pd.DataFrame]:
    """``series`` indexed by WEEK_NO (full weeks only)."""
    y = series.to_numpy(dtype=float)
    ev = rolling_evaluation(y, int(cfg["forecast_initial_weeks"]), int(cfg["forecast_horizon"]), int(cfg["forecast_step"]))
    best = ev.iloc[0]["model"]
    fut = forecast_future(y, best, int(cfg["forecast_future_weeks"]), int(series.index.max()) + 1)
    ev.insert(0, "series", label)
    fut.insert(0, "series", label)
    fut["evidence_label"] = "Predicted (statistical forecast; conditional on the observed window; no calendar/seasonality modelled)"
    ev["selected"] = ev["model"] == best
    return {"evaluation": ev, "forecast": fut}
