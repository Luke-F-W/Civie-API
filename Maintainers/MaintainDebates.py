"""
This scans the Oireachtas debates API. Debates not already in the SQLite database
are added to the debates table, and debates whose API record has changed are
replaced. For each new or changed debate the xml is downloaded and parsed into
debatestuff (title, sections, speeches). The SQLite database has many fields for
just general data on the record, like membercodes, titles etc... just to query by,
then the last section is JSON of the object which will be returned to the end
client via my super cool API
"""
from lxml import etree
import re, unicodedata, json, requests, time, sqlite3

# show prints straight away, even when run through another script
import sys
sys.stdout.reconfigure(line_buffering=True)

#paths
dbpath = "/var/www/flask_app/Database/civie.db"

# the xml files use this "namespace" prefix
ns = {"akn": "http://docs.oasis-open.org/legaldocml/ns/akn/3.0/CSD13"}


#either get normal text from xml, or just "" if nothing is there
def get_text(element):
    if element is None:
        return ""
    return etree.tostring(element, method="text", encoding="unicode").strip()


#normalises names, this function is used everywhere atp, makes Jamie O'Donoghue turn into jamieodonoghue
def normalisename(name):
    name = unicodedata.normalize('NFKD', name)
    name = name.encode('ASCII', 'ignore')
    name = name.decode('utf-8')
    name = re.sub('[^a-zA-Z]', '', name)
    return name.lower()


#read all the people listed in the xml and store their info in a dict
def getpeople(xml_content):
    tree = etree.fromstring(xml_content)
    people = {}
    for person in tree.findall(".//akn:TLCPerson", ns):
        code = person.get("href").split("/")[-1]
        #normalised the same way as speech "by", so they match
        people[normalisename(person.get("eId"))] = {
            "name": person.get("showAs"),
            "membercode": code,
            "imageURL": "https://data.oireachtas.ie/ie/oireachtas/member/" + code + "/image/large"
        }
    return people


#turn one <speech> tag into a dict with name + text, or "" if empty :D
def parse_speech(speech, people):
    #grab every paragraph's text and join it into one block of text
    paragraphs = []
    for p in speech.findall(".//akn:p", ns):
        p_text = get_text(p)
        if p_text:
            paragraphs.append(p_text)
    text = " ".join(paragraphs)

    if not text:
        return None

    #figure out who said it, using the people dict if we can
    by = normalisename(speech.get("by", ""))
    person = people.get(by)

    if person:
        name = person["name"]
    else:
        from_tag = speech.find("akn:from", ns)
        name = get_text(from_tag) if from_tag is not None else None

    return {
        "name": name,
        "membercode": person["membercode"] if person else None,
        "imageurl": person["imageURL"] if person else None,
        "speechtext": text
    }


#turn a whole debate xml file into a dict with a title + list of sections
def parse_debate_xml(xml_content, people):
    tree = etree.fromstring(xml_content)

    #title is in one of either block ("is None" because text-only elements count as False)
    title_block = tree.find(".//akn:block[@name='committee_en']", ns)
    if title_block is None:
        title_block = tree.find(".//akn:block[@name='proponent_en']", ns)
    title = get_text(title_block)

    #go through every section and collect its speeches
    sections = []
    for sec in tree.findall(".//akn:debateSection", ns):
        heading = sec.find("akn:heading", ns)

        speeches = []
        for speech in sec.findall("akn:speech", ns):
            parsed = parse_speech(speech, people)
            if parsed is not None:
                speeches.append(parsed)

        #only keep sections that actually have speeches in them
        if speeches:
            sections.append({
                "title": get_text(heading),
                "speeches": speeches
            })

    return {"title": title, "sections": sections}


#changes membercodes to names
def codestonames(codes):
    names = []
    for code in codes.split("|"):
        name = code.split(".")[0]
        name = name.replace("-", " ")
        names.append(name)
    return " | ".join(names)

#gets membercodes from an obj
def getmembercodes(obj):
    codes = []
    seen = set()
    debatestuff = obj.get("debatestuff", {})
    for section in debatestuff.get("sections", []):
        for speech in section.get("speeches", []):
            code = speech.get("membercode")
            if code and code not in seen:
                seen.add(code)
                codes.append(code)
    return "|".join(codes)

#gets titles from json
def getsectiontitles(obj):
    titles = []
    debatestuff = obj.get("debatestuff", {})
    for section in debatestuff.get("sections", []):
        title = section.get("title")
        if title:
            titles.append(title)
    return "|".join(titles)

#compares the stored JSON with the api object, ignoring the debatestuff we added
def isunchanged(storedjson, apiobj):
    stored = json.loads(storedjson)
    stored.pop("debatestuff", None)
    return stored == apiobj

#gets one page of results, retrying if the api misbehaves
def fetchpage(skip):
    url = "https://api.oireachtas.ie/v1/debates?skip=" + str(skip) + "&limit=500"
    for attempt in range(1, 6):
        try:
            print(f"Requesting {url} (try {attempt}/5)")
            r = requests.get(url, timeout=60)
            r.raise_for_status()
            return r.json().get("results")
        except requests.RequestException as e:
            print(f"API error: {e}")
            if attempt < 5:
                print(f"Waiting {5 * attempt}s before retrying")
                time.sleep(5 * attempt)
    raise SystemExit("Oireachtas API still failing, giving up")


print(f"Opening database: {dbpath}")
conn = sqlite3.connect(dbpath, timeout=30)
cur = conn.cursor()

#index on the uri so checking for duplicates is quick
print("Checking uri index (slow the first time while it builds)...")
start = time.time()
cur.execute("CREATE INDEX IF NOT EXISTS idx_debate_uri ON debates (json_extract(JSON, '$.debateRecord.uri'))")
conn.commit()
print(f"Index ready in {time.time() - start:.1f}s")

skip = 0
recordno = 0
inserted = 0
updated = 0
skipped = 0
failed = 0

#looks for new or changed records
while True:
    response = fetchpage(skip)
    if not response:
        print("No more results")
        break
    print(f"Got {len(response)} debates (skip={skip})")

    for b in response:
        debate = b["debateRecord"]
        number = recordno
        recordno += 1

        existing = cur.execute(
            "SELECT rowid, JSON FROM debates WHERE json_extract(JSON, '$.debateRecord.uri') = ?",
            (debate["uri"],)
        ).fetchone()

        #skip if the stored copy matches the api
        if existing and isunchanged(existing[1], b):
            print(f"Skipped. DebateNo: {number}")
            skipped += 1
            continue

        label = "Changed" if existing else "New"
        print(f"{label} debate. DebateNo: {number}, date: {b['contextDate']}")

        #if this debate has an xml version available, download and parse it
        xml_entry = debate.get("formats", {}).get("xml")
        if xml_entry:
            try:
                print(f"  Downloading {xml_entry['uri']}")
                r = requests.get(xml_entry["uri"], timeout=10)
                r.raise_for_status()
                people = getpeople(r.content)
                b["debatestuff"] = parse_debate_xml(r.content, people)
                print(f"  Parsed {len(b['debatestuff']['sections'])} sections, {len(people)} people")
            except Exception as e:
                #any old row is left alone and gets retried next run
                print(f"  Failed {xml_entry['uri']}: {e}")
                failed += 1
                continue
            del r, people  # free the raw xml + people dict as soon as parsing is done
            time.sleep(0.1)
        else:
            print("  No XML available, saving without speeches")

        membercodes = getmembercodes(b)
        values = (
            b["contextDate"],
            membercodes,
            getsectiontitles(b),
            debate["house"]["houseCode"],
            debate["debateType"],
            codestonames(membercodes) if membercodes else "",
            json.dumps(b, ensure_ascii=False)
        )

        if existing:
            cur.execute("""
                UPDATE debates SET
                ContextDate = ?, MemberCodes = ?, DebateTitles = ?,
                HouseCode = ?, DebateType = ?, NamesOfMembers = ?, JSON = ?
                WHERE rowid = ?
            """, values + (existing[0],))
            updated += 1
            print(f"  [UPDATED] DebateNo: {number}")
        else:
            cur.execute("""
                INSERT INTO debates (
                ContextDate, MemberCodes, DebateTitles,
                HouseCode, DebateType, NamesOfMembers, JSON
                )
                VALUES (?,?,?,?,?,?,?)
            """, values)
            inserted += 1
            print(f"  [INSERTED] DebateNo: {number}")
        conn.commit()  # commit each one so the database isn't locked during downloads

        b.pop("debatestuff", None)
        del values

    print(f"Page done. Inserted: {inserted}, updated: {updated}, skipped: {skipped}, failed: {failed}")
    if len(response) < 500:
        break
    skip += 500
    time.sleep(0.1)

conn.close()

print(f"Done. Inserted: {inserted}, updated: {updated}, skipped: {skipped}, failed: {failed}")