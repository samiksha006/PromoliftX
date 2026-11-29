import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import streamlit as st

from app import ui

ui.header("Methodology & About", "What this project is, how each number is produced, and what the data cannot tell you.")
ROOT = ui.ROOT


def doc(rel: str, fallback: str) -> None:
    p = ROOT / rel
    if p.is_file():
        st.markdown(p.read_text(encoding="utf-8"))
    else:
        st.info(f"{fallback} (document `{rel}` is not part of this installation).")


tabs = st.tabs(["Overview", "Data", "Methods", "Limitations", "Architecture"])
with tabs[0]:
    st.markdown("""
**PromoLift X** turns Dunnhumby's *The Complete Journey* retail data (2,500 loyalty households, 102 weeks) into retail analytics, evaluated predictive models and
assumption-based promotion scenarios. It is built to answer *which customers and products respond to promotions* and *what would a promotion need to achieve to pay off* —
while keeping **observed facts, estimates, predictions and simulations clearly separate**.

| Evidence label | Meaning |
|---|---|
""" + "\n".join(f"| {ui.badge(k)} | {v[1]} |" for k, v in ui.EVIDENCE.items()) + """

**Pages:** Executive Dashboard · Sales Analytics · Customer Intelligence · Promotion Analytics · Product Intelligence · Predictive Insights · Promotion Optimization & Simulator · Data Quality & Pipeline Monitoring.
""", unsafe_allow_html=True)
    run = ui.current_run()
    md = run.metadata()
    st.caption(f"Showing run {run.run_id} · {len(md['outputs'])} published outputs · libraries: pandas {md['libraries'].get('pandas')}, scikit-learn {md['libraries'].get('scikit-learn')}, statsmodels {md['libraries'].get('statsmodels')}")
with tabs[1]:
    doc("docs/DATA_DICTIONARY.md", "The data dictionary")
with tabs[2]:
    doc("docs/METHODOLOGY.md", "The methodology document")
with tabs[3]:
    doc("docs/DATA_LIMITATIONS.md", "The limitations document")
with tabs[4]:
    doc("docs/architecture/ARCHITECTURE.md", "The architecture document")
ui.footer()
