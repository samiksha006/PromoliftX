"""Stage ``marts``: load Module 05 tables and build the analytical marts."""

from __future__ import annotations

from src.analytics.loaders import load_dim_household, load_dim_product, load_fact
from src.analytics.marts import build_all_marts, prepare_lines
from src.common.io import RunContext
from src.logging_setup import get_logger
from src.settings import Settings

log = get_logger("stage.marts")


def run(ctx: RunContext, state: dict, settings: Settings) -> None:
    run_dir = settings.module05_run_dir()
    fact = load_fact(run_dir)
    dim_product = load_dim_product(run_dir)
    dim_household = load_dim_household(run_dir)
    log.info("loaded fact %s rows", f"{len(fact):,}")
    lines = prepare_lines(fact, dim_product, settings.cfg["analysis"])
    demo = set(dim_household.loc[~dim_household["is_unknown_member"], "household_key"])
    marts = build_all_marts(lines, demo, settings.cfg)
    for name, df in marts.items():
        ctx.save_table(name, df)
        log.info("mart %s: %s rows", name, f"{len(df):,}")
    state.update(lines=lines, marts=marts, run_dir=run_dir, dim_household=dim_household, demo_households=demo)
