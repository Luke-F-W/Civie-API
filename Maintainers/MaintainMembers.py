"""
This scans the Oireachtas members API. Members not already in the SQLite database
are added to the Members table, and members whose JSON has changed are updated.
The SQLite database has a few fields for just general data on the record, to query
by, then the last section is JSON of the object which will be returned to the end
client via my super cool API
"""
import requests, json, sqlite3

#paths
dbpath = "/var/www/flask_app/Database/civie.db"

print(f"Opening database: {dbpath}")
conn = sqlite3.connect(dbpath, timeout=30)
cur = conn.cursor()

skip = 0
recordno = 0
inserted = updated = skipped = 0

#goes through all records for members
while True:
    url = "https://api.oireachtas.ie/v1/members?date_start=2015-01-01&skip=" + str(skip) + "&limit=1000"
    print(f"Fetching members from skip={skip}...")
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    response = response.json().get("results")
    if not response:
        print("No more results")
        break
    print(f"Got {len(response)} members")

    for b in response:
        member = b["member"]
        membercode = member["memberCode"]
        number = recordno
        recordno += 1

        #add the image before comparing, because the stored JSON has it too
        image = "https://data.oireachtas.ie/ie/oireachtas/member/id/" + membercode + "/image/large"
        member["image"] = image

        cur.execute("SELECT JSON FROM Members WHERE MemberCode = ?", (membercode,))
        existing = cur.fetchone()

        #skip if the stored copy matches the api
        if existing and existing[0] and json.loads(existing[0]) == b:
            print(f"Skipped. MemberNo: {number} ({membercode})")
            skipped += 1
            continue

        values = (
            member["fullName"],
            member["firstName"],
            member["lastName"],
            image,
            json.dumps(b),
            membercode
        )

        if existing:
            cur.execute("""
                UPDATE Members SET
                FullName = ?, FirstName = ?, LastName = ?,
                Image = ?, JSON = ?
                WHERE MemberCode = ?
            """, values)
            updated += 1
            print(f"[UPDATED] MemberNo: {number} ({membercode})")
        else:
            cur.execute("""
                INSERT INTO Members (
                FullName, FirstName, LastName,
                Image, JSON, MemberCode
                )
                VALUES (?,?,?,?,?,?)
            """, values)
            inserted += 1
            print(f"[INSERTED] MemberNo: {number} ({membercode})")

    conn.commit()
    print(f"Committed batch. So far: {inserted} inserted, {updated} updated, {skipped} skipped")
    if len(response) < 1000:
        break
    skip += 1000

conn.close()

print(f"Done. Inserted: {inserted}, updated: {updated}, skipped: {skipped}")