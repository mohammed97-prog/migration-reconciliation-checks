"""Creates source.db and target.db with a few deliberate differences."""
import sqlite3

SCHEMA = "CREATE TABLE accounts (id INTEGER PRIMARY KEY, holder TEXT, balance REAL)"
ROWS = [(1, "Amal", 1500.0), (2, "Omar", 320.5), (3, "Huda", 9800.0), (4, "Sami", 45.0)]


def build(path, rows):
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE IF EXISTS accounts")
    conn.execute(SCHEMA)
    conn.executemany("INSERT INTO accounts VALUES (?, ?, ?)", rows)
    conn.commit()
    conn.close()


build("source.db", ROWS)
target = [r for r in ROWS if r[0] != 4]          # one row lost
target[1] = (2, "Omar", 330.5)                   # one balance changed
target.append((9, "Extra", 10.0))                # one unexpected row
build("target.db", target)
