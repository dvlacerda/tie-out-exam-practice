"""Build data/bank.json: the data-manipulation question bank, answer keys and exams.

Every expected value is computed here from the course files in datasets/, never typed by
hand. Excel questions get one or more "tie-out" fields (a count, a control total, a key
item). SQL questions get a reference query that the browser runs against the same database
file, plus "mistake" variants used to diagnose a wrong result.

Usage: python tools/build_bank.py
"""
import json
import os
import random
import re
import sqlite3

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(__file__), "..")
D = os.path.join(ROOT, "datasets")

FILES = {
    "film": {
        "name": "NYC film permits", "subject": "Excel", "case": "Excel part 1 · PwC Excel assignment",
        "file": "NYC_Film_Permits.txt",
        "note": "Comma-delimited text with US-style dates (month/day/year) and text qualifiers "
                "around fields that contain commas. One row per permit.",
    },
    "codes": {
        "name": "Employee codes (ETL case 3)", "subject": "Excel", "case": "Excel part 2 · ETL case 3",
        "file": "Analytics_mindset_case_studies_ETL_Case3_Excel.xlsx",
        "note": "Sheet “Case 3 data”. EmployeeCode = Location + EmpID + “-” + PlantID + PayPeriod. "
                "Location codes: ARG, AUS, Canada, ENG, GER, Japan, MEX, US. PlantIDs restart at 1 in "
                "every country. PayPeriod M or Mo = monthly, W or We = weekly.",
    },
    "journal": {
        "name": "Hotel journal entries (ETL case 4)", "subject": "Excel", "case": "Excel part 2 · ETL case 4",
        "file": "Analytics_mindset_case_studies_ETL_Case4_Excel.xlsx",
        "note": "Sheets JELineItems, BusinessUnits, ChartOfAccounts, PreparerInfo, Source. "
                "PreparerID restarts in every business unit, so PreparerID + BusinessUnitID identifies a "
                "preparer. Two GL account numbers are text (70300-HP, 70300-FS).",
    },
    "pay15": {
        "name": "IntegrateCo payroll 2015", "subject": "Excel", "case": "Excel part 3 · IntegrateCo",
        "file": "Analytics_mindset_case_studies_IntegrateCo_2015payroll.csv",
        "note": "Pipe-delimited (|) text. Dates are month/day/year. Job = 2-digit project year, optional "
                "department H or S, 3-digit job code, optional location suffix (B, SG, R). Job codes "
                "outside 001–012 are errors. Gross wages = Reg_Pay + OT_Pay.",
    },
    "pay16": {
        "name": "IntegrateCo payroll 2016", "subject": "Excel", "case": "Excel part 3 · IntegrateCo",
        "file": "Analytics_mindset_case_studies_IntegrateCo_2016payroll.csv",
        "note": "Pipe-delimited (|) text from the new system; no dates. Project is coded like Job in "
                "2015. Hours = regular hours, Gross_Wages = regular + overtime pay.",
    },
    "songs": {
        "name": "Songs", "subject": "SQL", "case": "SQL part 1 · CS50 songs",
        "file": "songs.db",
        "note": "songs(id, name, artist_id, danceability, energy, key, loudness, speechiness, valence, "
                "tempo, duration_ms); artists(id, name).",
    },
    "movies": {
        "name": "Movies (practice copy)", "subject": "SQL", "case": "SQL part 1 · CS50 movies",
        "file": "movies.db",
        "note": "movies(id, title, year); ratings(movie_id, rating, votes); stars(movie_id, person_id); "
                "directors(movie_id, person_id); people(id, name, birth). Practice copy: only movies "
                "with at least 2,000 votes, so every movie here has a rating.",
    },
    "chinook": {
        "name": "Chinook music store", "subject": "SQL", "case": "SQL part 1 · PwC SQL assignment",
        "file": "Chinook_Sqlite.sqlite",
        "note": "Customer, Employee, Invoice, InvoiceLine, Track, Album, Artist, Genre, MediaType, "
                "Playlist, PlaylistTrack. A “download” is one InvoiceLine.",
    },
    "pcards": {
        "name": "OSU purchasing cards (practice copy)", "subject": "SQL", "case": "SQL part 2 · P-card audit",
        "file": "pcards.db",
        "note": "pcards(Year, Month, FullName, ID, AgencyNumber, AgencyName, CardholderLastName, "
                "CardholderFirstInitial, Description, Amount, Vendor, TransactionDate, PostedDate, MCC). "
                "Refunds have negative Amount. Practice copy: 2013–2014 for a fixed 25% of cardholders.",
    },
}

Q = []  # questions


def add(qid_prefix, file, prompt, topics, seconds, **kw):
    q = {"id": f"{qid_prefix}{sum(1 for x in Q if x['id'].startswith(qid_prefix)) + 1:03d}",
         "file": file, "subject": FILES[file]["subject"], "prompt": prompt,
         "topics": topics, "seconds": seconds}
    q.update(kw)
    Q.append(q)
    return q


def num(label, value, dec=0, unit=""):
    value = float(value)
    tol = 0.5 * 10 ** (-dec) + 1e-9 if dec > 0 else 0.5
    return {"label": label, "kind": "number", "value": round(value, dec), "dec": dec,
            "tol": tol, "unit": unit}


def text(label, value, accept=None):
    return {"label": label, "kind": "text", "value": str(value), "accept": accept or [str(value)]}


def miss(field, value, msg, dec=None):
    """A wrong value a student is likely to get, and why."""
    if isinstance(value, (int, float, np.integer, np.floating)):
        value = float(value)
        if dec is not None:
            value = round(value, dec)
    return {"field": field, "value": value, "msg": msg}


# ---------------------------------------------------------------------------- film permits
film = pd.read_csv(os.path.join(D, "NYC_Film_Permits.txt"), dtype=str)
FMT = "%m/%d/%Y %H:%M"
for c in ["StartDateTime", "EndDateTime", "EnteredOn"]:
    film[c + "_d"] = pd.to_datetime(film[c], format=FMT)


def swapped(col):
    """What a day-first Excel does to month-first text: day<=12 dates are converted with day and
    month swapped, the rest stay as text (and are skipped by COUNTIFS/AVERAGEIFS)."""
    d = film[col + "_d"]
    ok = d.dt.day <= 12
    out = pd.Series(pd.NaT, index=film.index, dtype="datetime64[ns]")
    out[ok] = pd.to_datetime(dict(year=d[ok].dt.year, month=d[ok].dt.day, day=d[ok].dt.month,
                                  hour=d[ok].dt.hour, minute=d[ok].dt.minute))
    return out


for c in ["StartDateTime", "EndDateTime", "EnteredOn"]:
    film[c + "_s"] = swapped(c)
film["dur_h"] = (film.EndDateTime_d - film.StartDateTime_d).dt.total_seconds() / 3600
film["dur_h_s"] = (film.EndDateTime_s - film.StartDateTime_s).dt.total_seconds() / 3600
film["lead_d"] = (film.StartDateTime_d - film.EnteredOn_d).dt.total_seconds() / 86400
film["lead_d_s"] = (film.StartDateTime_s - film.EnteredOn_s).dt.total_seconds() / 86400
SP = film.EventType == "Shooting Permit"
SWAP_MSG = ("This is the result you get when month/day/year text is imported with a day/month/year "
            "locale (for example Danish Excel): dates with a day of 12 or less are silently converted "
            "with day and month swapped, and the rest stay as text. Re-import the file with Data → From "
            "Text/CSV and set the locale to English (United States), or use Text to Columns with MDY.")
ALLTYPES = "You included every EventType. The question is about shooting permits only."

add("X", "film", "Import the permit file into Excel. Report the number of records and the number of "
    "columns, as a completeness check on the import.", ["import", "control_total"], 120,
    checks=[num("Records (excluding the header)", len(film)), num("Columns", 14)],
    mistakes=[miss(0, len(film) + 1, "You counted the header row as a record."),
              miss(1, 1, "Everything landed in one column: set the delimiter to comma."),
              miss(0, 33502 + 0, "")][:2],
    hint="Data → From Text/CSV, delimiter comma, text qualifier \". Check that ParkingHeld values "
         "containing commas stay in one column.")
add("X", "film", "How many records have a missing ZipCode, and how many have an invalid one "
    "(not a five-digit number)?", ["data_quality"], 120,
    checks=[num("Missing ZipCode", film.ZipCode.isna().sum()),
            num("Invalid ZipCode", (~film.ZipCode.dropna().str.fullmatch(r"\d{5}")).sum())])
add("X", "film", "Which column has the same value in every record? Give the exact column name.",
    ["data_quality"], 60, checks=[text("Column name", "EventAgency")])
add("X", "film", "Report the oldest and the newest EnteredOn value (as dates).", ["date_import", "aggregate"], 90,
    checks=[{"label": "Oldest EnteredOn", "kind": "date", "value": film.EnteredOn_d.min().strftime("%Y-%m-%d")},
            {"label": "Newest EnteredOn", "kind": "date", "value": film.EnteredOn_d.max().strftime("%Y-%m-%d")}],
    mistakes=[miss(0, film.EnteredOn_s.min().strftime("%Y-%m-%d"), SWAP_MSG),
              miss(1, film.EnteredOn_s.max().strftime("%Y-%m-%d"), SWAP_MSG)])
add("X", "film", "How many different EventTypes are there, and which is the most common?",
    ["summary"], 75, checks=[num("Number of EventTypes", film.EventType.nunique()),
                              text("Most common EventType", "Shooting Permit")])
cat_sp = film[SP].Category.value_counts()
add("X", "film", "What is the most common Category of shooting permit, and how many shooting permits "
    "does it have?", ["filter", "summary"], 90,
    checks=[text("Category", cat_sp.index[0]), num("Shooting permits", cat_sp.iloc[0])],
    mistakes=[miss(1, film.Category.value_counts().iloc[0], ALLTYPES)])
add("X", "film", "How many shooting permits were granted for student films (Category = Student)?",
    ["filter", "count"], 60, checks=[num("Shooting permits", (SP & (film.Category == "Student")).sum())],
    mistakes=[miss(0, (film.Category == "Student").sum(), ALLTYPES)])
multi = film[SP]["CommunityBoard(s)"].str.contains(",", na=False)
add("X", "film", "What percentage of shooting permits required approval by more than one Community "
    "Board? Give the percentage with two decimals.", ["text_filter", "ratio"], 120,
    checks=[num("Percentage", multi.mean() * 100, 2, "%")],
    mistakes=[miss(0, multi.mean(), "Your answer is a share, not a percentage: multiply by 100.", 2),
              miss(0, film["CommunityBoard(s)"].str.contains(",", na=False).mean() * 100, ALLTYPES, 2)])
dow = film[SP].StartDateTime_d.dt.day_name().value_counts()
add("X", "film", "On which day of the week do most shooting permits start, and how many start on that day?",
    ["date_functions", "summary"], 120,
    checks=[text("Day of week", dow.index[0]), num("Shooting permits", dow.iloc[0])],
    mistakes=[miss(1, film[SP].StartDateTime_s.dt.day_name().value_counts().iloc[0], SWAP_MSG)])
short = film[SP].dur_h.min() * 60
add("X", "film", "What was the duration of the shortest shooting permit, in minutes?",
    ["date_arithmetic"], 90, checks=[num("Minutes", short)],
    mistakes=[miss(0, short / 60, "That is hours or a day fraction: multiply the time difference by 1440 "
                   "(24 × 60) to get minutes.", 0)])
foreign = film[SP & (film.Country != "United States of America") & (film.EnteredOn_d.dt.year >= 2013)]
add("X", "film", "How many shooting-permit applications entered in 2013 or later came from a country other "
    "than the United States of America?", ["filter", "date_filter"], 90,
    checks=[num("Shooting permits", len(foreign))],
    mistakes=[miss(0, (SP & (film.Country != "United States of America")).sum(),
                   "You did not apply the EnteredOn ≥ 2013 condition.")])

for b in ["Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island"]:
    inb = SP & (film.Borough == b)
    add("X", "film", f"How many shooting permits are there in {b}, and how many permits of other event "
        f"types in {b}?", ["filter", "conditional_count"], 75,
        checks=[num("Shooting permits", inb.sum()),
                num("Other permits", ((film.Borough == b) & ~SP).sum())],
        mistakes=[miss(0, (film.Borough == b).sum(), ALLTYPES)])
    add("X", "film", f"What is the average duration in hours of shooting permits in {b}? Two decimals.",
        ["date_arithmetic", "filter"], 105,
        checks=[num("Average duration", film[inb].dur_h.mean(), 2, "hours")],
        mistakes=[miss(0, film[inb].dur_h.mean() / 24, "That is in days: Excel stores date-times as "
                       "days, so multiply the difference by 24.", 2),
                  miss(0, film[film.Borough == b].dur_h.mean(), ALLTYPES, 2),
                  miss(0, film[inb].dur_h_s.mean(), SWAP_MSG, 2)])
    long_ = film[inb & (film.dur_h > 24)].sort_values("dur_h", ascending=False)
    add("X", "film", f"List the shooting permits in {b} that lasted longer than 24 hours, longest first. "
        f"Tie out your list: how many rows, and what is the EventID and duration (hours) of the first row?",
        ["date_arithmetic", "filter", "sort"], 120,
        checks=[num("Rows in your list", len(long_)), text("EventID of first row", long_.EventID.iloc[0]),
                num("Duration of first row", long_.dur_h.iloc[0], 2, "hours")],
        mistakes=[miss(0, (inb & (film.dur_h >= 24)).sum(), "You used ≥ 24; the question says longer than 24 hours."),
                  miss(0, ((film.Borough == b) & (film.dur_h > 24)).sum(), ALLTYPES)])
    bw = film[inb].ParkingHeld.str.upper().str.contains("BROADWAY", na=False)
    add("X", "film", f"How many shooting permits in {b} have BROADWAY anywhere in ParkingHeld?",
        ["text_filter", "count"], 90, checks=[num("Shooting permits", bw.sum())],
        mistakes=[miss(0, film[inb].ParkingHeld.str.upper().str.startswith("BROADWAY", na=False).sum(),
                       "You only counted ParkingHeld values that start with BROADWAY. Use wildcards: "
                       "COUNTIFS(...,\"*BROADWAY*\") or SEARCH.")])
    cats = film[inb].Category.value_counts()
    add("X", "film", f"Build a summary of shooting-permit counts by Category for {b}, largest first. "
        f"How many categories appear, and what are the top category and its count?",
        ["pivot", "filter", "sort"], 105,
        checks=[num("Categories in the summary", len(cats)), text("Top category", cats.index[0]),
                num("Count for top category", cats.iloc[0])],
        mistakes=[miss(2, film[film.Borough == b].Category.value_counts().iloc[0], ALLTYPES)])

for y in range(2012, 2018):
    iny = SP & (film.StartDateTime_d.dt.year == y)
    add("X", "film", f"How many shooting permits started in {y}?", ["date_filter", "count"], 75,
        checks=[num("Shooting permits", iny.sum())],
        mistakes=[miss(0, (SP & (film.EnteredOn_d.dt.year == y)).sum(),
                       "You filtered on EnteredOn. Use the year of StartDateTime."),
                  miss(0, (film.StartDateTime_d.dt.year == y).sum(), ALLTYPES),
                  miss(0, (SP & (film.StartDateTime_s.dt.year == y)).sum(), SWAP_MSG)])
    add("X", "film", f"What is the average lead time in days between EnteredOn and StartDateTime for "
        f"shooting permits starting in {y}? Two decimals.", ["date_arithmetic", "aggregate"], 105,
        checks=[num("Average lead time", film[iny].lead_d.mean(), 2, "days")],
        mistakes=[miss(0, -film[iny].lead_d.mean(), "Your sign is reversed: StartDateTime − EnteredOn.", 2),
                  miss(0, film[SP & (film.StartDateTime_s.dt.year == y)].lead_d_s.mean(), SWAP_MSG, 2)])
    rank = film[iny].Borough.value_counts()
    add("X", "film", f"Rank the boroughs by the number of shooting permits starting in {y}. Which borough "
        f"ranks first and second, and how many permits does the first have?", ["pivot", "ranking"], 105,
        checks=[text("First", rank.index[0]), text("Second", rank.index[1]), num("Permits in first", rank.iloc[0])],
        mistakes=[miss(2, film[film.StartDateTime_d.dt.year == y].Borough.value_counts().iloc[0], ALLTYPES)])
yr = film[SP].assign(y=film.StartDateTime_d.dt.year).pivot_table(index="y", columns="Borough", values="EventID", aggfunc="count")
first_bk = int(yr.index[(yr.Brooklyn > yr.Manhattan)][0])
add("X", "film", "In which year did shooting permits in Brooklyn first outnumber those in Manhattan "
    "(by year of StartDateTime)?", ["pivot", "two_dimensions"], 120, checks=[num("Year", first_bk)])

# ---------------------------------------------------------------------------- employee codes
codes = pd.read_excel(os.path.join(D, FILES["codes"]["file"]), sheet_name="Case 3 data")
m = codes.EmployeeCode.str.extract(r"^([A-Za-z]+)(\d+)-(\d+)([A-Za-z]+)$")
codes["Location"], codes["EmpID"], codes["PlantID"], codes["Pay"] = m[0], m[1].astype(int), m[2].astype(int), m[3]
codes["Freq"] = codes.Pay.str[0].map({"M": "Monthly", "W": "Weekly"})
codes["LP"] = codes.Location + "-" + codes.PlantID.astype(str)
TEXTNUM = ("Your extracted values are text, so SUM returns 0. Wrap the formula in VALUE() "
           "(or multiply by 1) before totalling.")

add("X", "codes", "Create a PlantID column from EmployeeCode (the digits after the dash, without the "
    "pay-period letters), as a number. Tie out the column: what are its total and its maximum?",
    ["text_extraction", "numeric_conversion", "control_total"], 180,
    checks=[num("Sum of PlantID", codes.PlantID.sum()), num("Largest PlantID", codes.PlantID.max())],
    mistakes=[miss(0, 0, TEXTNUM)],
    hint="MID with FIND(\"-\") gives the start; the pay letters are 1 or 2 characters, so test whether "
         "the second-to-last character is a digit.")
add("X", "codes", "Create an EmpID column (the digits between the location letters and the dash), as a "
    "number. Tie out the column: what is its total?", ["text_extraction", "numeric_conversion", "control_total"], 180,
    checks=[num("Sum of EmpID", codes.EmpID.sum())], mistakes=[miss(0, 0, TEXTNUM)])
add("X", "codes", "Create a Location column (the letters before the EmpID). How many different location "
    "codes are there, and how many employees have the code US?", ["text_extraction", "count"], 150,
    checks=[num("Distinct location codes", codes.Location.nunique()), num("Employees with US", (codes.Location == "US").sum())],
    mistakes=[miss(1, codes.EmployeeCode.str.startswith("US").sum() + 0, "")][:0])
add("X", "codes", "Create a pay-frequency column showing Monthly or Weekly. How many employees are "
    "paid monthly and how many weekly?", ["text_extraction", "if_logic", "count"], 150,
    checks=[num("Monthly", (codes.Freq == "Monthly").sum()), num("Weekly", (codes.Freq == "Weekly").sum())],
    mistakes=[miss(0, (codes.Pay == "M").sum(), "You only counted the code M. Mo also means monthly."),
              miss(1, (codes.Pay == "W").sum(), "You only counted the code W. We also means weekly.")])
add("X", "codes", "Using the raw pay-period suffix, how many employees have each code M, Mo and W?",
    ["text_extraction", "pivot"], 150,
    checks=[num(c, (codes.Pay == c).sum()) for c in ["M", "Mo", "W"]])
add("X", "codes", "Create the LocationPlantID identifier (for example US-12). How many distinct plants "
    "does the company have?", ["text_extraction", "unique_identifier"], 180,
    checks=[num("Distinct LocationPlantID values", codes.LP.nunique())],
    mistakes=[miss(0, codes.PlantID.nunique(), "You counted distinct PlantIDs. PlantIDs restart at 1 in "
                   "every country, so a plant is only identified by Location + PlantID.")])
for lo, lo_name in [("ARG", "Argentina"), ("AUS", "Australia"), ("Canada", "Canada"), ("ENG", "England"),
                    ("GER", "Germany"), ("Japan", "Japan"), ("MEX", "Mexico"), ("US", "the United States")]:
    sub = codes[codes.Location == lo]
    add("X", "codes", f"How many employees work in {lo_name}, at how many distinct plants, and how many "
        f"of them are paid weekly?", ["text_extraction", "filter", "unique_identifier"], 150,
        checks=[num("Employees", len(sub)), num("Distinct plants", sub.PlantID.nunique()),
                num("Paid weekly", (sub.Freq == "Weekly").sum())],
        mistakes=[miss(2, (sub.Pay == "W").sum(), "You only counted W. We also means weekly.")])
for lo_, hi_ in [(5, 12), (1, 4), (10, 16)]:
    add("X", "codes", f"How many employees have a PlantID from {lo_} to {hi_} inclusive?",
        ["numeric_condition", "count"], 90, checks=[num("Employees", codes.PlantID.between(lo_, hi_).sum())],
        mistakes=[miss(0, ((codes.PlantID > lo_) & (codes.PlantID < hi_)).sum(),
                       "You excluded the end points; “inclusive” means ≥ and ≤."),
                  miss(0, 0, TEXTNUM)])

# ---------------------------------------------------------------------------- journal entries
X4 = os.path.join(D, FILES["journal"]["file"])
je = pd.read_excel(X4, "JELineItems")
coa = pd.read_excel(X4, "ChartOfAccounts")
bu = pd.read_excel(X4, "BusinessUnits")
prep = pd.read_excel(X4, "PreparerInfo")
src = pd.read_excel(X4, "Source")
je["GL"] = je.GLAccountNumber.astype(str)
coa["GL"] = coa.GLAccountNumber.astype(str)
prep["Name"] = prep.PreparerName.str.split("|").str[0].str.replace("\xa0", " ").str.strip()
je = je.merge(coa[["GL", "GLAccountName", "AccountType"]], on="GL", how="left")
je = je.merge(bu[["BusinessUnitID", "BusinessUnit"]], on="BusinessUnitID", how="left")
je = je.merge(src, on="SourceID", how="left")
je = je.merge(prep[["PreparerID", "BusinessUnitID", "Name"]], on=["PreparerID", "BusinessUnitID"], how="left")
first_by_id = prep.drop_duplicates("PreparerID").set_index("PreparerID").Name
je["NameWrong"] = je.PreparerID.map(first_by_id)
je["Debit"] = je.Debit.fillna(0)
je["Credit"] = je.Credit.fillna(0)
num_only = je.GLAccountNumber.apply(lambda v: not isinstance(v, str))
PREP_MSG = ("You looked up PreparerID alone. PreparerIDs restart in every business unit, so a lookup on "
            "PreparerID returns the first person with that number. Build a key of PreparerID & "
            "BusinessUnitID on both sheets (or use XLOOKUP/INDEX-MATCH with two criteria).")
TEXTGL = ("Your total leaves out the lines with the text account numbers 70300-HP and 70300-FS. "
          "Make both lookup columns the same type before matching.")

add("X", "journal", "Check that the journal balances: what are total debits and total credits, and how "
    "many journal entries (JENumber) do not net to zero?", ["control_total", "pivot"], 120,
    checks=[num("Total debits", je.Debit.sum(), 2), num("Total credits", je.Credit.sum(), 2),
            num("Unbalanced entries", (je.groupby("JENumber").Amount.sum().round(2) != 0).sum())],
    mistakes=[miss(1, -je.Credit.sum(), "Credits are stored as negative numbers; keep the sign or say "
                   "which convention you used.", 2)])
for t in ["Assets", "Expenses", "Liabilities", "Revenue"]:
    sub = je[je.AccountType == t]
    add("X", "journal", f"Add AccountType to the journal lines from ChartOfAccounts. For {t} accounts, "
        f"how many lines are there and what is the total Amount?", ["lookup", "join", "summary"], 150,
        checks=[num("Lines", len(sub)), num("Total Amount", sub.Amount.sum(), 2)],
        mistakes=[miss(0, (sub.GLAccountNumber.apply(lambda v: not isinstance(v, str))).sum(), TEXTGL)]
        if sub.GLAccountNumber.apply(lambda v: isinstance(v, str)).any() else [])
top_acc = je[je.Debit > 0].groupby("GLAccountName").Debit.sum().sort_values(ascending=False)
add("X", "journal", "Add GLAccountName to the journal lines. Which account has the largest total Debit, "
    "and what is that total?", ["lookup", "pivot", "ranking"], 150,
    checks=[text("Account", top_acc.index[0].strip(), [top_acc.index[0].strip()]), num("Total Debit", top_acc.iloc[0], 2)])
add("X", "journal", "Add GLAccountName to the journal lines. How many distinct GL accounts are used in "
    "the journal, and how many lines fail to find an account name?", ["lookup", "data_quality"], 150,
    checks=[num("Distinct accounts used", je.GL.nunique()), num("Lines without a match", je.GLAccountName.isna().sum())],
    mistakes=[miss(1, (~num_only).sum(), TEXTGL)])
for bid, row in bu.set_index("BusinessUnitID").iterrows():
    sub = je[je.BusinessUnitID == bid]
    if len(sub) < 20:
        continue
    add("X", "journal", f"Add the business-unit name to the journal lines. For {row.BusinessUnit}, how "
        f"many lines are there and what is the total Debit?", ["lookup", "join", "summary"], 120,
        checks=[num("Lines", len(sub)), num("Total Debit", sub.Debit.sum(), 2)])
for sname in ["CHECK", "CREDIT CARD RECEIPT", "PAYROLL JV", "PURCHASE CARD"]:
    sub = je[je.Source == sname]
    add("X", "journal", f"Add the Source description to the journal lines. How many lines come from "
        f"{sname}, and what is their total Debit?", ["lookup", "join", "summary"], 120,
        checks=[num("Lines", len(sub)), num("Total Debit", sub.Debit.sum(), 2)])
for pname in ["Brian Gibson", "Alexander Knox", "Elizabeth Rees", "Victoria Simpson", "Carolyn Slater"]:
    sub = je[je.Name == pname]
    wrong = je[je.NameWrong == pname]
    ms = [miss(0, len(wrong), PREP_MSG)] if len(wrong) != len(sub) else []
    add("X", "journal", f"Add the preparer’s name to the journal lines (the name only, without the job "
        f"title after the |). How many lines did {pname} prepare, and what is their total Debit?",
        ["lookup", "composite_key", "text_extraction"], 180,
        checks=[num("Lines", len(sub)), num("Total Debit", sub.Debit.sum(), 2)], mistakes=ms)
day_tot = je.groupby(je.EffectiveDate.dt.strftime("%Y-%m-%d")).Debit.sum().sort_values(ascending=False)
add("X", "journal", "Which EffectiveDate has the largest total Debit, and what is that total?",
    ["pivot", "dates"], 90, checks=[{"label": "Date", "kind": "date", "value": day_tot.index[0]},
                                    num("Total Debit", day_tot.iloc[0], 2)])

# ---------------------------------------------------------------------------- payroll
p15 = pd.read_csv(os.path.join(D, FILES["pay15"]["file"]), sep="|", dtype={"Job": str})
p16 = pd.read_csv(os.path.join(D, FILES["pay16"]["file"]), sep="|", dtype={"Project": str})
RX = r"^\d{2}[HS]?(\d{3})(?:B|SG|R|SH)?$"


def jobcode(s):
    m = s.str.extract(RX)[0]
    return m.where(m.astype(float).between(1, 12) if m.notna().any() else m)


p15["code"] = p15.Job.str.extract(RX)[0]
p16["code"] = p16.Project.str.extract(RX)[0]
for p in (p15, p16):
    p.loc[~p.code.fillna("0").astype(int).between(1, 12), "code"] = np.nan
p15["code_right"] = p15.Job.str[-3:]
p16["code_right"] = p16.Project.str[-3:]
p15["code_mid"] = p15.Job.str[2:5]
p16["code_mid"] = p16.Project.str[2:5]
p15["gross"] = p15.Reg_Pay + p15.OT_Pay
p15["hours"] = p15.Reg_Hrs + p15.OT_Hrs
p16["hours"] = p16.Hours + p16.OT_Hours
p15["d"] = pd.to_datetime(p15.Pay_Date, format="%m/%d/%Y")
dd = p15.d
p15["d_swap"] = pd.to_datetime(dict(year=dd.dt.year, month=dd.dt.day, day=dd.dt.month), errors="coerce").where(dd.dt.day <= 12)
jobs = pd.read_csv(os.path.join(D, "Analytics_mindset_case_studies_IntegrateCo_jobcodes.csv"), sep="|", dtype=str)
JOBNAME = dict(zip(jobs.Job_Code, jobs.Job_Description))
RIGHT_MSG = ("You took the last three characters. Jobs with a location suffix (B, SG, R) end in letters, "
             "so RIGHT(…,3) misses them; find the three digits after the year and optional H/S.")
MID_MSG = ("You took MID(…,3,3). That only works without a department letter: 14H002 gives “H00”. "
           "Skip the H or S when it is there.")
OT_MSG = "Gross wages include overtime: add OT_Pay to Reg_Pay."

for key, p, col, label in [("pay15", p15, "Job", "Job"), ("pay16", p16, "Project", "Project")]:
    gross = "gross" if key == "pay15" else "Gross_Wages"
    yr = "2015" if key == "pay15" else "2016"
    add("X", key, f"Import the {yr} payroll file (pipe-delimited) into Excel. Tie out the import: number of "
        f"records and total gross wages.", ["import", "control_total"], 120,
        checks=[num("Records", len(p)), num("Total gross wages", p[gross].sum(), 2)],
        mistakes=([miss(1, p.Reg_Pay.sum(), OT_MSG, 2)] if key == "pay15" else []))
    add("X", key, f"Create a three-digit job-code column from {col} (blank when the code is not 001–012). "
        f"How many records have no valid job code, and how many distinct valid codes appear?",
        ["text_extraction", "data_quality"], 180,
        checks=[num("Records without a valid code", p.code.isna().sum()), num("Distinct valid codes", p.code.nunique())])
    for c in ["001", "002", "004", "005", "006", "009", "010", "012"]:
        sub = p[p.code == c]
        if len(sub) == 0:
            continue
        ms = []
        for alt, msg in [("code_right", RIGHT_MSG), ("code_mid", MID_MSG)]:
            v = p.loc[p[alt] == c, gross].sum()
            if abs(v - sub[gross].sum()) > 0.01:
                ms.append(miss(1, v, msg, 2))
        if key == "pay15":
            ms.append(miss(1, sub.Reg_Pay.sum(), OT_MSG, 2))
        add("X", key, f"Using the extracted job code, how many {yr} records belong to job code {c} "
            f"({JOBNAME[c]}) and what are their total gross wages?", ["text_extraction", "summary"], 150,
            checks=[num("Records", len(sub)), num("Gross wages", sub[gross].sum(), 2)], mistakes=ms,
            prereq_note=f"Needs the job-code column from {col}.")
    over = p[p.hours > 40]
    hrs = ("Reg_Hrs", "OT_Hrs") if key == "pay15" else ("Hours", "OT_Hours")
    add("X", key, f"Calculate total hours ({hrs[0]} + {hrs[1]}). How many records have more than 40 total "
        f"hours, and what is the largest total?", ["calculated_column", "filter"], 90,
        checks=[num("Records above 40 hours", len(over)), num("Largest total hours", p.hours.max(), 2)],
        mistakes=[miss(0, (p[hrs[0]] > 40).sum(), f"You used {hrs[0]} only; total hours include overtime.")])
    emp = "Emp_No" if key == "pay15" else "Employee_Number"
    top = p.groupby(emp)[gross].sum().sort_values(ascending=False)
    add("X", key, f"Which employee number has the largest total gross wages in {yr}, and how much?",
        ["pivot", "ranking"], 105, checks=[num("Employee number", top.index[0]), num("Gross wages", top.iloc[0], 2)])
    add("X", key, f"How many different employees were paid in {yr}?", ["unique_identifier", "count"], 75,
        checks=[num("Employees", p[emp].nunique())])
    tax = ("Futa", "Suta", "Work_Comp") if key == "pay15" else ("FUTA", "SUTA", "Work_Comp")
    add("X", key, f"What is the total of {tax[0]}, {tax[1]} and {tax[2]} in {yr}?", ["aggregate"], 75,
        checks=[num("Total", p[list(tax)].sum().sum(), 2)])

for mth in range(1, 7):
    sub = p15[p15.d.dt.month == mth]
    add("X", "pay15", f"Using Pay_Date, what are the total gross wages paid in "
        f"{pd.Timestamp(2015, mth, 1).strftime('%B')} 2015, and on how many pay dates?",
        ["date_import", "date_filter", "summary"], 120,
        checks=[num("Gross wages", sub.gross.sum(), 2), num("Pay dates", sub.d.nunique())],
        mistakes=[miss(0, p15[p15.d_swap.dt.month == mth].gross.sum(), SWAP_MSG, 2), miss(0, sub.Reg_Pay.sum(), OT_MSG, 2)])

g15 = p15.groupby("code").gross.sum()
g16 = p16.groupby("code").Gross_Wages.sum()
add("X", "pay16", "Combine both years: by how much did total gross wages change from the first half of "
    "2015 to the first half of 2016?", ["combine_files", "control_total"], 150,
    checks=[num("2016 minus 2015", p16.Gross_Wages.sum() - p15.gross.sum(), 2)],
    mistakes=[miss(0, p16.Gross_Wages.sum() - p15.Reg_Pay.sum(), "For 2015, gross wages = Reg_Pay + OT_Pay.", 2)],
    files=["pay15", "pay16"])
diff = (g16 - g15).dropna().sort_values(ascending=False)
add("X", "pay16", "Combine both years by job code. Which job code had the largest increase in gross "
    "wages from 2015 to 2016, and how large was it?", ["combine_files", "text_extraction", "pivot"], 240,
    checks=[text("Job code", diff.index[0], [diff.index[0], str(int(diff.index[0]))]), num("Increase", diff.iloc[0], 2)],
    files=["pay15", "pay16"])
for c in ["002", "005", "006"]:
    add("X", "pay16", f"Combine both years by job code. By how much did gross wages for job code {c} "
        f"({JOBNAME[c]}) change from 2015 to 2016?", ["combine_files", "text_extraction"], 210,
        checks=[num("2016 minus 2015", g16.get(c, 0) - g15.get(c, 0), 2)], files=["pay15", "pay16"])

# ---------------------------------------------------------------------------- SQL
DB = {k: sqlite3.connect(os.path.join(D, FILES[k]["file"])) for k in ["songs", "movies", "chinook", "pcards"]}


def sql(file, prompt, ref, topics, seconds, ordered=None, mistakes=(), note=None):
    rows = DB[file].execute(ref).fetchall()
    assert rows is not None
    ms = []
    for msql, msg in mistakes:
        r2 = DB[file].execute(msql).fetchall()
        if sorted(map(repr, r2)) != sorted(map(repr, rows)):
            ms.append({"sql": msql, "msg": msg})
    q = add("S", file, prompt, topics, seconds, ref=ref, ordered=ordered, sqlMistakes=ms,
            expectRows=len(rows), expectCols=len(DB[file].execute(ref).description))
    if note:
        q["note"] = note
    return q


# songs
sql("songs", "List the names and energy of all songs.", "SELECT name, energy FROM songs", ["select"], 45)
sql("songs", "List the names of all songs in decreasing order of tempo.",
    "SELECT name FROM songs ORDER BY tempo DESC", ["sort"], 45, ordered=0,
    mistakes=[("SELECT name FROM songs ORDER BY tempo", "Your order is ascending; add DESC.")])
for n in [3, 5, 10]:
    sql("songs", f"List the names of the {n} longest songs, longest first.",
        f"SELECT name FROM songs ORDER BY duration_ms DESC LIMIT {n}", ["sort", "limit"], 60, ordered=0,
        mistakes=[(f"SELECT name FROM songs ORDER BY duration_ms LIMIT {n}", "These are the shortest songs; sort DESC.")])
for t in [0.6, 0.7, 0.75]:
    sql("songs", f"List the names of songs with danceability, energy and valence all greater than {t}.",
        f"SELECT name FROM songs WHERE danceability > {t} AND energy > {t} AND valence > {t}", ["where"], 75,
        mistakes=[(f"SELECT name FROM songs WHERE danceability >= {t} AND energy >= {t} AND valence >= {t}",
                   "You used ≥; the question says greater than."),
                  (f"SELECT name FROM songs WHERE danceability > {t} OR energy > {t} OR valence > {t}",
                   "You combined the conditions with OR; all three must hold (AND).")])
for col in ["tempo", "energy", "danceability", "loudness", "duration_ms"]:
    sql("songs", f"Return the average {col} of all songs.", f"SELECT AVG({col}) FROM songs", ["aggregate"], 45)
for art in ["Drake", "Post Malone", "Ed Sheeran", "Ariana Grande", "Marshmello"]:
    if DB["songs"].execute("SELECT COUNT(*) FROM artists WHERE name = ?", (art,)).fetchone()[0] == 0:
        continue
    sql("songs", f"List the names of songs by {art}, without assuming {art}’s artist_id.",
        f"SELECT name FROM songs WHERE artist_id = (SELECT id FROM artists WHERE name = '{art}')",
        ["subquery", "join"], 75)
    sql("songs", f"Return the average energy of songs by {art}.",
        f"SELECT AVG(energy) FROM songs JOIN artists ON songs.artist_id = artists.id WHERE artists.name = '{art}'",
        ["join", "aggregate"], 75)
sql("songs", "List the names of songs that feature other artists (they contain “feat.” in the name).",
    "SELECT name FROM songs WHERE name LIKE '%feat.%'", ["like"], 60,
    mistakes=[("SELECT name FROM songs WHERE name LIKE 'feat.%'", "Use % on both sides: feat. appears inside the name.")])
sql("songs", "List each artist with the number of songs they have, most songs first, and only artists with "
    "more than one song.", "SELECT artists.name, COUNT(*) AS n FROM songs JOIN artists ON songs.artist_id = artists.id "
    "GROUP BY artists.id HAVING COUNT(*) > 1 ORDER BY n DESC", ["join", "group_by", "having"], 105, ordered=1,
    mistakes=[("SELECT artists.name, COUNT(*) AS n FROM songs JOIN artists ON songs.artist_id = artists.id "
               "GROUP BY artists.id ORDER BY n DESC", "You did not filter the groups: add HAVING COUNT(*) > 1.")])
sql("songs", "List artist names and their average energy, highest first.",
    "SELECT artists.name, AVG(energy) AS e FROM songs JOIN artists ON songs.artist_id = artists.id GROUP BY artists.id ORDER BY e DESC",
    ["join", "group_by"], 90, ordered=1)

# movies
for y in [2007, 2003, 2012]:
    sql("movies", f"List the titles of all movies released in {y}.", f"SELECT title FROM movies WHERE year = {y}", ["where"], 45)
for p, b in [("Johnny Depp", None), ("Emma Stone", None), ("Tom Hanks", 1956)]:
    cond = f"name = '{p}'" + (f" AND birth = {b}" if b else "")
    sql("movies", f"Determine the birth year of {p}.", f"SELECT birth FROM people WHERE {cond}", ["where"], 45)
sql("movies", "List the titles of all movies released in 2017 or later, in alphabetical order.",
    "SELECT title FROM movies WHERE year >= 2017 ORDER BY title", ["where", "sort"], 60, ordered=0,
    mistakes=[("SELECT title FROM movies WHERE year > 2017 ORDER BY title", "Movies from 2017 itself must be included (≥).")])
for r in [9.0, 8.5]:
    sql("movies", f"How many movies have a rating greater than {r}?", f"SELECT COUNT(*) FROM ratings WHERE rating > {r}",
        ["aggregate", "where"], 45, mistakes=[(f"SELECT COUNT(*) FROM ratings WHERE rating >= {r}", "Greater than means >, not ≥.")])
for s in ["Toy Story", "Harry Potter", "Star Wars"]:
    sql("movies", f"List the titles and release years of all {s} movies (titles beginning with “{s}”), in "
        f"chronological order.", f"SELECT title, year FROM movies WHERE title LIKE '{s}%' ORDER BY year", ["like", "sort"], 60,
        ordered=1, mistakes=[(f"SELECT title, year FROM movies WHERE title LIKE '%{s}%' ORDER BY year",
                              "You matched the phrase anywhere in the title; the question says titles beginning with it.")])
for y in [2013, 2010, 2016]:
    sql("movies", f"What is the average rating of movies released in {y}?",
        f"SELECT AVG(rating) FROM ratings JOIN movies ON ratings.movie_id = movies.id WHERE year = {y}", ["join", "aggregate"], 75)
for y in [2011, 2014]:
    sql("movies", f"List movies released in {y} with their ratings, highest rated first; ties in alphabetical order.",
        f"SELECT title, rating FROM movies JOIN ratings ON movies.id = ratings.movie_id WHERE year = {y} ORDER BY rating DESC, title",
        ["join", "sort"], 90, ordered=1)
for t in ["Harry Potter and the Sorcerer's Stone", "Toy Story", "The Dark Knight"]:
    tt = t.replace("'", "''")
    sql("movies", f"List the names of all people who starred in {t}.",
        f"SELECT name FROM people JOIN stars ON people.id = stars.person_id JOIN movies ON stars.movie_id = movies.id WHERE title = '{tt}'",
        ["join"], 90)
for y in [2003, 2008]:
    ref = (f"SELECT DISTINCT name FROM people JOIN stars ON people.id = stars.person_id JOIN movies ON stars.movie_id = movies.id "
           f"WHERE year = {y}")
    sql("movies", f"List the names of all people who starred in a movie released in {y}, each person once.", ref,
        ["join", "distinct"], 105, mistakes=[(ref.replace("DISTINCT ", ""), "Some people appear more than once: use DISTINCT.")])
for r in [8.0, 8.5]:
    ref = (f"SELECT DISTINCT name FROM people JOIN directors ON people.id = directors.person_id JOIN ratings ON "
           f"directors.movie_id = ratings.movie_id WHERE rating >= {r}")
    sql("movies", f"List the names of all people who directed a movie with a rating of at least {r}, each person once.",
        ref, ["join", "distinct"], 105, mistakes=[(ref.replace("DISTINCT ", ""), "Directors with several such movies are repeated: use DISTINCT."),
                                                  (ref.replace(">=", ">"), "“At least” includes the value itself (≥).")])
for p in ["Helena Bonham Carter", "Leonardo DiCaprio"]:
    sql("movies", f"List the titles of the five highest-rated movies {p} starred in, highest first.",
        f"SELECT title FROM movies JOIN stars ON movies.id = stars.movie_id JOIN people ON stars.person_id = people.id "
        f"JOIN ratings ON movies.id = ratings.movie_id WHERE name = '{p}' ORDER BY rating DESC LIMIT 5", ["join", "sort", "limit"], 120, ordered=0)
sql("movies", "List the titles of all movies in which both Johnny Depp and Helena Bonham Carter starred.",
    "SELECT title FROM movies WHERE id IN (SELECT movie_id FROM stars JOIN people ON stars.person_id = people.id WHERE name = 'Johnny Depp') "
    "AND id IN (SELECT movie_id FROM stars JOIN people ON stars.person_id = people.id WHERE name = 'Helena Bonham Carter')",
    ["subquery", "join"], 150)
ref = ("SELECT DISTINCT name FROM people JOIN stars ON people.id = stars.person_id WHERE movie_id IN "
       "(SELECT movie_id FROM stars JOIN people ON stars.person_id = people.id WHERE name = 'Kevin Bacon' AND birth = 1958) "
       "AND NOT (name = 'Kevin Bacon' AND birth = 1958)")
sql("movies", "List everyone who starred in a movie in which Kevin Bacon (born 1958) also starred, excluding Kevin Bacon himself.",
    ref, ["subquery", "distinct"], 180,
    mistakes=[(ref.replace(" AND NOT (name = 'Kevin Bacon' AND birth = 1958)", ""), "Kevin Bacon himself must be excluded."),
              (ref.replace("DISTINCT ", ""), "People who acted with him more than once are repeated: use DISTINCT.")])
sql("movies", "Show release years with more than 800 movies, largest counts first.",
    "SELECT year, COUNT(*) AS n FROM movies GROUP BY year HAVING COUNT(*) > 800 ORDER BY n DESC", ["group_by", "having"], 90, ordered=1)
ref = ("SELECT name, COUNT(*) AS n FROM people JOIN directors ON people.id = directors.person_id JOIN movies ON "
       "directors.movie_id = movies.id WHERE year = 2015 GROUP BY people.id HAVING COUNT(*) >= 2 ORDER BY n DESC")
sql("movies", "Show directors with at least two movies released in 2015 and how many each had, most first.",
    ref, ["join", "group_by", "having"], 120, ordered=1,
    mistakes=[(ref.replace("GROUP BY people.id", "GROUP BY name"), "Group by the person id, not the name: different people can share a name.")])

# chinook
C = "chinook"
for qq, ref, tp, sec, ms in [
    ("How many columns does the Customer table have? Return the column count.", "SELECT COUNT(*) FROM pragma_table_info('Customer')", ["schema"], 45, []),
    ("If you select only the first 5 rows of Customer, what is the Country in the last of them?",
     "SELECT Country FROM (SELECT * FROM Customer LIMIT 5) LIMIT 1 OFFSET 4", ["limit"], 45, []),
    ("Sort Customer by LastName. What is the LastName in the third row?",
     "SELECT LastName FROM Customer ORDER BY LastName LIMIT 1 OFFSET 2", ["sort", "limit"], 45, []),
    ("How many rows are in the Invoice table?", "SELECT COUNT(*) FROM Invoice", ["aggregate"], 30, []),
    ("How many invoices have totals greater than 20?", "SELECT COUNT(*) FROM Invoice WHERE Total > 20", ["where"], 45,
     [("SELECT COUNT(*) FROM Invoice WHERE Total >= 20", "Greater than means >.")]),
    ("How many invoices have totals greater than 10 and less than 20?", "SELECT COUNT(*) FROM Invoice WHERE Total > 10 AND Total < 20", ["where"], 45,
     [("SELECT COUNT(*) FROM Invoice WHERE Total BETWEEN 10 AND 20", "BETWEEN includes 10 and 20; the question excludes them.")]),
    ("How many invoices are billed to Brazil, Argentina or Chile?",
     "SELECT COUNT(*) FROM Invoice WHERE BillingCountry IN ('Brazil', 'Argentina', 'Chile')", ["where", "in"], 45, []),
    ("How many invoices have a billing country that starts with C?", "SELECT COUNT(*) FROM Invoice WHERE BillingCountry LIKE 'C%'", ["like"], 45,
     [("SELECT COUNT(*) FROM Invoice WHERE BillingCountry LIKE '%C%'", "That matches C anywhere in the name; use 'C%'.")]),
    ("How many customers list their company?", "SELECT COUNT(Company) FROM Customer", ["null"], 45,
     [("SELECT COUNT(*) FROM Customer", "COUNT(*) counts every customer; count the non-null Company values.")]),
    ("How many employees does Chinook have?", "SELECT COUNT(*) FROM Employee", ["aggregate"], 30, []),
    ("How long is the longest customer last name (in characters)?", "SELECT MAX(LENGTH(LastName)) FROM Customer", ["text_functions"], 60, []),
    ("How many employees were born on a Sunday?", "SELECT COUNT(*) FROM Employee WHERE strftime('%w', BirthDate) = '0'", ["date_functions"], 90, []),
    ("List billing countries by the total value of their invoices, largest first.",
     "SELECT BillingCountry, SUM(Total) AS t FROM Invoice GROUP BY BillingCountry ORDER BY t DESC", ["group_by", "sort"], 75, None),
    ("How many invoice line items are there?", "SELECT COUNT(*) FROM InvoiceLine", ["aggregate"], 30, []),
    ("How many distinct unit prices appear on invoice lines?", "SELECT COUNT(DISTINCT UnitPrice) FROM InvoiceLine", ["distinct"], 45, []),
    ("How many downloads (invoice lines) happened at each unit price?", "SELECT UnitPrice, COUNT(*) FROM InvoiceLine GROUP BY UnitPrice", ["group_by"], 60, []),
    ("What are the first and last invoice dates in the database?", "SELECT MIN(InvoiceDate), MAX(InvoiceDate) FROM Invoice", ["aggregate", "dates"], 45, []),
    ("How many distinct albums have at least one track that was downloaded?",
     "SELECT COUNT(DISTINCT AlbumId) FROM InvoiceLine JOIN Track ON InvoiceLine.TrackId = Track.TrackId", ["join", "distinct"], 90, []),
    ("Which genre has the most downloads? Return the genre name and its download count.",
     "SELECT Genre.Name, COUNT(*) AS n FROM InvoiceLine JOIN Track ON InvoiceLine.TrackId = Track.TrackId JOIN Genre ON Track.GenreId = Genre.GenreId "
     "GROUP BY Genre.GenreId ORDER BY n DESC LIMIT 1", ["join", "group_by"], 105, []),
    ("How many tracks were downloaded exactly twice?",
     "SELECT COUNT(*) FROM (SELECT TrackId FROM InvoiceLine GROUP BY TrackId HAVING COUNT(*) = 2)", ["group_by", "having", "subquery"], 105, []),
]:
    sql(C, qq, ref, tp, sec, ordered=(1 if ms is None else None), mistakes=ms or [])
for ctry in ["Brazil", "Germany", "France", "USA", "Canada", "United Kingdom"]:
    sql(C, f"Show invoice IDs and totals billed to {ctry}, largest totals first.",
        f"SELECT InvoiceId, Total FROM Invoice WHERE BillingCountry = '{ctry}' ORDER BY Total DESC", ["where", "sort"], 60, ordered=1)
    sql(C, f"Find the number and total value of invoices billed to {ctry}.",
        f"SELECT COUNT(*), SUM(Total) FROM Invoice WHERE BillingCountry = '{ctry}'", ["aggregate"], 60,
        mistakes=[(f"SELECT COUNT(*), SUM(Total) FROM Invoice JOIN Customer ON Invoice.CustomerId = Customer.CustomerId WHERE Country = '{ctry}'",
                   "")][:0])
    ref = (f"SELECT FirstName, LastName, SUM(Total) AS t FROM Customer JOIN Invoice ON Customer.CustomerId = Invoice.CustomerId "
           f"WHERE BillingCountry = '{ctry}' GROUP BY Customer.CustomerId HAVING SUM(Total) > 38")
    if DB[C].execute(ref).fetchall():
      sql(C, f"Show customer names and their total invoice value for invoices billed to {ctry}, only customers with totals above 38.",
        ref, ["join", "group_by", "having"], 120,
        mistakes=[(ref.replace(" HAVING SUM(Total) > 38", ""), "Filter the customer totals with HAVING SUM(Total) > 38."),
                  (ref.replace("HAVING SUM(Total) > 38", "HAVING SUM(Total) >= 38"), "Above 38 means > 38.")])
    ref = (f"SELECT Genre.Name, SUM(Quantity) AS u FROM Invoice JOIN InvoiceLine ON Invoice.InvoiceId = InvoiceLine.InvoiceId "
           f"JOIN Track ON InvoiceLine.TrackId = Track.TrackId JOIN Genre ON Track.GenreId = Genre.GenreId "
           f"WHERE BillingCountry = '{ctry}' GROUP BY Genre.GenreId ORDER BY u DESC")
    sql(C, f"Show total units (Quantity) purchased by genre on invoices billed to {ctry}, largest first.", ref,
        ["join", "group_by", "sort"], 120, ordered=1)
for n in [10, 15, 20]:
    sql(C, f"Show billing countries with at least {n} invoices, with their invoice count and total value.",
        f"SELECT BillingCountry, COUNT(*), SUM(Total) FROM Invoice GROUP BY BillingCountry HAVING COUNT(*) >= {n}", ["group_by", "having"], 90,
        mistakes=[(f"SELECT BillingCountry, COUNT(*), SUM(Total) FROM Invoice GROUP BY BillingCountry HAVING COUNT(*) > {n}", "“At least” means ≥.")])
sql(C, "Return each customer’s phone number without the area code or country code: everything after the "
    "first space. Return CustomerId and the shortened number.", "SELECT CustomerId, SUBSTR(Phone, INSTR(Phone, ' ') + 1) FROM Customer",
    ["text_functions"], 120, note="Area-code formats vary by country; this exercise defines it as everything up to the first space.")
sql(C, "Return the five most downloaded tracks with the track name and number of downloads (ties broken by track name).",
    "SELECT Track.Name, COUNT(*) AS n FROM InvoiceLine JOIN Track ON InvoiceLine.TrackId = Track.TrackId GROUP BY Track.TrackId "
    "ORDER BY n DESC, Track.Name LIMIT 5", ["join", "group_by", "limit"], 120, ordered=0)
sql(C, "Show each sales support agent (employee) and the total value of invoices of the customers they support, largest first.",
    "SELECT Employee.FirstName, Employee.LastName, SUM(Total) AS t FROM Employee JOIN Customer ON Customer.SupportRepId = Employee.EmployeeId "
    "JOIN Invoice ON Invoice.CustomerId = Customer.CustomerId GROUP BY Employee.EmployeeId ORDER BY t DESC", ["join", "group_by"], 150, ordered=2)

# pcards
P = "pcards"
REFUND = "Refunds have a negative Amount and must be excluded (Amount > 0)."
for y in [2013, 2014]:
    ref = f"SELECT FullName, SUM(Amount) AS t FROM pcards WHERE Year = {y} GROUP BY FullName HAVING SUM(Amount) > 50000 ORDER BY t DESC"
    sql(P, f"Control: a cardholder may not spend more than $50,000 per year. Show each cardholder who spent more "
        f"than $50,000 in {y} and the total, largest first.", ref, ["group_by", "having", "audit_test"], 105, ordered=1,
        mistakes=[(ref.replace(f"WHERE Year = {y}", "WHERE 1"), f"You used every year; restrict to Year = {y}."),
                  (ref.replace("HAVING SUM(Amount) > 50000", "HAVING SUM(Amount) >= 50000"), "More than means >.")])
    ref = (f"SELECT FullName, Month, SUM(Amount) AS t FROM pcards WHERE Year = {y} GROUP BY FullName, Month "
           f"HAVING SUM(Amount) > 10000 ORDER BY Month, t DESC")
    sql(P, f"Control: no more than $10,000 per month without approval. Show cardholder, month and monthly total for "
        f"every case above $10,000 in {y}, by month then largest total.", ref, ["group_by", "having", "audit_test"], 120, ordered=2,
        mistakes=[(ref.replace("GROUP BY FullName, Month", "GROUP BY FullName"), "Group by cardholder and month.")])
    ref = f"SELECT FullName, Amount, Vendor FROM pcards WHERE Year = {y} AND Amount > 5000 ORDER BY Amount DESC"
    sql(P, f"Control: single transactions may not exceed $5,000. List cardholder, amount and vendor of every {y} "
        f"transaction above $5,000, largest first.", ref, ["where", "sort", "audit_test"], 75, ordered=1,
        mistakes=[(ref.replace("Amount > 5000", "ABS(Amount) > 5000"), "Large refunds are not purchases: keep Amount > 5000.")])
    ref = f"SELECT COUNT(*), SUM(Amount) FROM pcards WHERE Year = {y} AND Amount < 0"
    sql(P, f"How many refunds (negative amounts) were there in {y}, and what is their total value?", ref, ["where", "aggregate"], 60)
    ref = f"SELECT FullName, COUNT(*) AS n FROM pcards WHERE Year = {y} GROUP BY FullName HAVING COUNT(*) > 100 ORDER BY n DESC"
    sql(P, f"List cardholders with more than 100 transactions in {y}, with the count, most first.", ref, ["group_by", "having"], 90, ordered=1)
    ref = f"SELECT Vendor, SUM(Amount) AS t FROM pcards WHERE Year = {y} AND Amount > 0 GROUP BY Vendor ORDER BY t DESC LIMIT 10"
    sql(P, f"Show the ten vendors with the largest positive purchase totals in {y}, largest first.", ref,
        ["group_by", "sort", "limit"], 90, ordered=1,
        mistakes=[(ref.replace(" AND Amount > 0", ""), REFUND)])
for vend in ["AMAZON", "WAL-MART", "OFFICE DEPOT", "DELL"]:
    ref = f"SELECT COUNT(*), SUM(Amount) FROM pcards WHERE Year = 2014 AND Vendor LIKE '%{vend}%' AND Amount > 0"
    sql(P, f"How many 2014 purchases (positive amounts) were made at vendors containing {vend}, and what is their total?",
        ref, ["like", "aggregate"], 75, mistakes=[(ref.replace(" AND Amount > 0", ""), REFUND),
                                                   (ref.replace(f"LIKE '%{vend}%'", f"= '{vend}'"), "Vendor names vary: use LIKE with %.")])
ref = ("SELECT Month, Year, FullName, Description, Vendor, Amount, ROUND(Amount * 0.045, 2) AS SalesTax FROM pcards "
       "WHERE Year = 2014 AND Month = 12 AND Amount > 0 ORDER BY SalesTax DESC")
sql(P, "Compute the 4.5% sales tax OSU would have paid on each December 2014 purchase. Show month, year, cardholder, "
    "description, vendor, amount and SalesTax, largest tax first.", ref, ["calculated_field", "sort"], 120, ordered=6,
    mistakes=[(ref.replace(" AND Amount > 0", ""), REFUND)])
ref = "SELECT Year, SUM(Amount), ROUND(SUM(Amount) * 0.045, 2) AS SalesTaxSaved FROM pcards GROUP BY Year ORDER BY Year DESC"
sql(P, "By year, show the total spent and the sales tax saved at 4.5% (SalesTaxSaved), most recent year first.",
    ref, ["group_by", "calculated_field"], 90, ordered=0)
ref = ("SELECT FullName, Amount, CASE WHEN Amount <= -1000 THEN 'High' WHEN Amount <= -500 THEN 'Medium' ELSE 'Low' END AS RiskRanking "
       "FROM pcards WHERE Year = 2014 AND Amount < 0 ORDER BY Amount")
sql(P, "Risk-rank every 2014 return: High if $1,000 or more, Medium if $500 to under $1,000, Low otherwise. Show "
    "cardholder, amount and RiskRanking, largest returns first.", ref, ["case_when", "audit_test"], 150, ordered=1,
    mistakes=[(ref.replace("Amount <= -1000", "Amount >= 1000").replace("Amount <= -500", "Amount >= 500"),
               "Returns are negative: a $1,000 return has Amount ≤ −1000.")])
ref = ("SELECT ROUND(SUM(CASE WHEN Amount >= 500 THEN Amount * 0.0075 ELSE Amount * 0.005 END), 2) AS AmazonEarnings FROM pcards "
       "WHERE Year = 2014 AND Vendor LIKE '%AMAZON%' AND Amount > 0")
sql(P, "OSU would earn 0.75% on Amazon purchases of $500 or more and 0.50% on smaller ones. What would it have earned "
    "on 2014 purchases at vendors containing AMAZON?", ref, ["case_when", "aggregate"], 150,
    mistakes=[(ref.replace(" AND Amount > 0", ""), REFUND)])
ref = ("SELECT FullName, Amount, Vendor FROM pcards WHERE Year = 2014 AND Amount > (SELECT AVG(Amount) FROM pcards WHERE Year = 2014) "
       "AND Amount > 2500 ORDER BY Amount DESC")
sql(P, "Show 2014 transactions above the 2014 average transaction amount and above $2,500, with cardholder, amount "
    "and vendor, largest first.", ref, ["subquery", "sort"], 120, ordered=1)
ref = ("SELECT a.Vendor, a.t - b.t AS DiffSpending FROM (SELECT Vendor, SUM(Amount) t FROM pcards WHERE Year = 2014 GROUP BY Vendor) a "
       "JOIN (SELECT Vendor, SUM(Amount) t FROM pcards WHERE Year = 2013 GROUP BY Vendor) b ON a.Vendor = b.Vendor "
       "ORDER BY DiffSpending DESC LIMIT 10")
sql(P, "For vendors used in both 2013 and 2014, show the ten largest increases in spending (2014 minus 2013, labelled "
    "DiffSpending), largest first.", ref, ["subquery", "join"], 180, ordered=1)
ref = "SELECT MCC, COUNT(*) AS n FROM pcards WHERE Year = 2014 GROUP BY MCC ORDER BY n DESC LIMIT 5"
sql(P, "Which five merchant categories (MCC) had the most 2014 transactions? Show MCC and count, most first.", ref,
    ["group_by", "limit"], 75, ordered=1)
ref = ("SELECT FullName, Vendor, TransactionDate, COUNT(*) AS n, SUM(Amount) FROM pcards WHERE Year = 2014 AND Amount > 0 "
       "GROUP BY FullName, Vendor, TransactionDate HAVING COUNT(*) > 1 AND SUM(Amount) > 5000")
sql(P, "Split-purchase test: find cases in 2014 where one cardholder made several purchases at the same vendor on the "
    "same TransactionDate that together exceed $5,000. Show cardholder, vendor, date, number of purchases and total.",
    ref, ["group_by", "having", "audit_test"], 180)

# ---------------------------------------------------------------------------- exams
random.seed(7)
by_file = {}
for q in Q:
    if not q.get("files"):
        by_file.setdefault(q["file"], []).append(q["id"])
EXAMS = []
xf = ["film", "codes", "journal", "pay15", "pay16"]
sf = ["songs", "movies", "chinook", "pcards"]
i = 0
for rep in range(8):
    for x in xf:
        for s in sf:
            i += 1
            qs = random.sample(by_file[x], 2) + random.sample(by_file[s], 3)
            EXAMS.append({"id": f"E{i:03d}", "excel": x, "sql": s, "questions": qs, "seconds": 480})

for q in Q:
    q.setdefault("mistakes", [])
    keep = []
    for m in q["mistakes"]:
        if not m.get("msg"):
            continue
        c = q["checks"][m["field"]]
        if c["kind"] == "number" and abs(float(m["value"]) - c["value"]) <= c["tol"]:
            continue  # the mistake gives the same answer here, so it cannot be diagnosed
        if c["kind"] != "number" and str(m["value"]) == c["value"]:
            continue
        keep.append(m)
    q["mistakes"] = keep
    q["case"] = FILES[q["file"]]["case"]

out = {"files": FILES, "questions": Q, "exams": EXAMS}
with open(os.path.join(ROOT, "data", "bank.json"), "w", encoding="utf-8") as fh:
    json.dump(out, fh, ensure_ascii=False, default=lambda o: o.item() if hasattr(o, "item") else str(o))
from collections import Counter
print(len(Q), "questions", Counter(q["file"] for q in Q), len(EXAMS), "exams")
print("with mistake diagnostics:", sum(1 for q in Q if q.get("mistakes") or q.get("sqlMistakes")))
