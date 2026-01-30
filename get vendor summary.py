# vendor_summary_etl.py
import time
import logging
import pandas as pd
from sqlalchemy import create_engine, text

# === local reference (developer-uploaded image) ===
# (file uploaded earlier in session; path below can be transformed to URL externally)
PROJECT_FLOW_IMAGE = "file:///mnt/data/Screenshot 2025-11-20 175836.png"

# === config ===
DB_URI = "mysql+pymysql://root:@localhost:3306/inventory"   # update if needed
engine = create_engine(DB_URI, pool_pre_ping=True)

LOG_FILE = "logs/get_vendor_summary.log"
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    filemode="a"
)

# === SQL templates (MySQL) ===
SQL_DROP_PURCHASE_SUMMARY = "DROP TABLE IF EXISTS purchase_summary;"
SQL_CREATE_PURCHASE_SUMMARY = """
CREATE TABLE purchase_summary AS
SELECT
    p.VendorNumber,
    p.VendorName,
    p.Brand,
    p.Description,
    p.PurchasePrice,
    pp.Price AS ActualPrice,
    pp.Volume,
    SUM(p.Quantity)  AS TotalPurchaseQuantity,
    SUM(p.Dollars)   AS TotalPurchaseDollars
FROM purchases p
JOIN purchase_prices pp
    ON p.Brand = pp.Brand
WHERE p.PurchasePrice > 0
GROUP BY
    p.VendorNumber,
    p.VendorName,
    p.Brand,
    p.Description,
    p.PurchasePrice,
    pp.Price,
    pp.Volume;
"""

SQL_DROP_SALES_SUMMARY = "DROP TABLE IF EXISTS sales_summary;"
SQL_CREATE_SALES_SUMMARY = """
CREATE TABLE sales_summary AS
SELECT
    VendorNo,
    Brand,
    SUM(SalesQuantity) AS TotalSalesQuantity,
    SUM(SalesDollars)  AS TotalSalesDollars,
    SUM(SalesPrice)    AS TotalSalesPrice,
    SUM(ExciseTax)     AS TotalExciseTax
FROM sales
GROUP BY VendorNo, Brand;
"""

SQL_DROP_FREIGHT_SUMMARY = "DROP TABLE IF EXISTS freight_summary;"
SQL_CREATE_FREIGHT_SUMMARY = """
CREATE TABLE freight_summary AS
SELECT
    VendorNumber,
    SUM(Freight) AS FreightCost
FROM vendor_invoice
GROUP BY VendorNumber;
"""

SQL_DROP_VENDOR_SALES_SUMMARY = "DROP TABLE IF EXISTS vendor_sales_summary;"
SQL_CREATE_VENDOR_SALES_SUMMARY = """
CREATE TABLE vendor_sales_summary AS
SELECT
    ps.VendorNumber,
    ps.VendorName,
    ps.Brand,
    ps.Description,
    ps.PurchasePrice,
    ps.ActualPrice,
    ps.Volume,
    ps.TotalPurchaseQuantity,
    ps.TotalPurchaseDollars,
    IFNULL(ss.TotalSalesQuantity, 0)  AS TotalSalesQuantity,
    IFNULL(ss.TotalSalesDollars, 0)   AS TotalSalesDollars,
    IFNULL(ss.TotalSalesPrice, 0)     AS TotalSalesPrice,
    IFNULL(ss.TotalExciseTax, 0)      AS TotalExciseTax,
    IFNULL(fs.FreightCost, 0)         AS FreightCost,
    -- KPIs:
    (IFNULL(ss.TotalSalesDollars,0) - IFNULL(ps.TotalPurchaseDollars,0)) AS GrossProfit,
    (
      (IFNULL(ss.TotalSalesDollars,0) - IFNULL(ps.TotalPurchaseDollars,0))
      / NULLIF(IFNULL(ss.TotalSalesDollars,0),0)
    ) * 100 AS ProfitMargin,
    (IFNULL(ss.TotalSalesQuantity,0) / NULLIF(IFNULL(ps.TotalPurchaseQuantity,0),0)) AS StockTurnover,
    (IFNULL(ss.TotalSalesDollars,0) / NULLIF(IFNULL(ps.TotalPurchaseDollars,0),0)) AS SalesToPurchaseRatio
FROM purchase_summary ps
LEFT JOIN sales_summary ss
  ON ps.VendorNumber = ss.VendorNo
 AND ps.Brand       = ss.Brand
LEFT JOIN freight_summary fs
  ON ps.VendorNumber = fs.VendorNumber
ORDER BY ps.TotalPurchaseDollars DESC;
"""

SQL_INDEXES = [
    # indexes on base tables to speed up summary creation (run once; harmless if already exists)
    "ALTER TABLE purchases ADD INDEX IF NOT EXISTS idx_purchases_vendor_brand (VendorNumber, Brand);",
    "ALTER TABLE purchase_prices ADD INDEX IF NOT EXISTS idx_pp_brand (Brand);",
    "ALTER TABLE sales ADD INDEX IF NOT EXISTS idx_sales_vendor_brand (VendorNo, Brand);",
    "ALTER TABLE vendor_invoice ADD INDEX IF NOT EXISTS idx_vi_vendor (VendorNumber);",
    # indexes on summary tables after creation
    "ALTER TABLE purchase_summary ADD INDEX idx_ps_vendor_brand (VendorNumber, Brand);",
    "ALTER TABLE sales_summary ADD INDEX idx_ss_vendor_brand (VendorNo, Brand);",
    "ALTER TABLE freight_summary ADD INDEX idx_fs_vendor (VendorNumber);",
    "ALTER TABLE vendor_sales_summary ADD INDEX idx_vss_vendor_brand (VendorNumber, Brand);"
]

# Note: MySQL < 8 may not accept "IF NOT EXISTS" in ALTER TABLE ADD INDEX;
# if your MySQL version doesn't accept it, run plain ALTER without the IF NOT EXISTS clause or handle errors.

def run_sql_statements(statements):
    """Run a list of SQL statements inside a transaction one by one."""
    with engine.begin() as conn:
        for stmt in statements:
            logging.info("Executing SQL: %s", stmt.strip().splitlines()[0])
            try:
                conn.execute(text(stmt))
            except Exception as e:
                logging.exception("SQL failed: %s", e)
                # continue or re-raise depending on policy; here we raise to stop early
                raise

def create_or_refresh_summaries():
    start_ts = time.time()
    logging.info("Starting refresh of summary tables")

    # 1) create summary tables (drop if exist then create from base tables)
    run_sql_statements([
        SQL_DROP_PURCHASE_SUMMARY,
        SQL_CREATE_PURCHASE_SUMMARY,
        SQL_DROP_SALES_SUMMARY,
        SQL_CREATE_SALES_SUMMARY,
        SQL_DROP_FREIGHT_SUMMARY,
        SQL_CREATE_FREIGHT_SUMMARY
    ])
    logging.info("Summary tables purchase_summary, sales_summary, freight_summary created")

    # 2) create final vendor_sales_summary from the smaller summary tables
    run_sql_statements([
        SQL_DROP_VENDOR_SALES_SUMMARY,
        SQL_CREATE_VENDOR_SALES_SUMMARY
    ])
    logging.info("vendor_sales_summary created")

    # 3) create indexes (wrap in try to continue even if index creation fails)
    for idx_sql in SQL_INDEXES:
        try:
            with engine.begin() as conn:
                conn.execute(text(idx_sql))
        except Exception:
            # some MySQL versions don't accept "IF NOT EXISTS" for index; try without IF NOT EXISTS
            if "IF NOT EXISTS" in idx_sql:
                fallback = idx_sql.replace(" IF NOT EXISTS", "")
                with engine.begin() as conn:
                    conn.execute(text(fallback))
            else:
                logging.exception("Failed to create index with SQL: %s", idx_sql)
    elapsed = (time.time() - start_ts) / 60.0
    logging.info("Summary refresh completed in %.2f minutes", elapsed)

def validate_and_fetch_sample(sample_n=1000):
    """Quick validation: return row counts and a small sample DataFrame"""
    with engine.connect() as conn:
        counts = {}
        for t in ["purchase_summary", "sales_summary", "freight_summary", "vendor_sales_summary"]:
            try:
                cnt = conn.execute(text(f"SELECT COUNT(*) AS cnt FROM {t}")).fetchone()[0]
            except Exception:
                cnt = None
            counts[t] = cnt
        # fetch small sample from final table
        sample_df = pd.read_sql("SELECT * FROM vendor_sales_summary LIMIT :n", con=engine, params={"n": sample_n})
    logging.info("Row counts: %s", counts)
    return counts, sample_df

if __name__ == "__main__":
    try:
        logging.info("=== Vendor summary ETL started ===")
        create_or_refresh_summaries()
        counts, sample_df = validate_and_fetch_sample(sample_n=500)
        logging.info("Sample head:\n%s", sample_df.head().to_string())
        print("Row counts:", counts)
        print("Sample (first 5 rows):")
        print(sample_df.head())
        logging.info("=== Vendor summary ETL completed ===")
    except Exception as e:
        logging.exception("Vendor summary ETL failed: %s", e)
        raise
