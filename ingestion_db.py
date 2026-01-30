#Work with data (DataFrames)
import pandas as pd
import logging
import time
logging.basicConfig(
    filename = "logs/ingestion_db.log",
    level = logging.DEBUG,
    format = "%(asctime)s - %(levelname)s - %(message)s",
    filemode = "a"
)

import os
#Connect Python to databases
from sqlalchemy import create_engine

engine = create_engine("mysql+pymysql://root:@localhost/inventory")

def ingest_db(df, table_name, engine):
    df.to_sql(table_name, con = engine, if_exists = 'replace', index = False)

def load_raw_data():
    start = time.time()
    for files in os.listdir('Dataset'):
        if files.endswith(".csv"):
            df = pd.read_csv('Dataset/' + files)
            logging.info(f"Ingesting {files} in db")
            print(files, df.shape)
            ingest_db(df, files[:-4], engine)
    end = time.time()
    timeTaken = (end - start) / 60
    logging.info("-------Ingestion Completed-------")
    logging.info(f"\nTime Taken for Completion: {timeTaken} minutes")

if __name__ == "main":
    load_raw_data()