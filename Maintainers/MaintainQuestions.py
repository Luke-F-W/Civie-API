"""
This scans the Oireachtas questions API. Questions not already in the SQLite
database are added to the Questions table, and questions whose JSON has changed
are updated. The SQLite database has many fields for just general data on the
record, like membercodes, dates etc... just to query by, then the last section is
JSON of the object which will be returned to the end client via my super cool API
"""
import requests, json, sqlite3

#paths
dbpath = "/var/www/flask_app/Database/civie.db"

print(f"Opening database: {dbpath}")
conn = sqlite3.connect(dbpath, timeout=30)
cur = conn.cursor()

#index so looking up each question is quick (slow the first time while it builds)
print("Checking question index...")
cur.execute("CREATE INDEX IF NOT EXISTS idx_question_lookup ON Questions (QuestionNumber, QuestionType, contextDate)")
conn.commit()

skip = 0
recordno = 0
inserted = updated = skipped = 0

#looks for new or changed records
while True:
    url = "https://api.oireachtas.ie/v1/questions?skip=" + str(skip) + "&limit=1000&qtype=&show_answers=true"
    print(f"Fetching questions from skip={skip}...")
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    response = response.json().get("results")
    if not response:
        print("No more results")
        break
    print(f"Got {len(response)} questions")

    for b in response:
        quest = b["question"]
        questionno = quest["questionNumber"]
        questiontype = quest["questionType"]
        contextDate = b["contextDate"]
        number = recordno
        recordno += 1

        cur.execute(
            "SELECT JSON FROM Questions WHERE QuestionNumber = ? AND QuestionType = ? AND contextDate = ?",
            (questionno, questiontype, contextDate)
        )
        existing = cur.fetchone()

        #skip if the stored copy matches the api
        if existing and existing[0] and json.loads(existing[0]) == b:
            print(f"Skipped. QuestionNo: {number}")
            skipped += 1
            continue

        values = (
            quest["showAs"],
            quest["answerText"],
            quest["to"]["showAs"],
            quest["by"]["showAs"],
            quest["by"]["memberCode"],
            json.dumps(b),
            questionno,
            questiontype,
            contextDate
        )

        if existing:
            cur.execute("""
                UPDATE Questions SET
                Question = ?, answerText = ?, QuestionTo = ?,
                QuestionBy = ?, MembercodeBy = ?, JSON = ?
                WHERE QuestionNumber = ? AND QuestionType = ? AND contextDate = ?
            """, values)
            updated += 1
            print(f"[UPDATED] QuestionNo: {number}")
        else:
            cur.execute("""
                INSERT INTO Questions (
                Question, answerText, QuestionTo, QuestionBy, MembercodeBy, JSON,
                QuestionNumber, QuestionType, contextDate
                )
                VALUES (?,?,?,?,?,?,?,?,?)
            """, values)
            inserted += 1
            print(f"[INSERTED] QuestionNo: {number}")

    conn.commit()
    print(f"Committed batch. So far: {inserted} inserted, {updated} updated, {skipped} skipped")
    if len(response) < 1000:
        break
    skip += 1000

conn.close()

print(f"Done. Inserted: {inserted}, updated: {updated}, skipped: {skipped}")