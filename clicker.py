# this is irrelevant to civie, i just want a cookie clicker on my portfolio website, i want it persistant so im just throwing it onto civies api

import sqlite3
from contextlib import closing

# separate from civie.db, and outside your app folder
DB = "/var/lib/civie/clicks.db"

def connect():
    conn = sqlite3.connect(DB, timeout=10)
    conn.execute("CREATE TABLE IF NOT EXISTS clicks (id INTEGER PRIMARY KEY, count INTEGER NOT NULL)")
    conn.execute("INSERT OR IGNORE INTO clicks VALUES (1, 0)")  # only does anything the first time
    conn.commit()
    return conn

def read(conn):
    return conn.execute("SELECT count FROM clicks WHERE id = 1").fetchone()[0]

def getclicks():
    with closing(connect()) as conn:
        return {"count": read(conn)}

def addclick():
    with closing(connect()) as conn, conn:  # second "conn" commits for you
        conn.execute("UPDATE clicks SET count = count + 1 WHERE id = 1")
        return {"count": read(conn)}