"""Copy the course files into datasets/ and build reduced practice copies of the two
large SQLite databases (movies.db, pcards.db) so they can be downloaded quickly and
queried inside the browser by the tie-out checker.

Usage: python tools/prepare_datasets.py <path-to-materials-folder>
"""
import os
import random
import shutil
import sqlite3
import sys

MAT = sys.argv[1]
OUT = os.path.join(os.path.dirname(__file__), "..", "datasets")
os.makedirs(OUT, exist_ok=True)


def find(name):
    for root, _, files in os.walk(MAT):
        for f in files:
            if f.strip() == name:
                return os.path.join(root, f)
    raise FileNotFoundError(name)


# Files copied unchanged (names stripped of the stray trailing spaces in the originals)
for name in [
    "NYC_Film_Permits.txt",
    "Analytics_mindset_case_studies_ETL_Case3_Excel.xlsx",
    "Analytics_mindset_case_studies_ETL_Case4_Excel.xlsx",
    "Analytics_mindset_case_studies_IntegrateCo_2015payroll.csv",
    "Analytics_mindset_case_studies_IntegrateCo_2016payroll.csv",
    "Analytics_mindset_case_studies_IntegrateCo_jobcodes.csv",
    "songs.db",
    "Chinook_Sqlite.sqlite",
    "data.xlsm",
]:
    shutil.copyfile(find(name), os.path.join(OUT, name))
os.replace(os.path.join(OUT, "data.xlsm"), os.path.join(OUT, "Restaurant_regression_data.xlsm"))


def rebuild(src_path, dst_path, statements):
    if os.path.exists(dst_path):
        os.remove(dst_path)
    dst = sqlite3.connect(dst_path)
    dst.execute("ATTACH DATABASE ? AS src", (src_path,))
    for s in statements:
        dst.execute(s)
    dst.commit()
    dst.execute("DETACH DATABASE src")
    dst.execute("VACUUM")
    dst.close()


# movies.db: keep every rated movie with at least 2,000 votes, and the people linked to it.
rebuild(
    find("movies.db"),
    os.path.join(OUT, "movies.db"),
    [
        "CREATE TABLE movies (id INTEGER, title TEXT NOT NULL, year NUMERIC, PRIMARY KEY(id))",
        "CREATE TABLE ratings (movie_id INTEGER NOT NULL, rating REAL NOT NULL, votes INTEGER NOT NULL)",
        "CREATE TABLE stars (movie_id INTEGER NOT NULL, person_id INTEGER NOT NULL)",
        "CREATE TABLE directors (movie_id INTEGER NOT NULL, person_id INTEGER NOT NULL)",
        "CREATE TABLE people (id INTEGER, name TEXT NOT NULL, birth NUMERIC, PRIMARY KEY(id))",
        "CREATE TEMP TABLE keep AS SELECT movie_id FROM src.ratings WHERE votes >= 2000",
        "INSERT INTO movies SELECT * FROM src.movies WHERE id IN (SELECT movie_id FROM keep)",
        "INSERT INTO ratings SELECT * FROM src.ratings WHERE movie_id IN (SELECT movie_id FROM keep)",
        "INSERT INTO stars SELECT * FROM src.stars WHERE movie_id IN (SELECT movie_id FROM keep)",
        "INSERT INTO directors SELECT * FROM src.directors WHERE movie_id IN (SELECT movie_id FROM keep)",
        "INSERT INTO people SELECT * FROM src.people WHERE id IN "
        "(SELECT person_id FROM stars UNION SELECT person_id FROM directors)",
    ],
)

# pcards.db: 2013 and 2014 transactions (the audit year and its comparison year) for a fixed
# random 25% of cardholders. Keeping whole cardholders preserves per-person totals.
src = sqlite3.connect(find("pcards.db"))
names = sorted(r[0] for r in src.execute(
    "SELECT DISTINCT FullName FROM pcards WHERE Year IN (2013, 2014)"))
src.close()
random.seed(20261126)
keep = random.sample(names, k=len(names) // 4)
tmp = sqlite3.connect(":memory:")
dst_path = os.path.join(OUT, "pcards.db")
if os.path.exists(dst_path):
    os.remove(dst_path)
dst = sqlite3.connect(dst_path)
dst.execute("ATTACH DATABASE ? AS src", (find("pcards.db"),))
dst.execute("CREATE TEMP TABLE keep(name TEXT PRIMARY KEY)")
dst.executemany("INSERT INTO keep VALUES (?)", [(n,) for n in keep])
dst.execute(
    'CREATE TABLE "pcards" ("Year" INTEGER, "Month" INTEGER, "FullName" TEXT, "ID" INTEGER, '
    '"AgencyNumber" INTEGER, "AgencyName" TEXT, "CardholderLastName" TEXT, '
    '"CardholderFirstInitial" TEXT, "Description" TEXT, "Amount" REAL, "Vendor" TEXT, '
    '"TransactionDate" TEXT, "PostedDate" TEXT, "MCC" TEXT)')
dst.execute("INSERT INTO pcards SELECT * FROM src.pcards WHERE Year IN (2013, 2014) "
            "AND FullName IN (SELECT name FROM keep) ORDER BY Year, Month, ID")
dst.commit()
dst.execute("DETACH DATABASE src")
dst.execute("VACUUM")
dst.close()

for f in sorted(os.listdir(OUT)):
    print(f"{os.path.getsize(os.path.join(OUT, f)) / 1e6:8.2f} MB  {f}")
