"""
This scans the Oireachtas votes API. Votes not already in the SQLite database are
added to the votes table, and votes whose JSON has changed are updated. The SQLite
database has many fields for just general data on the record, like membercodes,
tallies, dates etc... just to query by, then the last section is JSON of the object
which will be returned to the end client via my super cool API
"""
import requests, json, sqlite3

#paths
dbpath = "/var/www/flask_app/Database/civie.db"

print(f"Opening database: {dbpath}")
conn = sqlite3.connect(dbpath, timeout=30)
cur = conn.cursor()

#changes membercodes to names
def codestonames(codes):
    names = []
    for code in codes.split("|"):
        name = code.split(".")[0]
        name = name.replace("-", " ")
        names.append(name)
    return " | ".join(names)

#gets the membercodes and tally for one side of a vote
def readside(division, key):
    side = (division.get("tallies") or {}).get(key)
    if not side:
        return "", 0, ""
    codes = []
    for m in side.get("members") or []:
        code = m.get("member", {}).get("memberCode")
        if code:
            codes.append(code)
    membercodes = "|".join(codes)
    names = codestonames(membercodes) if membercodes else ""
    return membercodes, side.get("tally"), names

#uri -> rowid of the votes already in the table
print("Loading existing votes...")
existing = {uri: rowid for uri, rowid in cur.execute("SELECT json_extract(JSON, '$.division.uri'), rowid FROM votes")}
print(f"Found {len(existing)} votes in the database")

skip = 0
recordno = 0
inserted = updated = skipped = 0

#looks for new or changed records
while True:
    url = "https://api.oireachtas.ie/v1/votes?skip=" + str(skip) + "&limit=1000&outcome="
    print(f"Fetching votes from skip={skip}...")
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    response = response.json().get("results")
    if not response:
        print("No more results")
        break
    print(f"Got {len(response)} votes")

    for b in response:
        division = b["division"]
        uri = division["uri"]
        number = recordno
        recordno += 1

        rowid = existing.get(uri)

        #skip if the stored copy matches the api
        if rowid is not None:
            stored = cur.execute("SELECT JSON FROM votes WHERE rowid = ?", (rowid,)).fetchone()[0]
            if json.loads(stored) == b:
                print(f"Skipped. VoteNo: {number}")
                skipped += 1
                continue

        values = (
            division["isBill"],
            division["chamber"]["showAs"],
            division["debate"]["showAs"],
            *readside(division, "taVotes"),
            *readside(division, "nilVotes"),
            *readside(division, "staonVotes"),
            division["outcome"],
            b["contextDate"],
            json.dumps(b)
        )

        if rowid is not None:
            cur.execute("""
                UPDATE votes SET
                isBill = ?, Chamber = ?, Vote = ?,
                ForVoters = ?, ForTally = ?, ForNamesOfMembers = ?,
                AgainstVoters = ?, AgainstTally = ?, AgainstNamesOfMembers = ?,
                AbstainVotes = ?, AbstainTally = ?, AbstainNamesOfMembers = ?,
                Outcome = ?, ContextDate = ?, JSON = ?
                WHERE rowid = ?
            """, values + (rowid,))
            updated += 1
            print(f"[UPDATED] VoteNo: {number}")
        else:
            cur.execute("""
                INSERT INTO votes (
                isBill, Chamber, Vote,
                ForVoters, ForTally, ForNamesOfMembers,
                AgainstVoters, AgainstTally, AgainstNamesOfMembers,
                AbstainVotes, AbstainTally, AbstainNamesOfMembers,
                Outcome, ContextDate, JSON
                )
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, values)
            existing[uri] = cur.lastrowid
            inserted += 1
            print(f"[INSERTED] VoteNo: {number}")

    conn.commit()
    print(f"Committed batch. So far: {inserted} inserted, {updated} updated, {skipped} skipped")
    if len(response) < 1000:
        break
    skip += 1000

conn.close()

print(f"Done. Inserted: {inserted}, updated: {updated}, skipped: {skipped}")