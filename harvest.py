import csv
import os
import re
import time
import xml.etree.ElementTree as ET
import requests

# Optional: put your real email here (NOT a password!) so Crossref & Zenodo
# know who is asking and let you use their friendlier speed lanes.
CONTACT_EMAIL = ""

OUTPUT_FILE = "dana_candidates.csv"

USER_AGENT = (
    f"DanaCorpusHarvester/1.0 (mailto:{CONTACT_EMAIL})"
    if CONTACT_EMAIL
    else "DanaCorpusHarvester/1.0 (+https://github.com)"
)
HEADERS = {"User-Agent": USER_AGENT}

# Words your robot searches for in each library (edit these anytime!)
SEARCH_TERMS = [
    "Persian corpus",
    "Persian psycholinguistics",
    "Persian speech dataset",
    "Persian normed",
    "Persian aphasia",
    "Farsi corpus",
]

ARXIV_QUERIES = [
    'all:"persian" AND all:"corpus"',
    'all:"persian" AND all:"speech"',
    'all:"persian" AND all:"dataset"',
    'all:"persian" AND all:"psycholinguistics"',
]

HF_SEARCH_TERMS = ["persian", "farsi"]

# Sticky-note keywords for Dana's 6 subject teams (Team 7 checks quality for ALL rows)
TEAM_RULES = {
    "Team 1: Lexical/Morphology/Orthography": [
        "lexical", "morpholog", "orthograph", "word frequency", "word length",
        "homograph", "spelling", "zwnj", "tokeniz", "lemmat", "واژگان", "صرف", "نوشتار",
    ],
    "Team 2: Semantics/Concepts/Images": [
        "semantic", "concret", "imageabil", "polysem", "picture", "naming",
        "visual", "concept", "معناشناس", "عینی", "تصویر",
    ],
    "Team 3: Phonology/Speech/Acoustics": [
        "phonolog", "speech", "acoustic", "prosod", "pitch", "asr", "audio",
        "voice", "spoken", "واج", "گفتار", "آکوستیک",
    ],
    "Team 4: Syntax/Sentence/Discourse": [
        "syntax", "syntactic", "sentence", "discourse", "dependency",
        "treebank", "surprisal", "coherence", "نحو", "جمله", "گفتمان",
    ],
    "Team 5: Acquisition/Experience/Bilingual": [
        "acquisit", "bilingual", "multilingual", "learner", "l2", "cognate",
        "age of acquisition", "child", "اکتساب", "دوزبانه", "چندزبانه", "کودک",
    ],
    "Team 6: Neuropsycholinguistics/Clinical": [
        "aphasia", "clinical", "neuro", "eeg", "fmri", "erp", "disorder",
        "dementia", "alzheimer", "stroke", "emotion", "بالینی", "عصب", "آسیب", "زبان‌پریشی",
    ],
}

FIELDNAMES = [
    "source",
    "query",
    "title",
    "authors",
    "year",
    "id_or_doi",
    "url",
    "suggested_team",
    "quality_check",
    "status",
]


def clean_text(text):
    """Removes messy HTML tags and extra spaces."""
    no_tags = re.sub(r"<[^>]+>", " ", str(text or ""))
    return re.sub(r"\s+", " ", no_tags).strip()


def make_dedup_key(id_or_doi, title):
    """Builds a fingerprint so the robot doesn't write the same item twice."""
    key = (id_or_doi or "").lower().strip()
    if key:
        key = re.sub(r"^https?://(dx\.)?doi\.org/", "", key)
        if "arxiv.org/abs/" in key:
            key = re.sub(r"v\d+$", "", key)
        return key
    return clean_text(title).lower()


def pick_team(text):
    """Matches words in the title/summary to Dana's Teams 1-6."""
    haystack = (text or "").lower()
    matches = [
        team for team, words in TEAM_RULES.items()
        if any(word in haystack for word in words)
    ]
    return "; ".join(matches) if matches else "Needs Triage (General)"


def fetch_crossref():
    items = []
    for q in SEARCH_TERMS:
        params = {"query": q, "rows": 20}
        if CONTACT_EMAIL:
            params["mailto"] = CONTACT_EMAIL
        try:
            r = requests.get("https://api.crossref.org/works", params=params, headers=HEADERS, timeout=30)
            r.raise_for_status()
            for work in r.json().get("message", {}).get("items", []):
                titles = work.get("title") or []
                title = clean_text(titles[0]) if titles else ""
                abstract = clean_text(work.get("abstract", ""))
                issued = work.get("issued", {}).get("date-parts", [])
                year = str(issued[0][0]) if issued and issued[0] and issued[0][0] else ""
                doi = (work.get("DOI") or "").strip()
                authors = ", ".join(
                    f"{a.get('given', '')} {a.get('family', '')}".strip()
                    for a in work.get("author", [])
                    if a.get("given") or a.get("family")
                )
                url = f"https://doi.org/{doi}" if doi else (work.get("URL") or "")
                items.append({
                    "source": "Crossref",
                    "query": q,
                    "title": title,
                    "authors": authors,
                    "year": year,
                    "id_or_doi": doi,
                    "url": url,
                    "suggested_team": pick_team(f"{title} {abstract}"),
                    "quality_check": "Pending Team 7",
                    "status": "New",
                })
        except (requests.RequestException, ValueError, KeyError) as e:
            print(f"[Crossref] Skipped '{q}': {e}")
        time.sleep(0.5)
    return items


def fetch_europe_pmc():
    items = []
    for q in SEARCH_TERMS:
        params = {"query": q, "format": "json", "pageSize": 25, "resultType": "core"}
        try:
            r = requests.get(
                "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                params=params,
                headers=HEADERS,
                timeout=30,
            )
            r.raise_for_status()
            for rec in r.json().get("resultList", {}).get("result", []):
                title = clean_text(rec.get("title", ""))
                abstract = clean_text(rec.get("abstractText", ""))
                doi = (rec.get("doi") or "").strip()
                src = rec.get("source") or ""
                rec_id = str(rec.get("id") or "")
                url = (
                    f"https://doi.org/{doi}"
                    if doi
                    else (f"https://europepmc.org/article/{src}/{rec_id}" if src and rec_id else "")
                )
                items.append({
                    "source": "EuropePMC",
                    "query": q,
                    "title": title,
                    "authors": clean_text(rec.get("authorString", "")),
                    "year": str(rec.get("pubYear") or ""),
                    "id_or_doi": doi or f"{src}:{rec_id}",
                    "url": url,
                    "suggested_team": pick_team(f"{title} {abstract}"),
                    "quality_check": "Pending Team 7",
                    "status": "New",
                })
        except (requests.RequestException, ValueError, KeyError) as e:
            print(f"[EuropePMC] Skipped '{q}': {e}")
        time.sleep(0.5)
    return items


def fetch_arxiv():
    items = []
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    for q in ARXIV_QUERIES:
        params = {"search_query": q, "start": 0, "max_results": 20}
        try:
            r = requests.get(
                "https://export.arxiv.org/api/query",
                params=params,
                headers=HEADERS,
                timeout=30,
            )
            r.raise_for_status()
            root = ET.fromstring(r.content)
            for entry in root.findall("atom:entry", ns):
                id_el = entry.find("atom:id", ns)
                title_el = entry.find("atom:title", ns)
                summary_el = entry.find("atom:summary", ns)
                pub_el = entry.find("atom:published", ns)
                if id_el is None or not id_el.text:
                    continue
                raw_id = id_el.text.strip()
                title = clean_text(title_el.text if title_el is not None else "")
                summary = clean_text(summary_el.text if summary_el is not None else "")
                year = (pub_el.text.strip()[:4]) if pub_el is not None and pub_el.text else ""
                authors = ", ".join(
                    clean_text(a.find("atom:name", ns).text)
                    for a in entry.findall("atom:author", ns)
                    if a.find("atom:name", ns) is not None and a.find("atom:name", ns).text
                )
                link_el = entry.find("atom:link[@type='text/html']", ns)
                url = link_el.attrib.get("href", raw_id) if link_el is not None else raw_id
                items.append({
                    "source": "arXiv",
                    "query": q,
                    "title": title,
                    "authors": authors,
                    "year": year,
                    "id_or_doi": raw_id,
                    "url": url,
                    "suggested_team": pick_team(f"{title} {summary}"),
                    "quality_check": "Pending Team 7",
                    "status": "New",
                })
        except (requests.RequestException, ET.ParseError) as e:
            print(f"[arXiv] Skipped '{q}': {e}")
        # arXiv rule: wait at least 3 seconds between requests!
        time.sleep(3.1)
    return items


def fetch_zenodo():
    items = []
    for q in SEARCH_TERMS:
        # Anonymous Zenodo limit: max 25 results per page, max 30 requests/minute
        params = {"q": q, "size": 25}
        try:
            r = requests.get(
                "https://zenodo.org/api/records",
                params=params,
                headers=HEADERS,
                timeout=30,
            )
            r.raise_for_status()
            for hit in r.json().get("hits", {}).get("hits", []):
                meta = hit.get("metadata", {})
                title = clean_text(meta.get("title", ""))
                desc = clean_text(meta.get("description", ""))
                doi = (hit.get("doi") or meta.get("doi") or "").strip()
                year = (meta.get("publication_date") or "")[:4]
                authors = ", ".join(
                    clean_text(c.get("name", ""))
                    for c in meta.get("creators", [])
                    if c.get("name")
                )
                url = hit.get("links", {}).get("html") or (f"https://doi.org/{doi}" if doi else "")
                items.append({
                    "source": "Zenodo",
                    "query": q,
                    "title": title,
                    "authors": authors,
                    "year": year,
                    "id_or_doi": doi or str(hit.get("id") or ""),
                    "url": url,
                    "suggested_team": pick_team(f"{title} {desc}"),
                    "quality_check": "Pending Team 7",
                    "status": "New",
                })
        except (requests.RequestException, ValueError, KeyError) as e:
            print(f"[Zenodo] Skipped '{q}': {e}")
        time.sleep(2.1)
    return items


def fetch_huggingface():
    items = []
    for q in HF_SEARCH_TERMS:
        params = {"search": q, "limit": 25}
        try:
            r = requests.get(
                "https://huggingface.co/api/datasets",
                params=params,
                headers=HEADERS,
                timeout=30,
            )
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, list):
                continue
            for ds in data:
                ds_id = (ds.get("id") or "").strip()
                if not ds_id:
                    continue
                author = ds.get("author") or (ds_id.split("/")[0] if "/" in ds_id else "")
                year = (ds.get("createdAt") or "")[:4]
                tags_text = " ".join(ds.get("tags") or [])
                items.append({
                    "source": "HuggingFace",
                    "query": q,
                    "title": ds_id,
                    "authors": author,
                    "year": year,
                    "id_or_doi": f"hf:{ds_id}",
                    "url": f"https://huggingface.co/datasets/{ds_id}",
                    "suggested_team": pick_team(f"{ds_id} {tags_text}"),
                    "quality_check": "Pending Team 7",
                    "status": "New",
                })
        except (requests.RequestException, ValueError, KeyError) as e:
            print(f"[HuggingFace] Skipped '{q}': {e}")
        time.sleep(0.5)
    return items


def main():
    existing_rows = []
    seen = set()

    if os.path.exists(OUTPUT_FILE):
        with open(OUTPUT_FILE, mode="r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                existing_rows.append(row)
                seen.add(make_dedup_key(row.get("id_or_doi", ""), row.get("title", "")))

    fresh_items = (
        fetch_crossref()
        + fetch_europe_pmc()
        + fetch_arxiv()
        + fetch_zenodo()
        + fetch_huggingface()
    )

    added = 0
    for item in fresh_items:
        fp = make_dedup_key(item["id_or_doi"], item["title"])
        if not fp or fp in seen:
            continue
        seen.add(fp)
        existing_rows.append(item)
        added += 1

    if added > 0 or not os.path.exists(OUTPUT_FILE):
        # utf-8-sig makes Persian letters look right when opened in Excel
        with open(OUTPUT_FILE, mode="w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
            writer.writeheader()
            writer.writerows(existing_rows)

    print(f"Done! Added {added} brand-new items. Total saved: {len(existing_rows)}.")


if __name__ == "__main__":
    main()
