"""Phase 1 data-quality gate tests computed directly from sql/clean.sql."""

from pathlib import Path
import os

import duckdb
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DATA_DIR = PROJECT_ROOT / "1797833337810-zippto_night_owl_v1.1"
CLEAN_SQL_PATH = PROJECT_ROOT / "sql" / "clean.sql"


@pytest.fixture(scope="module")
def db():
    """Run sql/clean.sql in an in-memory DuckDB instance from the raw data folder."""
    sql = CLEAN_SQL_PATH.read_text(encoding="utf-8")
    con = duckdb.connect(":memory:")
    prev_cwd = Path.cwd()
    try:
        os.chdir(RAW_DATA_DIR)
        con.execute(sql)
    finally:
        os.chdir(prev_cwd)
    yield con
    con.close()


def test_raw_row_count(db):
    actual = db.execute("SELECT count(*) FROM raw_orders").fetchone()[0]
    assert actual == 340_249


def test_unique_order_ids(db):
    actual = db.execute("SELECT count(DISTINCT order_id) FROM raw_orders").fetchone()[0]
    assert actual == 336_547


def test_duplicates_removed(db):
    actual = db.execute(
        "SELECT count(*) - count(DISTINCT order_id) FROM raw_orders"
    ).fetchone()[0]
    assert actual == 3_702


def test_utc_rows(db):
    actual = db.execute(
        "SELECT count(*) FROM raw_orders WHERE ends_with(created_at, 'Z')"
    ).fetchone()[0]
    assert actual == 102_224


def test_city_variants(db):
    actual = db.execute(
        """
        SELECT count(*) FROM raw_orders
        WHERE city NOT IN ('Bengaluru', 'Mumbai', 'Gurugram', 'Hyderabad')
        """
    ).fetchone()[0]
    assert actual == 102_359
    null_after = db.execute(
        "SELECT count(*) FROM orders_typed WHERE city IS NULL"
    ).fetchone()[0]
    assert null_after == 0


def test_test_orders_unique(db):
    actual = db.execute(
        "SELECT count(*) FROM orders_dedup WHERE is_test"
    ).fetchone()[0]
    assert actual == 900


def test_clean_delivered(db):
    actual = db.execute("SELECT count(*) FROM fact").fetchone()[0]
    assert actual == 316_981


def test_store_nights(db):
    actual = db.execute("SELECT count(*) FROM store_nights").fetchone()[0]
    assert actual == 896


def test_store_cost(db):
    grid_cost = db.execute(
        """
        SELECT count(*) * (SELECT night_store_cost_per_store_per_night_inr FROM cost)
        FROM store_nights
        """
    ).fetchone()[0]
    fact_cost = db.execute("SELECT round(sum(store_cost), 2) FROM fact").fetchone()[0]
    assert grid_cost == 2_060_800
    assert fact_cost == 2_060_800


def test_no_orphan_refunds(db):
    actual = db.execute(
        """
        SELECT count(*) FROM refunds r
        LEFT JOIN (
            SELECT order_id FROM orders_dedup
            WHERE status = 'DELIVERED' AND NOT is_test
        ) d USING (order_id)
        WHERE d.order_id IS NULL
        """
    ).fetchone()[0]
    assert actual == 0
