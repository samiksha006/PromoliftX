"""PromoLift X — Streamlit entry point.  Run:  streamlit run app/main.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st

from app import ui
from src.app_services import store

st.set_page_config(page_title="PromoLift X", page_icon="📈", layout="wide", initial_sidebar_state="expanded")
ui.inject_css()

pages = [
    st.Page("views/executive.py", title="Executive Dashboard", icon="🏠", default=True),
    st.Page("views/sales.py", title="Sales Analytics", icon="📊"),
    st.Page("views/customers.py", title="Customer Intelligence", icon="👥"),
    st.Page("views/promotions.py", title="Promotion Analytics", icon="🏷️"),
    st.Page("views/products.py", title="Product Intelligence", icon="🛒"),
    st.Page("views/predictive.py", title="Predictive Insights", icon="🔮"),
    st.Page("views/simulator.py", title="Promotion Optimization & Simulator", icon="🧪"),
    st.Page("views/monitoring.py", title="Data Quality & Pipeline Monitoring", icon="🛠️"),
    st.Page("views/about.py", title="Methodology & About", icon="📘"),
]
nav = st.navigation(pages)

with st.sidebar:
    st.markdown("### PromoLift X")
    st.caption("Retail promotion intelligence · Dunnhumby *The Complete Journey*")
    try:
        runs = store.list_runs(ui.settings())
        if runs:
            ids = [r.run_id for r in runs][::-1]
            st.selectbox("Pipeline run", ids, key="run_id", help="Published analytics runs are immutable; the latest is selected by default.")
        else:
            st.warning("No published run yet.")
    except Exception as exc:  # defensive: the sidebar must never break navigation
        st.error(f"Could not list runs: {exc}")
    st.caption("Evidence labels: Observed · Estimated · Predicted · Simulated · Assumption")

nav.run()
