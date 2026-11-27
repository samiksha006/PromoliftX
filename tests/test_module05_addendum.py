import copy
import json
import re
import sqlite3
from pathlib import Path

from src.data.module05.addendum import normalize_metadata, project_relative, write_normalized_metadata

ROOT = Path(__file__).resolve().parents[1]
SQL_FILE = ROOT / "sql" / "analytical" / "module05_examples.sql"


# ---------- metadata normalization ----------
def test_project_relative_handles_windows_posix_and_foreign_paths():
    assert project_relative(r"D:\promoliftX\data\processed\module05\run\x.parquet") == "data/processed/module05/run/x.parquet"
    assert project_relative(r"d:\PROMOLIFTX\data\raw\a b\t.csv") == "data/raw/a b/t.csv"
    assert project_relative("/home/me/promoliftX/data/a.csv") == "data/a.csv"
    assert project_relative(r"E:\elsewhere\file.csv") == "file.csv"


def test_normalize_metadata_is_pure_and_renames_field(tmp_path):
    meta = {"inputs": {"t": {"path": r"D:\promoliftX\data\raw\t.csv", "sha256": "ab"}},
            "fact_lineage": {"source_path": r"D:\promoliftX\data\raw\t.csv", "unmatched_household_rows": 7},
            "validation": {"unmatched_household_rows": 0}, "output_directory": r"D:\promoliftX\data\processed\m5\r"}
    snapshot = copy.deepcopy(meta)
    out = normalize_metadata(meta, "deadbeef")
    assert meta == snapshot                                  # input not mutated
    assert out["inputs"]["t"]["path"] == "data/raw/t.csv"
    assert out["inputs"]["t"]["sha256"] == "ab"              # hashes untouched
    assert out["output_directory"] == "data/processed/m5/r"
    assert out["fact_lineage"]["rows_mapped_to_unknown_member"] == 7
    assert "unmatched_household_rows" not in out["fact_lineage"]
    assert out["validation"]["unmatched_household_rows"] == 0  # validator field retained as-is
    assert out["normalization"]["original_metadata_sha256"] == "deadbeef"


def test_write_normalized_metadata_leaves_original_and_refuses_overwrite(tmp_path):
    src = tmp_path / "module05_metadata.json"
    src.write_text(json.dumps({"fact_lineage": {"unmatched_household_rows": 1}}), encoding="utf-8")
    before = src.read_bytes()
    dst = tmp_path / "sidecar.json"
    write_normalized_metadata(src, dst)
    assert src.read_bytes() == before
    try:
        write_normalized_metadata(src, dst)
    except FileExistsError:
        return
    raise AssertionError("expected FileExistsError")


# ---------- corrected SQL executed on synthetic data ----------
def _statements() -> dict[int, str]:
    text = SQL_FILE.read_text(encoding="utf-8")
    parts = re.split(r"^-- (\d+)\. ", text, flags=re.M)
    out = {}
    for num, body in zip(parts[1::2], parts[2::2]):
        sql = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("--") or "policy-allow" in l)
        out[int(num)] = sql.split("\n", 1)[1] if "\n" in sql else sql
    return out


def _db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.executescript("""
    CREATE TABLE dim_product(PRODUCT_ID TEXT PRIMARY KEY, COMMODITY_DESC TEXT);
    CREATE TABLE dim_household(household_key TEXT PRIMARY KEY, HOMEOWNER_DESC TEXT, is_unknown_member BOOLEAN);
    CREATE TABLE fact_transactions(source_row_id TEXT, household_key TEXT, household_dim_key TEXT,
        BASKET_ID TEXT, PRODUCT_ID TEXT, QUANTITY INT, SALES_VALUE NUMERIC);
    INSERT INTO dim_product VALUES ('p1','MILK'),('p2','BREAD');
    INSERT INTO dim_household VALUES ('H1','Unknown',0),('H2','Homeowner',0),('__UNKNOWN__',NULL,1);
    -- H1,H2 have demographic records; U1,U2,U3 do not. U1 and U2 deliberately reuse BASKET_ID 'B9'.
    INSERT INTO fact_transactions VALUES
     ('1','H1','H1','B1','p1',1,2.0),('2','H1','H1','B1','p2',1,3.0),('3','H2','H2','B2','p1',2,4.0),
     ('4','U1','__UNKNOWN__','B9','p1',1,1.0),('5','U2','__UNKNOWN__','B9','p2',1,5.0),
     ('6','U3','__UNKNOWN__','B7','p1',3,6.0);
    """)
    return db


def test_example3_lists_all_households_including_those_without_demographics():
    rows = dict(_db().execute(_statements()[3]).fetchall())
    assert set(rows) == {"H1", "H2", "U1", "U2", "U3"}


def test_example4_keeps_households_with_shared_basket_ids_separate():
    rows = _db().execute(_statements()[4]).fetchall()
    keys = {(r[0], r[1]) for r in rows}
    assert ("U1", "B9") in keys and ("U2", "B9") in keys
    assert len(rows) == 5


def test_hazard_demonstration_dim_key_grouping_merges_households():
    """Why the rule exists: the original example 4 pattern merges two households."""
    rows = _db().execute(
        "SELECT household_dim_key, BASKET_ID, COUNT(*) FROM fact_transactions "
        "GROUP BY household_dim_key, BASKET_ID").fetchall()
    merged = [r for r in rows if r[0] == "__UNKNOWN__" and r[1] == "B9"]
    assert merged and merged[0][2] == 2          # two different households collapsed into one basket
    assert len(rows) == 4                         # versus 5 correct (household, basket) groups


def test_example6_and_7_distinguish_missing_records_from_unknown_member():
    db = _db()
    cov = {r[0]: (r[1], r[2]) for r in db.execute(_statements()[6]).fetchall()}
    assert cov["has_demographic_record"] == (3, 2)
    assert cov["no_demographic_record"] == (3, 3)
    assert db.execute(_statements()[7]).fetchone() == (3, 3)


def test_example8_literal_unknown_category_is_not_the_unknown_member():
    rows = dict(_db().execute(_statements()[8]).fetchall())
    assert rows == {"Unknown": 1, "Homeowner": 1}   # literal category from a household WITH a record
