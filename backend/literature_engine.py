"""
Phase 22 — Intelligent Scientific Literature Matching, Retrieval & Analysis Engine

Safety invariants:
- ZERO writes to India_Data_Center_Map_v8.db, calculation_engine_v4.py, or aec_pi_engine.py.
- NEVER modifies mathematical equations, coefficients, or validation results automatically.
- NEVER bypasses publication paywalls or publisher authentication.
- NEVER fabricates findings, equations, or empirical numbers. Clearly distinguishes
  `full_text`, `abstract_only`, and `metadata_only` analysis.
"""

from __future__ import annotations

import csv
import html
import ipaddress
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse

import httpx

from . import research_engine as re_eng

BASE_DIR = Path(__file__).resolve().parent.parent
RESEARCH_ROOT = BASE_DIR.parent
V8_DB_PATH = BASE_DIR / "data" / "private_research" / "India_Data_Center_Map_v8.db"
LIT_V1_1_CSV = (
    RESEARCH_ROOT
    / "phase17_v8_aecpi"
    / "aecpi"
    / "v1_to_v1_6"
    / "extracted"
    / "v1_1"
    / "india_dc_resource_model_v1_1"
    / "Literature_Register_V1_1.csv"
)

SAFE_UA = "IndiaDCResearchBot/1.0 (Academic Sustainability Research; mailto:research@localhost)"
MAX_FULLTEXT_PDF_BYTES = int(os.getenv("AUTOMATION_MAX_PDF_BYTES", str(12 * 1024 * 1024)))

# Explicit known DOI mappings for V8 literature register rows whose stored URL is not a DOI link
KNOWN_V8_LIT_DOIS: Dict[str, str] = {
    "LIT-01": "10.1016/j.energy.2020.117556",
    "LIT-02": "10.1016/j.resconrec.2022.106323",
    "LIT-06": "10.1088/1748-9326/7/4/045802",
}

KNOWN_V8_LIT_TITLES: Dict[str, str] = {
    "LIT-01": "Statistical analysis for predicting location-specific data center PUE and its improvement potential",
    "LIT-02": "Climate- and technology-specific PUE and WUE estimations for U.S. data centers using a hybrid statistical and thermodynamics-based approach",
    "LIT-03": "2024 United States Data Center Energy Usage Report",
    "LIT-04": "Thermal Guidelines for Data Processing Environments",
    "LIT-05": "Data centres Key performance indicators PUE REF CUE WUE",
    "LIT-06": "Operational water consumption and withdrawal factors for electricity generating technologies",
    "LIT-07": "CO2 Baseline Database for the Indian Power Sector v22.0",
    "LIT-08": "Thermal Power Plant Specific Water Consumption Norms",
    "LIT-09": "Cooling Tower Thermodynamic Mass Balance ASHRAE HVAC Systems",
}

STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "across", "using",
    "based", "data", "center", "centers", "centre", "centres", "study", "analysis",
    "approach", "model", "models", "review", "towards", "case", "new", "various",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_doi(raw: Optional[str]) -> str:
    if not raw:
        return ""
    s = str(raw).strip().lower()
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s)
    s = s.rstrip(".,;)")
    if s.startswith("10."):
        return s
    m = re.search(r"(10\.\d{4,9}/[^\s\"',;)\]>]+)", s)
    return m.group(1).rstrip(".,;)") if m else ""


def _title_tokens(text: Optional[str]) -> set:
    if not text:
        return set()
    toks = re.findall(r"[a-z0-9]+", str(text).lower())
    return {t for t in toks if len(t) >= 3 and t not in STOPWORDS}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def _author_surnames(text: Optional[str]) -> set:
    if not text:
        return set()
    parts = re.split(r"[,;&]|\band\b", str(text), flags=re.I)
    surnames = set()
    for p in parts:
        words = [w for w in re.findall(r"[a-z]+", p.lower()) if len(w) >= 3]
        if words:
            surnames.add(words[-1])
            surnames.add(words[0])
    return surnames - {"et", "al", "ltd", "inc", "univ", "dept"}


def _is_safe_public_url(url: str) -> bool:
    from . import secure_fetch
    ok, _reason, _ips = secure_fetch.validate_public_url(url)
    return ok


def _reconstruct_openalex_abstract(inv_idx: Optional[Dict[str, List[int]]]) -> str:
    if not isinstance(inv_idx, dict) or not inv_idx:
        return ""
    max_pos = -1
    for positions in inv_idx.values():
        if isinstance(positions, list) and positions:
            max_pos = max(max_pos, max(positions))
    if max_pos < 0 or max_pos > 5000:
        return ""
    words = [""] * (max_pos + 1)
    for word, positions in inv_idx.items():
        if not isinstance(positions, list):
            continue
        for pos in positions:
            if 0 <= pos <= max_pos:
                words[pos] = str(word)
    return re.sub(r"\s+", " ", " ".join(w for w in words if w)).strip()


def _strip_jats_xml(raw: Optional[str]) -> str:
    if not raw:
        return ""
    txt = re.sub(r"<[^>]+>", " ", str(raw))
    txt = html.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def _classify_peer_review(
    pub_type: str,
    doi_norm: str,
    venue: str,
    source_url: str,
    openalex_venue_type: str = "",
) -> Tuple[str, str]:
    combined = f"{doi_norm} {venue} {source_url} {pub_type} {openalex_venue_type}".lower()
    if any(k in combined for k in ("arxiv", "ssrn", "rs.3.rs-", "researchsquare", "research square", "preprint", "biorxiv", "medrxiv", "chemrxiv", "engrxiv", "posted-content")):
        return "preprint", "preprint_not_peer_reviewed"
    if "zenodo" in combined or "figshare" in combined or pub_type in ("dataset", "data-set"):
        return "dataset", "unverified_repository_upload"
    if "book-chapter" in combined or "chapter" in pub_type or re.search(r"\.ch\d+$", doi_norm):
        return "book_chapter", "editorial_reviewed_book_chapter"
    if "proceedings" in combined or "conference" in combined:
        return "conference_paper", "conference_proceedings_review"
    if "report" in pub_type or any(k in combined for k in ("lbl.gov", "cea.nic.in", "cgwb.gov.in", "nrel", "iso.org")):
        return "technical_report_or_standard", "institutional_standard_or_report"
    if pub_type in ("journal-article", "article") or openalex_venue_type == "journal":
        # Part H: Do not assume journal label automatically proves independent peer review
        return "journal_article", "journal_peer_review_unverified"
    return (pub_type or "unknown"), "unverified"


# Part H: Reconcile 4 DOIs referenced in phase17 markdown reports missing from Literature_Register_V1_1.csv
RECONCILED_PHASE17_MD_DOIS: List[Dict[str, Any]] = [
    {"ref_id": "P17-MD-01", "doi_norm": "10.1088/1748-9326/abfba1", "title": "The environmental footprint of data centers in the United States (Siddik et al., 2021)", "authors": "Siddik et al.", "year": 2021, "models": "M4_M5"},
    {"ref_id": "P17-MD-02", "doi_norm": "10.1126/science.aba3758", "title": "Recalibrating global data center energy-use estimates (Masanet et al., 2020)", "authors": "Masanet et al.", "year": 2020, "models": "M2_M3"},
    {"ref_id": "P17-MD-03", "doi_norm": "10.1175/jamc-d-11-0143.1", "title": "Wet-bulb temperature from relative humidity and air temperature (Stull, 2011)", "authors": "Stull", "year": 2011, "models": "M3_M4"},
    {"ref_id": "P17-MD-04", "doi_norm": "10.48550/arxiv.2304.03271", "title": "Making AI less thirsty: Uncovering and addressing the secret water footprint of AI models (Li et al., 2023)", "authors": "Li et al.", "year": 2023, "models": "M4_M5"},
]


def build_existing_literature_index(auto_conn: Optional[sqlite3.Connection] = None) -> List[Dict[str, Any]]:
    """Aggregate all previously reviewed literature across V8 DB, AEC-PI V1-V1.8, and versioned register."""
    entries: List[Dict[str, Any]] = []

    # 1. V8 DB: v8_scientific_literature_coefficients (9 core records)
    if V8_DB_PATH.exists():
        cv = sqlite3.connect(f"file:{V8_DB_PATH.as_posix()}?mode=ro", uri=True)
        cv.row_factory = sqlite3.Row
        try:
            for r in cv.execute("SELECT * FROM v8_scientific_literature_coefficients").fetchall():
                lid = r["lit_id"]
                doi_n = normalize_doi(KNOWN_V8_LIT_DOIS.get(lid) or r["source_url"])
                title = KNOWN_V8_LIT_TITLES.get(lid) or r["verified_parameter_or_equation"] or r["citation"]
                yr_m = re.search(r"\b(19|20)\d{2}\b", str(r["citation"] or ""))
                entries.append({
                    "ref_id": lid,
                    "source_register": "V8_DB (v8_scientific_literature_coefficients)",
                    "citation": r["citation"],
                    "title": title,
                    "authors": r["citation"],
                    "year": int(yr_m.group(0)) if yr_m else None,
                    "doi_norm": doi_n,
                    "url": r["source_url"],
                    "models": r["target_models"],
                    "title_tokens": _title_tokens(title),
                    "author_surnames": _author_surnames(r["citation"]),
                })
            # Also include scholarly/DOI entries from global_sources
            for r in cv.execute(
                """
                SELECT global_source_id, publisher_or_authority, source_title, normalized_url, publication_date
                FROM global_sources
                WHERE normalized_url LIKE '%doi.org/%'
                   OR normalized_url LIKE '%sciencedirect%'
                   OR normalized_url LIKE '%springer%'
                   OR normalized_url LIKE '%ieee%'
                   OR normalized_url LIKE '%arxiv%'
                   OR normalized_url LIKE '%lbl.gov%'
                   OR normalized_url LIKE '%nrel%'
                """
            ).fetchall():
                doi_n = normalize_doi(r["normalized_url"])
                title = r["source_title"] or r["publisher_or_authority"] or ""
                yr_m = re.search(r"\b(19|20)\d{2}\b", str(r["publication_date"] or title))
                entries.append({
                    "ref_id": r["global_source_id"],
                    "source_register": "V8_DB (global_sources)",
                    "citation": f"{r['publisher_or_authority']} — {title}",
                    "title": title,
                    "authors": r["publisher_or_authority"] or "",
                    "year": int(yr_m.group(0)) if yr_m else None,
                    "doi_norm": doi_n,
                    "url": r["normalized_url"],
                    "models": None,
                    "title_tokens": _title_tokens(title),
                    "author_surnames": _author_surnames(r["publisher_or_authority"]),
                })
        except sqlite3.Error:
            pass
        finally:
            cv.close()

    # 2. AEC-PI V1.1 Literature Register CSV (18 records spanning M1-M8)
    if LIT_V1_1_CSV.exists():
        try:
            with LIT_V1_1_CSV.open("r", encoding="utf-8", errors="replace") as f:
                for row in csv.DictReader(f):
                    doi_n = normalize_doi(row.get("doi_or_url"))
                    yr_m = re.search(r"\b(19|20)\d{2}\b", str(row.get("authors_year") or ""))
                    title = row.get("title") or ""
                    entries.append({
                        "ref_id": row.get("citation_key") or "AECPI-REF",
                        "source_register": "AEC-PI V1–V1.8 (Literature_Register_V1_1.csv)",
                        "citation": f"{row.get('authors_year')} — {title}",
                        "title": title,
                        "authors": row.get("authors_year") or "",
                        "year": int(yr_m.group(0)) if yr_m else None,
                        "doi_norm": doi_n,
                        "url": row.get("doi_or_url") or "",
                        "models": row.get("used_in_models") or "",
                        "title_tokens": _title_tokens(title),
                        "author_surnames": _author_surnames(row.get("authors_year")),
                    })
        except Exception:
            pass

    # 2b. Reconciled Phase 17 markdown DOIs missing from Literature_Register_V1_1.csv (Part H)
    seen_dois = {e.get("doi_norm") for e in entries if e.get("doi_norm")}
    for rec in RECONCILED_PHASE17_MD_DOIS:
        if rec["doi_norm"] not in seen_dois:
            entries.append({
                "ref_id": rec["ref_id"],
                "source_register": "Phase 17 Markdown Reports (reconciled v22f)",
                "citation": rec["title"],
                "title": rec["title"],
                "authors": rec["authors"],
                "year": rec["year"],
                "doi_norm": rec["doi_norm"],
                "url": f"https://doi.org/{rec['doi_norm']}",
                "models": rec["models"],
                "title_tokens": _title_tokens(rec["title"]),
                "author_surnames": _author_surnames(rec["authors"]),
            })
            seen_dois.add(rec["doi_norm"])

    # 3. Accepted Versioned Literature Register (Phase 22+)
    if auto_conn is not None:
        try:
            has_tbl = auto_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='accepted_literature_register'"
            ).fetchone()
            if has_tbl:
                for r in auto_conn.execute("SELECT * FROM accepted_literature_register").fetchall():
                    entries.append({
                        "ref_id": r["register_code"],
                        "source_register": f"Accepted Register ({r['register_version']})",
                        "citation": r["citation_text"] or r["title"],
                        "title": r["title"],
                        "authors": r["authors_text"] or "",
                        "year": r["publication_year"],
                        "doi_norm": normalize_doi(r["doi"]),
                        "url": r["source_url"] or "",
                        "models": r["applicable_models_json"] or "",
                        "title_tokens": _title_tokens(r["title"]),
                        "author_surnames": _author_surnames(r["authors_text"]),
                    })
        except sqlite3.Error:
            pass

    return entries


def match_against_existing_literature(
    doi: Optional[str],
    title: Optional[str],
    authors_text: Optional[str],
    year: Optional[int],
    index: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Check DOI, title similarity, and author+year+title against all prior registers."""
    doi_n = normalize_doi(doi)
    t_toks = _title_tokens(title)
    a_surnames = _author_surnames(authors_text)

    best: Optional[Tuple[float, str, Dict[str, Any]]] = None
    for entry in index:
        if doi_n and entry["doi_norm"] and doi_n == entry["doi_norm"]:
            return {
                "is_already_reviewed": True,
                "match_type": "exact_doi",
                "match_score": 1.0,
                "matched_ref_id": entry["ref_id"],
                "matched_source": entry["source_register"],
                "matched_citation": entry["citation"],
                "matched_models": entry["models"],
            }
        j = _jaccard(t_toks, entry["title_tokens"])
        if j >= 0.72:
            cand = (j, "title_similarity", entry)
            if not best or cand[0] > best[0]:
                best = cand
        elif year and entry.get("year") and int(year) == int(entry["year"]):
            a_overlap = len(a_surnames & entry["author_surnames"]) if (a_surnames and entry["author_surnames"]) else 0
            if a_overlap >= 1 and j >= 0.45:
                score = min(0.95, j + 0.25)
                cand = (score, "author_year_title", entry)
                if not best or cand[0] > best[0]:
                    best = cand

    if best:
        score, mtype, entry = best
        return {
            "is_already_reviewed": True,
            "match_type": mtype,
            "match_score": round(score, 3),
            "matched_ref_id": entry["ref_id"],
            "matched_source": entry["source_register"],
            "matched_citation": entry["citation"],
            "matched_models": entry["models"],
        }
    return {
        "is_already_reviewed": False,
        "match_type": "none",
        "match_score": 0.0,
        "matched_ref_id": None,
        "matched_source": None,
        "matched_citation": None,
        "matched_models": None,
    }


def retrieve_paper_content(item: Dict[str, Any]) -> Dict[str, Any]:
    """
    Retrieve permitted public metadata, abstract, and open-access PDF full text (if available).
    Never bypasses paywalls or publisher logins.
    """
    doi_n = normalize_doi(item.get("doi") or item.get("source_url"))
    src_url = (item.get("source_url") or "").strip()
    abstract = ""
    full_text = ""
    oa_pdf_url = ""
    venue = ""
    pub_type = ""
    oa_venue_type = ""
    is_open_access = False
    authors_fetched = item.get("authors_text") or ""
    year_fetched = item.get("publication_year")
    notes: List[str] = []

    headers = {"User-Agent": SAFE_UA}

    # 1. OpenAlex lookup (abstract_inverted_index + OA PDF URL + venue/type)
    oa_endpoint = ""
    if doi_n:
        oa_endpoint = f"https://api.openalex.org/works/https://doi.org/{quote(doi_n, safe='/')}"
    elif "openalex.org/W" in src_url or "openalex.org/w" in src_url:
        m_w = re.search(r"(W\d+)", src_url, re.I)
        if m_w:
            oa_endpoint = f"https://api.openalex.org/works/{m_w.group(1).upper()}"

    if oa_endpoint:
        try:
            from . import secure_fetch
            res_oa = secure_fetch.fetch_public_bytes_streaming(oa_endpoint, max_bytes=2 * 1024 * 1024, timeout_s=12.0, headers=headers)
            if res_oa["ok"]:
                w = json.loads(res_oa["data"].decode("utf-8", errors="replace"))
                abs_oa = _reconstruct_openalex_abstract(w.get("abstract_inverted_index"))
                if abs_oa and len(abs_oa) > len(abstract):
                    abstract = abs_oa
                pub_type = str(w.get("type") or pub_type)
                if not year_fetched and w.get("publication_year"):
                    year_fetched = int(w["publication_year"])
                if not authors_fetched and w.get("authorships"):
                    authors_fetched = ", ".join(
                        a.get("author", {}).get("display_name", "")
                        for a in (w.get("authorships") or [])[:6]
                        if a.get("author", {}).get("display_name")
                    )
                oa_info = w.get("open_access") or {}
                is_open_access = bool(oa_info.get("is_oa"))
                prim = w.get("primary_location") or {}
                src_obj = prim.get("source") or {}
                venue = str(src_obj.get("display_name") or venue)
                oa_venue_type = str(src_obj.get("type") or "")
                best_oa = w.get("best_oa_location") or {}
                cand_pdf = best_oa.get("pdf_url") or prim.get("pdf_url") or ""
                if cand_pdf and _is_safe_public_url(cand_pdf):
                    oa_pdf_url = str(cand_pdf)
                notes.append("OpenAlex metadata fetched (secure streaming).")
            else:
                notes.append(f"OpenAlex unavailable: {res_oa.get('error') or res_oa.get('status_code')}.")
        except Exception as exc:
            notes.append(f"OpenAlex lookup error: {str(exc)[:100]}")

    # 2. Crossref lookup for abstract/venue/type if DOI exists (secure redirect-validated fetch)
    if doi_n and (not abstract or not venue or not authors_fetched):
        try:
            from . import secure_fetch
            res_cr = secure_fetch.fetch_public_bytes_streaming(
                f"https://api.crossref.org/works/{quote(doi_n, safe='/')}",
                max_bytes=2 * 1024 * 1024, timeout_s=12.0, headers=headers,
            )
            if res_cr["ok"]:
                msg = (json.loads(res_cr["data"].decode("utf-8", errors="replace")) or {}).get("message") or {}
                if not abstract and msg.get("abstract"):
                    abstract = _strip_jats_xml(msg.get("abstract"))
                if not pub_type and msg.get("type"):
                    pub_type = str(msg.get("type"))
                if not venue:
                    ct = msg.get("container-title") or []
                    venue = str(ct[0] if ct else (msg.get("publisher") or ""))
                if not authors_fetched and msg.get("author"):
                    authors_fetched = ", ".join(
                        f"{a.get('given', '')} {a.get('family', '')}".strip()
                        for a in (msg.get("author") or [])[:6]
                    ).strip()
                if not year_fetched:
                    try:
                        year_fetched = int((msg.get("issued", {}).get("date-parts") or [[None]])[0][0])
                    except Exception:
                        pass
                notes.append("Crossref metadata fetched (secure streaming).")
            else:
                notes.append(f"Crossref unavailable: {res_cr.get('error') or res_cr.get('status_code')}.")
        except Exception as exc:
            notes.append(f"Crossref lookup error: {str(exc)[:100]}")

    # 3. Attempt strictly open-access PDF download (secure manual redirect validation + streaming byte cap!)
    pdf_was_truncated = False
    if oa_pdf_url and is_open_access and _is_safe_public_url(oa_pdf_url):
        try:
            from . import secure_fetch
            res_pdf = secure_fetch.fetch_public_bytes_streaming(
                oa_pdf_url, max_bytes=MAX_FULLTEXT_PDF_BYTES, timeout_s=18.0, headers=headers,
            )
            ctype = (res_pdf.get("content_type") or "").lower()
            if res_pdf["ok"] and not res_pdf.get("truncated") and ("pdf" in ctype or oa_pdf_url.lower().endswith(".pdf")):
                extracted = re_eng.extract_clean_text_from_bytes(
                    res_pdf["data"],
                    content_type="application/pdf",
                    keywords=("equation", "pue", "wue", "cooling", "water", "energy", "measured", "methodology", "limitation", "india"),
                )
                if extracted and len(extracted.strip()) >= 800:
                    if len(extracted) > 14000:
                        full_text = extracted[:14000]
                        pdf_was_truncated = True
                        notes.append(f"Open-access PDF selected excerpts extracted ({len(full_text)} of {len(extracted)} chars).")
                    else:
                        full_text = extracted
                        notes.append(f"Open-access PDF extracted ({len(full_text)} chars).")
            elif res_pdf.get("truncated"):
                notes.append("Open-access PDF exceeded size cap; fell back to abstract.")
            elif res_pdf.get("status_code") in (401, 403):
                notes.append(f"OA PDF URL returned HTTP {res_pdf['status_code']} (restricted; not bypassed).")
            elif res_pdf.get("error"):
                notes.append(f"OA PDF skipped: {res_pdf['error'][:100]}")
        except Exception as exc:
            notes.append(f"OA PDF fetch skipped: {str(exc)[:100]}")

    # Fallback: reuse existing abstract snippet if APIs returned empty
    if not abstract and (item.get("abstract_snippet") or "").strip():
        abstract = str(item["abstract_snippet"]).strip()

    pub_type_norm, peer_review_status = _classify_peer_review(pub_type, doi_n, venue, src_url, oa_venue_type)

    if full_text:
        # Part H: Distinguish selected keyword-ranked excerpts from complete full-text analysis!
        analysis_depth = "selected_full_text_excerpts" if pdf_was_truncated else "full_text"
        access_status = "open_access_pdf_excerpted" if pdf_was_truncated else "open_access_pdf"
    elif abstract and len(abstract.strip()) >= 60:
        analysis_depth = "abstract_only"
        access_status = "abstract_available"
    else:
        analysis_depth = "metadata_only"
        access_status = "metadata_only_paywalled_or_restricted"

    return {
        "doi_norm": doi_n,
        "authors_text": authors_fetched or None,
        "publication_year": year_fetched,
        "venue": venue or None,
        "publication_type": pub_type_norm,
        "peer_review_status": peer_review_status,
        "is_open_access": is_open_access,
        "oa_pdf_url": oa_pdf_url or None,
        "abstract_text": abstract or None,
        "full_text_excerpt": full_text or None,
        "analysis_depth": analysis_depth,
        "access_status": access_status,
        "retrieval_notes": " ".join(notes)[:500],
    }


def analyze_paper_with_gemini(
    item: Dict[str, Any],
    retrieved: Dict[str, Any],
    existing_match: Dict[str, Any],
) -> Dict[str, Any]:
    """Analyze a scientific publication using Gemini strictly from retrieved public content."""
    depth = retrieved["analysis_depth"]
    text_for_analysis = (retrieved.get("full_text_excerpt") or retrieved.get("abstract_text") or "").strip()

    # For metadata-only papers, NEVER ask Gemini to invent findings, equations, or numbers!
    if depth == "metadata_only" or len(text_for_analysis) < 60:
        title_low = (item.get("title") or "").lower()
        inferred_models = []
        if any(k in title_low for k in ("capacity", "it load", "rack", "server")): inferred_models.append("M1")
        if any(k in title_low for k in ("energy", "electricity", "power", "pue")): inferred_models.append("M2")
        if any(k in title_low for k in ("pue", "climate", "ambient", "thermal", "wet-bulb")): inferred_models.append("M3")
        if any(k in title_low for k in ("wue", "water", "cooling", "evaporat", "liquid", "recycled")): inferred_models.append("M4")
        if any(k in title_low for k in ("grid", "indirect water", "power plant", "generation")): inferred_models.append("M5")
        if any(k in title_low for k in ("carbon", "emission", "co2", "ghg", "cue")): inferred_models.append("M6")
        if any(k in title_low for k in ("groundwater", "aquifer", "cgwb")): inferred_models.append("M7")
        if any(k in title_low for k in ("forecast", "future", "demand", "projection", "ai surge")): inferred_models.append("M8")
        return {
            "ok": True,
            "gemini_model": "none (metadata_only safeguard)",
            "analysis": {
                "research_objective": "Unavailable — only publication metadata (title/DOI) is publicly accessible; abstract and full text are behind a paywall or missing.",
                "key_findings": ["Abstract and full text could not be accessed publicly. No scientific findings inferred."],
                "relevant_equations": [],
                "empirical_measurements": [],
                "project_relevance": "medium" if inferred_models else "low",
                "relevance_note": "Assessed strictly from title metadata; manual access or open-access copy required before scientific integration.",
                "applicable_models": inferred_models,
                "potential_improvements": "Obtain legitimate author/institutional copy to inspect methodology, coefficients, and applicability to Indian climates.",
                "scientific_limitations": "Metadata-only record: equations, empirical values, peer-review details, and study limitations cannot be verified without the abstract or full text.",
            },
            "error": "",
        }

    depth_rule = (
        "FULL-TEXT CONTENT OR SELECTED EXCERPTS PROVIDED (open-access PDF). Extract only equations, measurements, and findings explicitly present in the provided text. Note if excerpts are truncated."
        if depth in ("full_text", "selected_full_text_excerpts")
        else "ABSTRACT ONLY PROVIDED (full text paywalled or unavailable). Do NOT fabricate equations, internal methodology coefficients, or body-table numbers not stated in the abstract. Leave relevant_equations or empirical_measurements as [] if not explicitly stated in the abstract."
    )

    prompt = (
        "You are a rigorous scientific literature analyst for an India Data Center Sustainability Research project "
        "(AEC-PI models: M1=IT capacity, M2=Electricity use, M3=Climate PUE, M4=Direct cooling water, "
        "M5=Indirect grid water footprint, M6=Carbon emissions, M7=Groundwater stress, M8=Future demand & uncertainty).\n"
        f"IMPORTANT ACCESS BOUNDARY: {depth_rule}\n"
        "NEVER fabricate findings, equations, citations, or empirical numbers.\n"
        "Do NOT suggest automatically replacing validated AEC-PI equations.\n\n"
        f"TITLE: {item.get('title')}\n"
        f"AUTHORS: {retrieved.get('authors_text') or item.get('authors_text') or 'Unavailable'}\n"
        f"YEAR: {retrieved.get('publication_year') or item.get('publication_year') or 'Unknown'}\n"
        f"VENUE: {retrieved.get('venue') or 'Unknown'}\n"
        f"PUBLICATION_TYPE: {retrieved.get('publication_type')}\n"
        f"PEER_REVIEW_STATUS: {retrieved.get('peer_review_status')}\n"
        f"EXISTING_REGISTER_MATCH: {json.dumps(existing_match)}\n"
        f"AVAILABLE_SOURCE_TEXT ({depth}):\n{text_for_analysis[:9500]}\n\n"
        "Return STRICT JSON matching this schema:\n"
        '{"research_objective": "concise 1-2 sentence objective strictly grounded in text", '
        '"key_findings": ["finding 1", "finding 2"], '
        '"relevant_equations": ["equation exactly as shown or empty array if not in text"], '
        '"empirical_measurements": ["reported measurement with unit/region or empty array if not in text"], '
        '"project_relevance": "high|medium|low|none", '
        '"relevance_note": "1-2 sentences explaining how this relates to India DC energy/water/climate sustainability", '
        '"applicable_models": ["M3", "M4"], '
        '"potential_improvements": "concrete cautious suggestions for future literature review or sensitivity checks (no auto-changes)", '
        '"scientific_limitations": "geographic transferability (e.g. US vs India), preprint/non-peer-reviewed status, missing meters, abstract-only limits, etc."}'
    )
    ok, parsed, model, err = re_eng.call_gemini_json(prompt, max_tokens=1600)
    if not ok or not isinstance(parsed, dict):
        return {"ok": False, "gemini_model": model, "analysis": None, "error": err or "Gemini analysis failed"}

    # Sanitize applicable_models to strictly M1..M8
    raw_models = parsed.get("applicable_models") or []
    clean_models = [str(m).strip().upper() for m in raw_models if str(m).strip().upper() in {f"M{i}" for i in range(1, 9)}]
    clean_rel = str(parsed.get("project_relevance") or "low").strip().lower()
    if clean_rel not in ("high", "medium", "low", "none"):
        clean_rel = "low"

    return {
        "ok": True,
        "gemini_model": model,
        "analysis": {
            "research_objective": str(parsed.get("research_objective") or "").strip()[:800],
            "key_findings": [str(x).strip()[:400] for x in (parsed.get("key_findings") or []) if str(x).strip()][:8],
            "relevant_equations": [str(x).strip()[:300] for x in (parsed.get("relevant_equations") or []) if str(x).strip()][:8],
            "empirical_measurements": [str(x).strip()[:300] for x in (parsed.get("empirical_measurements") or []) if str(x).strip()][:8],
            "project_relevance": clean_rel,
            "relevance_note": str(parsed.get("relevance_note") or "").strip()[:600],
            "applicable_models": sorted(set(clean_models)),
            "potential_improvements": str(parsed.get("potential_improvements") or "").strip()[:800],
            "scientific_limitations": str(parsed.get("scientific_limitations") or "").strip()[:800],
        },
        "error": "",
    }


def enrich_and_analyze_literature_row(
    conn: sqlite3.Connection,
    lit_id: int,
    existing_index: Optional[List[Dict[str, Any]]] = None,
    use_gemini: bool = True,
) -> Dict[str, Any]:
    """Run matching + public content retrieval + Gemini analysis and persist strictly in staging DB."""
    row = conn.execute("SELECT * FROM literature_items WHERE id=?", (lit_id,)).fetchone()
    if not row:
        raise ValueError(f"Literature item #{lit_id} not found.")
    item = dict(row)
    idx = existing_index if existing_index is not None else build_existing_literature_index(conn)

    # 1. Retrieve permitted public metadata / abstract / OA full text
    retrieved = retrieve_paper_content(item)

    # 2. Match against all existing registers (using enriched DOI/authors/year too)
    match = match_against_existing_literature(
        retrieved.get("doi_norm") or item.get("doi"),
        item.get("title"),
        retrieved.get("authors_text") or item.get("authors_text"),
        retrieved.get("publication_year") or item.get("publication_year"),
        idx,
    )

    # 3. Gemini scientific analysis (strictly honoring abstract_only vs full_text vs metadata_only)
    analysis_res = {"ok": True, "gemini_model": "skipped", "analysis": None, "error": ""}
    if use_gemini:
        analysis_res = analyze_paper_with_gemini(item, retrieved, match)

    analysis = analysis_res.get("analysis") or {}
    now = _now_iso()

    # Determine automatic novelty classification (never auto-accepts or auto-rejects!)
    if match["is_already_reviewed"]:
        novelty_class = "already_reviewed_duplicate"
    elif retrieved["analysis_depth"] == "full_text":
        novelty_class = "new_full_text_analyzed"
    elif retrieved["analysis_depth"] == "abstract_only":
        novelty_class = "new_abstract_analyzed"
    else:
        novelty_class = "new_metadata_only"

    # Keep current admin status if already decided; only keep/mark duplicate if pending & exact match
    cur_status = item.get("review_status") or "pending"
    new_status = cur_status

    conn.execute(
        """
        UPDATE literature_items SET
            authors_text = COALESCE(?, authors_text),
            publication_year = COALESCE(?, publication_year),
            abstract_snippet = COALESCE(?, abstract_snippet),
            publication_type = ?,
            venue = ?,
            peer_review_status = ?,
            is_open_access = ?,
            oa_pdf_url = ?,
            access_status = ?,
            analysis_depth = ?,
            retrieval_notes = ?,
            is_already_reviewed = ?,
            match_type = ?,
            match_score = ?,
            matched_ref_id = ?,
            matched_source = ?,
            matched_citation = ?,
            research_objective = ?,
            key_findings_json = ?,
            relevant_equations_json = ?,
            empirical_measurements_json = ?,
            project_relevance = ?,
            relevance_note = ?,
            applicable_models_json = ?,
            potential_improvements = ?,
            scientific_limitations = ?,
            gemini_model = ?,
            analysis_error = ?,
            novelty_class = ?,
            analyzed_at = ?,
            review_status = ?
        WHERE id = ?
        """,
        (
            retrieved.get("authors_text"),
            retrieved.get("publication_year"),
            (retrieved.get("abstract_text") or "")[:3000] or None,
            retrieved.get("publication_type"),
            retrieved.get("venue"),
            retrieved.get("peer_review_status"),
            1 if retrieved.get("is_open_access") else 0,
            retrieved.get("oa_pdf_url"),
            retrieved.get("access_status"),
            retrieved.get("analysis_depth"),
            retrieved.get("retrieval_notes"),
            1 if match["is_already_reviewed"] else 0,
            match["match_type"],
            match["match_score"],
            match["matched_ref_id"],
            match["matched_source"],
            match["matched_citation"],
            analysis.get("research_objective"),
            json.dumps(analysis.get("key_findings") or []),
            json.dumps(analysis.get("relevant_equations") or []),
            json.dumps(analysis.get("empirical_measurements") or []),
            analysis.get("project_relevance"),
            analysis.get("relevance_note"),
            json.dumps(analysis.get("applicable_models") or []),
            analysis.get("potential_improvements"),
            analysis.get("scientific_limitations"),
            analysis_res.get("gemini_model"),
            analysis_res.get("error") or None,
            novelty_class,
            now,
            new_status,
            lit_id,
        ),
    )
    conn.commit()
    return {
        "ok": True,
        "id": lit_id,
        "title": item.get("title"),
        "analysis_depth": retrieved["analysis_depth"],
        "is_already_reviewed": match["is_already_reviewed"],
        "matched_ref_id": match["matched_ref_id"],
        "peer_review_status": retrieved["peer_review_status"],
        "project_relevance": analysis.get("project_relevance"),
        "applicable_models": analysis.get("applicable_models") or [],
        "gemini_model": analysis_res.get("gemini_model"),
        "gemini_error": analysis_res.get("error") or None,
    }
