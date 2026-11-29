"""Shared UI helpers for the PromoLift X Streamlit app: data access, evidence badges, KPI cards, empty/error states."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.app_services import store
from src.settings import load_settings

PALETTE = {"primary": "#1F6FEB", "secondary": "#6E7BF2", "good": "#2DA44E", "warn": "#D4A72C", "bad": "#CF222E", "muted": "#8B97A8"}
SEQ = ["#1F6FEB", "#6E7BF2", "#2DA44E", "#D4A72C", "#CF222E", "#8250DF", "#0E7C86", "#8B97A8"]
EVIDENCE = {
    "Observed": ("#2DA44E", "Computed directly from the transaction / campaign data."),
    "Estimated": ("#1F6FEB", "Statistical estimate or association from observational data; not a proven causal effect."),
    "Predicted": ("#8250DF", "Model prediction or forecast; validated on later periods, not an observed outcome."),
    "Simulated": ("#D4A72C", "Scenario output that depends on assumptions you can change; not business actuals."),
    "Assumption": ("#CF222E", "An input chosen by the user or by config; the dataset contains no such data."),
}
CSS = """
<style>
div[data-testid="stMetric"] {background:#F3F6FB; border:1px solid #E1E7F0; border-radius:10px; padding:10px 14px;}
.pl-badge {display:inline-block; padding:2px 10px; border-radius:999px; color:white; font-size:0.78rem; font-weight:600; margin-right:6px;}
.pl-note {border-left:4px solid #1F6FEB; background:#F3F6FB; padding:8px 14px; border-radius:4px; margin:6px 0 12px 0; font-size:0.92rem;}
.pl-caveat {border-left:4px solid #D4A72C; background:#FFF8E1; padding:8px 14px; border-radius:4px; margin:6px 0 12px 0; font-size:0.92rem;}
</style>
"""


@st.cache_resource
def settings():
    return load_settings()


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def badge(kind: str) -> str:
    color, tip = EVIDENCE[kind]
    return f'<span class="pl-badge" style="background:{color}" title="{tip}">{kind}</span>'


def badges(*kinds: str) -> None:
    st.markdown(" ".join(badge(k) for k in kinds), unsafe_allow_html=True)


def note(text: str) -> None:
    st.markdown(f'<div class="pl-note">{text}</div>', unsafe_allow_html=True)


def caveat(text: str) -> None:
    st.markdown(f'<div class="pl-caveat"><b>Read with care.</b> {text}</div>', unsafe_allow_html=True)


def header(title: str, subtitle: str, *kinds: str) -> None:
    inject_css()
    st.title(title)
    st.caption(subtitle)
    if kinds:
        badges(*kinds)


def current_run() -> store.Run:
    """The run chosen in the sidebar (or the latest published run). Stops the page with instructions if none exists."""
    s = settings()
    try:
        runs = {r.run_id: r for r in store.list_runs(s)}
        chosen = st.session_state.get("run_id")
        if chosen in runs:
            return runs[chosen]
        return store.latest_run(s)
    except store.RunNotFound as e:
        st.error(str(e))
        st.info("The app reads published pipeline runs. See docs/INSTALL_WINDOWS.md (data preparation) for how to build one.")
        st.stop()


@st.cache_data(show_spinner="Loading data…")
def _read(path: str, name: str, columns: tuple[str, ...] | None) -> pd.DataFrame:
    return store.Run(Path(path).name, Path(path)).table(name, list(columns) if columns else None)


def table(name: str, columns: list[str] | None = None, required: bool = True) -> pd.DataFrame | None:
    """Load a table from the current run. Missing tables produce a clear message (and stop the page when ``required``)."""
    run = current_run()
    try:
        return _read(str(run.path), name, tuple(columns) if columns else None)
    except store.TableMissing as e:
        st.warning(f"{e}. Re-run the pipeline to produce it.")
        if required:
            st.stop()
        return None


def run_json(name: str):
    run = current_run()
    try:
        return run.json(name)
    except store.TableMissing:
        return None


def footer() -> None:
    run = current_run()
    st.divider()
    st.caption(f"Run `{run.run_id}` · all figures are computed from this published, immutable pipeline run · household identifiers are pseudonymous keys from the dataset.")


def money(x: float, decimals: int = 0) -> str:
    return f"${x:,.{decimals}f}"


def pct(x: float, decimals: int = 1) -> str:
    return "n/a" if pd.isna(x) else f"{100 * x:.{decimals}f}%"


def show_df(df: pd.DataFrame, name: str, height: int | str = "content", key: str | None = None) -> None:
    """Table plus a CSV download button (downloadable analytical report)."""
    st.dataframe(df, width="stretch", hide_index=True, height=height)
    st.download_button("Download CSV", df.to_csv(index=False).encode("utf-8"), file_name=f"{name}.csv", mime="text/csv", key=key or f"dl_{name}")


def plot(fig: go.Figure, key: str | None = None, height: int = 380) -> None:
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=40, b=10), colorway=SEQ, template="plotly_white", legend=dict(orientation="h", y=-0.2))
    st.plotly_chart(fig, width="stretch", key=key)


def empty_state(msg: str) -> None:
    st.info(msg)
