"""Medical research assistant backed by PubMed (NCBI E-utilities, free, no key).

If OPENAI_API_KEY or ANTHROPIC_API_KEY is set, abstracts are summarised by an
LLM; otherwise a lightweight extractive summary is produced locally.
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from collections import Counter

import httpx

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
STOP = set("""a an the and or of to in on for with by from at as is are was were be been this that these those
we our it its into than then also may can not no between among during after before over under
patients patient study studies results conclusion methods background using used""".split())


async def search_pubmed(query: str, limit: int = 5) -> list[dict]:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(f"{EUTILS}/esearch.fcgi", params={
            "db": "pubmed", "term": query, "retmax": limit, "retmode": "json", "sort": "relevance"})
        r.raise_for_status()
        ids = r.json().get("esearchresult", {}).get("idlist", [])
        if not ids:
            return []
        r = await client.get(f"{EUTILS}/efetch.fcgi", params={
            "db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
        r.raise_for_status()
    return parse_pubmed_xml(r.text)


def parse_pubmed_xml(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    out = []
    for art in root.findall(".//PubmedArticle"):
        pmid = art.findtext(".//PMID", "")
        title = "".join(art.find(".//ArticleTitle").itertext()) if art.find(".//ArticleTitle") is not None else ""
        abstract = " ".join("".join(t.itertext()) for t in art.findall(".//AbstractText"))
        journal = art.findtext(".//Journal/Title", "")
        year = art.findtext(".//PubDate/Year") or art.findtext(".//PubDate/MedlineDate", "")
        out.append({
            "pmid": pmid, "title": title.strip(), "journal": journal, "year": year[:4],
            "abstract": abstract.strip(), "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        })
    return out


def extractive_summary(text: str, n: int = 2) -> str:
    sents = re.split(r"(?<=[.!?])\s+", text.strip())
    if len(sents) <= n:
        return text.strip()
    words = [w for w in re.findall(r"[a-z]+", text.lower()) if w not in STOP and len(w) > 2]
    freq = Counter(words)
    scored = []
    for i, s in enumerate(sents):
        toks = [w for w in re.findall(r"[a-z]+", s.lower()) if w in freq]
        score = sum(freq[w] for w in toks) / (len(toks) + 1)
        if re.search(r"conclu|result|significant|reduc|improv|associated", s, re.I):
            score *= 1.5
        scored.append((score, i, s))
    best = sorted(sorted(scored, reverse=True)[:n], key=lambda x: x[1])
    return " ".join(s for _, _, s in best)


async def llm_summary(query: str, papers: list[dict]) -> str | None:
    ctx = "\n\n".join(f"[{i+1}] {p['title']} ({p['year']})\n{p['abstract'][:1500]}" for i, p in enumerate(papers))
    prompt = (f"You are a clinical research assistant. Question: {query}\n\n"
              f"Using only the abstracts below, write a concise evidence summary (5-7 sentences) "
              f"with citations like [1]. Note limitations. Not medical advice.\n\n{ctx}")
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            if os.getenv("ANTHROPIC_API_KEY"):
                r = await client.post("https://api.anthropic.com/v1/messages", headers={
                    "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                    json={"model": os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5"), "max_tokens": 600,
                          "messages": [{"role": "user", "content": prompt}]})
                r.raise_for_status()
                return r.json()["content"][0]["text"]
            if os.getenv("OPENAI_API_KEY"):
                r = await client.post("https://api.openai.com/v1/chat/completions", headers={
                    "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                    json={"model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                          "messages": [{"role": "user", "content": prompt}]})
                r.raise_for_status()
                return r.json()["choices"][0]["message"]["content"]
    except Exception:
        return None
    return None


async def research(query: str, limit: int = 5) -> dict:
    papers = await search_pubmed(query, limit)
    for p in papers:
        p["summary"] = extractive_summary(p["abstract"]) if p["abstract"] else "No abstract available."
    overview = await llm_summary(query, papers) if papers else None
    return {"query": query, "count": len(papers), "llm_used": overview is not None,
            "overview": overview, "papers": papers}
