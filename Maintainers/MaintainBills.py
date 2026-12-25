"""
This scans the Oireachtas legislation API. Bills not already in the SQLite database
are added to the Legislation table, and bills whose JSON has changed are updated.
The SQLite database has many fields for just general data on the record, like
membercodes, tallies, dates etc... just to query by, then the last section is JSON
of the object which will be returned to the end client via my super cool API
"""
import json, sqlite3, requests
from bs4 import BeautifulSoup

#paths
dbpath = "/var/www/flask_app/Database/civie.db"
conn = sqlite3.connect(dbpath)
cur = conn.cursor()
skip = 0

#changes membercodes to names
def codestonames(codes):
    names = []
    for code in codes.split("|"):
        name = code.split(".")[0]
        name = name.replace("-", " ")
        names.append(name)
    return " | ".join(names)

def clean(x):
    return BeautifulSoup(x, "html.parser").get_text() if x else None

#turns an API result into a dict of column values
def build_row(b):
    bill = b["bill"]

    #membercodes, which are annoying
    membercodes_list = []
    for s in bill.get("sponsors", []):
        uri = (
            s.get("sponsor", {})
            .get("by", {})
            .get("uri")
        )
        if uri:
            membercodes_list.append(uri.split("/")[-1])
    membercodes = "|".join(membercodes_list)

    return {
        "BillNo": bill["billNo"],
        "BillType": bill["billType"],
        "BillYear": bill["billYear"],
        #json has HTML in these, must be cleaned
        "LongTitleEn": clean(bill["longTitleEn"]),
        "LongTitleGa": clean(bill["longTitleGa"]),
        "ShortTitleEn": clean(bill["shortTitleEn"]),
        "ShortTitleGa": clean(bill["shortTitleGa"]),
        "Source": bill["source"],
        "Status": bill["status"],
        "contextDate": b["contextDate"],
        "Membercodes": membercodes,
        "NamesOfMembers": codestonames(membercodes) if membercodes else "",
        "JSON": json.dumps(b),
    }

inserted = updated = unchanged = 0

print("Starting legislation sync...")

while True:
    url = "https://api.oireachtas.ie/v1/legislation?bill_status=&skip=" + str(skip) + "&limit=1000&lang=en"
    print(f"Fetching bills from skip={skip}...")
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    response = response.json().get("results")
    if not response:
        print("No more results.")
        break

    print(f"Received {len(response)} bills")

    for b in response:
        bill_no = b["bill"]["billNo"]
        billYear = b["bill"]["billYear"]

        cur.execute("SELECT JSON FROM Legislation WHERE BillNo = ? AND BillYear = ?", (bill_no, billYear))
        existing = cur.fetchone()

        #compare parsed objects, so key order and spacing don't matter
        if existing and existing[0] and json.loads(existing[0]) == b:
            unchanged += 1
            print(f"[SKIPPED] Bill {bill_no} of {billYear} (unchanged)")
            continue

        row = build_row(b)

        if existing:
            #update every column so the query fields stay in step with the JSON
            assignments = ", ".join(f"{col} = :{col}" for col in row)
            cur.execute(
                f"UPDATE Legislation SET {assignments} WHERE BillNo = :BillNo AND BillYear = :BillYear",
                row
            )
            updated += 1
            print(f"[UPDATED] Bill {bill_no} of {billYear}")
        else:
            columns = ", ".join(row)
            placeholders = ", ".join(f":{col}" for col in row)
            cur.execute(f"INSERT INTO Legislation ({columns}) VALUES ({placeholders})", row)
            inserted += 1
            print(f"[INSERTED] Bill {bill_no} of {billYear}")

    conn.commit()
    print(f"Committed batch. So far: {inserted} inserted, {updated} updated, {unchanged} unchanged")
    if len(response) < 1000:
        break
    skip += 1000

conn.close()

print(f"done. inserted: {inserted}, updated: {updated}, unchanged: {unchanged}")