"""Fetch DGCA source files and normalize them into aggregated CSVs.

Downloads DGCA portal/S3 workbooks (domestic monthly + international quarterly
traffic), with a temporary PDF fallback for inaccessible international Table 4
Excel sources, and writes tidy aggregate CSVs under data/normalized/
for the clean stage.
"""

from __future__ import annotations
from functools import cache

import argparse
import hashlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from openpyxl.utils import get_column_letter
import html
import json
import os
import re
import time
import warnings
from dataclasses import dataclass
from datetime import date
from email.utils import formatdate, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import pandas as pd
import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
AVIATION_RAW_DIR = RAW_DIR / "aviation"
DGCA_RAW_DIR = AVIATION_RAW_DIR / "dgca"
AGGREGATED_DIR = ROOT / "data" / "normalized"
_TIMED_OUT = False
_TIMEOUT_STARTED_AT: float | None = None

DGCA_SCAN_URL = "https://www.dgca.gov.in/digigov-portal/scan?"
DGCA_S3_BASE = "https://public-prd-dgca.s3.ap-south-1.amazonaws.com"
DGCA_DOMESTIC_PATH = (
    "InventoryList/dataReports/aviationDataStatistics/airTransport/domestic/monthly"
)
DGCA_INTERNATIONAL_PATH = (
    "InventoryList/dataReports/aviationDataStatistics/airTransport/international/quaterly"
)
DGCA_PARENT_CONTENT_ID = "4184"
DGCA_RULE_BOOK_ID = "259"

REQUEST_DATA = {
    "baseLocale": "",
    "screenId": "10000001",
    "classification": "",
    "actionVal": "viewStaticData",
    "requestType": "ApplicationRH",
    "attachId": "",
    "langType": "2",
    "ruleBookId": DGCA_RULE_BOOK_ID,
    "attr": "",
}

MONTH_MAP = {
    "JAN": "01",
    "JANUARY": "01",
    "FEB": "02",
    "FEBRUARY": "02",
    "FEBURUARY": "02",
    "MAR": "03",
    "MARCH": "03",
    "APR": "04",
    "APRIL": "04",
    "MAY": "05",
    "JUN": "06",
    "JUNE": "06",
    "JUL": "07",
    "JULY": "07",
    "AUG": "08",
    "AUGUST": "08",
    "SEP": "09",
    "SEPT": "09",
    "SEPTEMBER": "09",
    "OCT": "10",
    "OCTOBER": "10",
    "NOV": "11",
    "NOVEMBER": "11",
    "DEC": "12",
    "DECEMBER": "12",
}

AIRLINE_MAP = {
    "air asia": "AirAsia India",
    "air asia india": "AirAsia India",
    "air deccan": "Air Deccan",
    "air heritage": "Air Heritage",
    "air india": "Air India",
    "air india express": "Air India Express",
    "air taxi": "Air Taxi",
    "airasia": "AirAsia India",
    "aircarnival": "Air Carnival",
    "aircosta": "Air Costa",
    "airindia": "Air India",
    "airindiaexpress": "Air India Express",
    "airodisha": "Air Odisha",
    "airpegasus": "Air Pegasus",
    "aix connect": "AIX Connect",
    "akasa air": "Akasa Air",
    "alliance": "Alliance Air",
    "alliance air": "Alliance Air",
    "bluedart": "Blue Dart Aviation",
    "deccanair": "Air Deccan",
    "fly": "Fly91",
    "flybig": "Flybig",
    "go air": "Go First",
    "goair": "Go First",
    "india one air": "India One Air",
    "indigo": "IndiGo",
    "jetairways": "Jet Airways",
    "jetlite": "JetLite",
    "pawan hans": "Pawan Hans",
    "pawanhans": "Pawan Hans",
    "quikjetcargo": "QuikJet Cargo",
    "spicejet": "SpiceJet",
    "star air": "Star Air",
    "starair": "Star Air",
    "totaldom": "Total Domestic",
    "totalint": "Total International",
    "trujet": "TruJet",
    "truejet": "TruJet",
    "vistara": "Vistara",
    "zoomair": "Zoom Air",
}

DOMESTIC_CARRIER_COLUMNS = [
    "Type",
    "Airline",
    "Year",
    "Month",
    "Aircraft Number",
    "Aircraft Hours",
    "Aircraft Kilometres",
    "Passenger Number",
    "Passenger Kilometers",
    "Seat Kilometers",
    "Passenger Load Factor",
    "Freight",
    "Mail",
    "Total Cargo",
    "Passenger Tonne Kilometer",
    "Mail Tonne Kilometer",
    "Freight Tonne Kilometer",
    "Total Tonne Kilometer",
    "Available Tonne Kilometer",
    "Weight Load Factor",
]

INTERNATIONAL_COLUMNS = {
    "1": [
        "Year",
        "Quarter",
        "Airline",
        "PaxToIndia",
        "PaxFromIndia",
        "FreightToIndia",
        "FreightFromIndia",
    ],
    "2": [
        "Year",
        "Quarter",
        "Airline",
        "PaxToIndiaM1",
        "PaxFromIndiaM1",
        "FreightToIndiaM1",
        "FreightFromIndiaM1",
        "PaxToIndiaM2",
        "PaxFromIndiaM2",
        "FreightToIndiaM2",
        "FreightFromIndiaM2",
        "PaxToIndiaM3",
        "PaxFromIndiaM3",
        "FreightToIndiaM3",
        "FreightFromIndiaM3",
    ],
    "3": [
        "Year",
        "Quarter",
        "Country",
        "PaxToIndia",
        "PaxFromIndia",
        "FreightToIndia",
        "FreightFromIndia",
    ],
    "4": [
        "Year",
        "Quarter",
        "City1",
        "City2",
        "PaxToCity2",
        "PaxFromCity2",
        "FreightToCity2",
        "FreightFromCity2",
    ],
}

@dataclass(frozen=True)
class DownloadStats:
    attempted: int = 0
    downloaded: int = 0
    cached: int = 0
    missing: int = 0
    failed: int = 0

    def add(self, status: str) -> "DownloadStats":
        values = self.__dict__.copy()
        values["attempted"] += 1
        values[status] += 1
        return DownloadStats(**values)


class DataUrlExtractor(HTMLParser):
    """Extract DGCA portal ``data-url`` attributes without a browser."""

    def __init__(self) -> None:
        super().__init__()
        self.data_urls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        for name, value in attrs:
            if name == "data-url" and value:
                self.data_urls.append(value)


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": (
                "india-aviation-stats/1.0 "
                "(direct-source open data ingestion; contact via GitHub)"
            )
        }
    )
    return session


def _download_timeout() -> int:
    return int(os.environ.get("DOWNLOAD_TIMEOUT", "0"))


def _sleep_seconds() -> float:
    return float(os.environ.get("DGCA_DISCOVERY_SLEEP", "0.5"))


def _time_remaining(started: float) -> bool:
    global _TIMED_OUT
    timeout = _download_timeout()
    if timeout <= 0:
        return True
    effective_started = _TIMEOUT_STARTED_AT if _TIMEOUT_STARTED_AT is not None else started
    if (time.monotonic() - effective_started) < timeout:
        return True
    _TIMED_OUT = True
    return False


def was_timed_out() -> bool:
    """Return whether this ingestion run hit the soft download timeout."""
    return _TIMED_OUT


def _clean_text(value: object) -> str:
    if pd.isna(value):
        return ""
    return re.sub(r"\s+", " ", str(value).strip())


def _clean_key(value: object) -> str:
    text = re.sub(r"[^A-Z0-9]+", " ", _clean_text(value).upper()).strip()
    return text.replace("PASSENEGER", "PASSENGER")


def _to_number(value: object) -> float | int | None:
    if pd.isna(value):
        return None
    if isinstance(value, (int, float)):
        return value
    text = _clean_text(value).replace(",", "")
    if text in {"", "-"}:
        return 0
    try:
        return float(text)
    except ValueError:
        return None


def _to_source_number(value: object) -> float:
    number = _to_number(value)
    return 0 if number is None else float(number)


def _month_number(value: object) -> str | None:
    key = _clean_key(value).replace("*", "")
    return MONTH_MAP.get(key)


def _normalize_airline(name: str) -> str:
    key = re.sub(r"\d+", "", name).replace("%20", " ")
    key = re.sub(r"[_-]+", " ", key)
    key = re.sub(r"\s+", " ", key).strip().lower()
    return AIRLINE_MAP.get(key, key.title())


def _source_year_from_filename(path: Path) -> int | None:
    match = re.search(r"(\d{2})(?!.*\d)", path.stem)
    if not match:
        return None
    return 2000 + int(match.group(1))


def _date_from_domestic_city_filename(path: Path) -> tuple[int, str] | None:
    stem = unquote(path.stem).replace("%20", " ")
    stem = re.sub(r"\bAPR\s+IL\b", "APRIL", stem, flags=re.IGNORECASE)
    month_pattern = "|".join(sorted(MONTH_MAP, key=len, reverse=True))
    match = re.search(rf"\b({month_pattern})\b\s*,?\s*(20\d{{2}})", stem, re.IGNORECASE)
    if not match:
        return None
    month = MONTH_MAP[_clean_key(match.group(1))]
    return int(match.group(2)), month


def _read_excel(path: Path) -> pd.DataFrame:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return pd.read_excel(path, header=None)


def _read_excel_sheets(path: Path) -> list[pd.DataFrame]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sheets = pd.read_excel(path, header=None, sheet_name=None)
    return list(sheets.values())


def _airport_source_labels() -> list[str]:
    mappings = yaml.safe_load((ROOT / "mappings.yaml").read_text())
    labels: set[str] = set()
    for code, airport in (mappings.get("airports") or {}).items():
        labels.add(_clean_key(code))
        labels.add(_clean_key(airport.get("city", "")))
        for variant in airport.get("variants", []) or []:
            label = variant.get("label", "") if isinstance(variant, dict) else variant
            labels.add(_clean_key(label))
    labels.update(_clean_key(label) for label in (mappings.get("airport_aliases") or {}))
    return sorted((label for label in labels if label), key=lambda label: (-len(label), label))


def _find_header_row(df: pd.DataFrame, required_terms: list[str]) -> int | None:
    required = [term.upper() for term in required_terms]
    for idx, row in df.iterrows():
        text = " ".join(_clean_key(value) for value in row.tolist())
        if all(term in text for term in required):
            return int(idx)
    return None


def _find_col(header: pd.Series, *terms: str) -> int | None:
    normalized_terms = [term.upper() for term in terms]
    for col, value in header.items():
        text = _clean_key(value)
        if all(term in text for term in normalized_terms):
            return int(col)
    return None


def _iter_html_strings(content: str) -> list[str]:
    strings = [content]
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, ValueError):
        return strings

    def visit(obj: object) -> None:
        if isinstance(obj, dict):
            for value in obj.values():
                visit(value)
        elif isinstance(obj, list):
            for item in obj:
                visit(item)
        elif isinstance(obj, str):
            if "<a" in obj.lower() or "data-url" in obj.lower() or "<table" in obj.lower():
                strings.append(obj)
            elif obj.strip().startswith(("{", "[")):
                try:
                    visit(json.loads(obj))
                except (json.JSONDecodeError, ValueError):
                    pass

    visit(data)
    return strings


def _extract_data_urls(content: str) -> list[str]:
    urls: list[str] = []
    for html_content in _iter_html_strings(content):
        parser = DataUrlExtractor()
        parser.feed(html_content)
        urls.extend(parser.data_urls)
        urls.extend(re.findall(r"jsp[/a-zA-Z0-9 _%,.()-]+", html_content))
    return sorted(set(html.unescape(url).strip() for url in urls if url.strip()))


def _normalize_dgca_url(raw_url: str) -> str | None:
    raw_url = html.unescape(raw_url).strip()
    if not raw_url:
        return None
    if raw_url.startswith("http"):
        return raw_url
    if raw_url.startswith("jsp/dgca"):
        return raw_url.replace("jsp/dgca", DGCA_S3_BASE, 1)
    if raw_url.startswith("InventoryList/"):
        return f"{DGCA_S3_BASE}/{raw_url}"
    return None


def _extract_excel_urls(content: str) -> set[str]:
    urls: set[str] = set()
    for raw_url in _extract_data_urls(content):
        normalized = _normalize_dgca_url(raw_url)
        if normalized and normalized.lower().endswith((".xls", ".xlsx")):
            urls.add(normalized)
    return urls


def _extract_html_content_ids(content: str) -> set[str]:
    ids: set[str] = set()
    for raw_url in _extract_data_urls(content):
        if "/html" not in raw_url.lower() and not raw_url.lower().endswith(".html"):
            continue
        parts = [part for part in raw_url.split("/") if part]
        for part in reversed(parts):
            if part.isdigit() and len(part) >= 3:
                ids.add(part)
                break

    patterns = [
        r"monthlyStatistics/[^\"']*/(\d+)/html",
        r"yearly/[^\"']*/(\d+)/html",
        r"jsp/[^\"']*/(\d+)/[^\"']*\.html",
    ]
    for pattern in patterns:
        ids.update(re.findall(pattern, content, flags=re.IGNORECASE))
    return ids


class DGCAPortal:
    def __init__(self, session: requests.Session | None = None) -> None:
        self.session = session or _session()

    def request(self, content_id: str, service_name: str) -> str:
        data = {
            **REQUEST_DATA,
            "contentId": content_id,
            "serviceName": service_name,
        }
        resp = self.session.post(DGCA_SCAN_URL, data=data, timeout=60)
        resp.raise_for_status()
        return resp.text

    def discover_domestic_urls(self) -> list[str]:
        parent = self.request(DGCA_PARENT_CONTENT_ID, "getParentData")
        year_ids = sorted(_extract_html_content_ids(parent))
        # Some portal sessions return one year's detail (with a single
        # city-pair link) in place of the multi-year index.
        if len(year_ids) < 2:
            return []
        print(f"  DGCA domestic discovery: {len(year_ids)} content sections", flush=True)

        visited: set[str] = set()
        urls: set[str] = set()
        for content_id in year_ids:
            urls.update(self._discover_recursive(content_id, visited, depth=0))
        return sorted(urls)

    def _discover_recursive(
        self,
        content_id: str,
        visited: set[str],
        depth: int,
        max_depth: int = 10,
    ) -> set[str]:
        if content_id in visited or depth > max_depth:
            return set()
        visited.add(content_id)

        try:
            content = self.request(content_id, "fetchRulebookContentDtlsList")
        except requests.RequestException as exc:
            print(f"    WARNING: DGCA contentId {content_id} failed: {exc}", flush=True)
            return set()

        urls = _extract_excel_urls(content)
        nested_ids = _extract_html_content_ids(content)
        if _sleep_seconds() > 0:
            time.sleep(_sleep_seconds())

        for nested_id in nested_ids:
            urls.update(self._discover_recursive(nested_id, visited, depth + 1, max_depth))
        return urls


def _cache_urls(path: Path, urls: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(urls) + "\n")


def _read_cached_urls(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [line.strip() for line in path.read_text().splitlines() if line.strip()]


def discover_dgca_domestic_urls(refresh: bool = False) -> list[str]:
    cache_path = DGCA_RAW_DIR / "urls" / "domestic.txt"
    cached = _read_cached_urls(cache_path)
    if cached and not refresh:
        print(f"  DGCA domestic discovery: using {len(cached)} cached URLs", flush=True)
        return cached

    # Responses can stick to a stale year for the lifetime of a session.
    # A refresh must discover new periods, even when the cache is populated.
    for attempt in range(1, 7):
        with _session() as session:
            urls = DGCAPortal(session).discover_domestic_urls()
        if urls:
            if not any("totaldom" in url.lower() for url in urls) or not any(
                "citypair" in url.lower() for url in urls
            ):
                raise ValueError("Incomplete DGCA domestic workbook index")
            _cache_urls(cache_path, urls)
            return urls
        print(f"  Missing DGCA year index on attempt {attempt}", flush=True)
    raise ValueError("DGCA did not return its domestic year index")


def generate_dgca_international_urls(start_year: int = 2015, end_year: int | None = None) -> list[str]:
    end_year = end_year or date.today().year
    urls: list[str] = []
    for year in range(start_year, end_year + 1):
        yy = str(year)[-2:]
        for quarter in range(1, 5):
            for table in range(1, 5):
                urls.append(
                    f"{DGCA_S3_BASE}/{DGCA_INTERNATIONAL_PATH}/{yy}Q{quarter}_{table}.xlsx"
                )
    _cache_urls(DGCA_RAW_DIR / "urls" / "international.txt", urls)
    return urls


def _international_table_stem(path: Path) -> tuple[str, str] | None:
    match = re.match(r"(\d{2}Q[1-4])_([1-4])$", path.stem, flags=re.IGNORECASE)
    if not match:
        return None
    return match.group(1).upper(), match.group(2)


def missing_international_table4_pdf_urls(source_dir: Path) -> list[str]:
    """PDF fallbacks for international Table 4 periods whose Excel file is absent.

    DGCA occasionally lists the Table 4 Excel link but leaves the S3 object
    inaccessible while the matching PDF is public. Limit probing to periods where
    the sibling international tables are already present locally.
    """
    available: dict[str, set[str]] = {}
    for path in _excel_files(source_dir):
        parsed = _international_table_stem(path)
        if parsed is None:
            continue
        period, table = parsed
        available.setdefault(period, set()).add(table)

    urls = []
    for period, tables in sorted(available.items()):
        if "4" in tables or not (tables & {"1", "2", "3"}):
            continue
        urls.append(f"{DGCA_S3_BASE}/{DGCA_INTERNATIONAL_PATH}/{period}_4.pdf")
    return urls


def cleanup_obsolete_international_pdf_fallbacks(source_dir: Path) -> int:
    """Remove Table 4 PDF fallbacks once the matching Excel source exists."""
    excel_periods = {
        parsed[0]
        for path in _excel_files(source_dir)
        if (parsed := _international_table_stem(path)) and parsed[1] == "4"
    }
    removed = 0
    for path in _pdf_files(source_dir):
        parsed = _international_table_stem(path)
        if parsed and parsed[1] == "4" and parsed[0] in excel_periods:
            path.unlink()
            removed += 1
    if removed:
        print(f"  Removed obsolete DGCA international PDF fallback(s): {removed}", flush=True)
    return removed


def download_international_pdf_fallbacks(
    source_dir: Path,
    *,
    force: bool = False,
) -> DownloadStats:
    cleanup_obsolete_international_pdf_fallbacks(source_dir)
    urls = missing_international_table4_pdf_urls(source_dir)
    if not urls:
        return DownloadStats()
    print(f"  Downloading DGCA international PDF fallbacks: {len(urls):,}", flush=True)
    stats = download_urls(
        urls,
        source_dir,
        force=force,
        quiet_missing=True,
        missing_statuses={403, 404},
    )
    print(f"    {stats}", flush=True)
    return stats


def _filename_for_url(url: str) -> str:
    return unquote(Path(urlparse(url).path).name)


def _dgca_source_url_variants(url: str) -> list[str]:
    """Return common DGCA S3 object-key variants for a discovered workbook URL.

    The DGCA portal sometimes links to a title-case filename while the actual
    S3 object uses uppercase month text, or has one extra space after a comma.
    S3 keys are case-sensitive, so a valid portal link can still return 403.
    """
    parsed = urlparse(url)
    if parsed.netloc != "public-prd-dgca.s3.ap-south-1.amazonaws.com":
        return []

    decoded_path = unquote(parsed.path)
    if DGCA_DOMESTIC_PATH not in decoded_path:
        return []

    directory, filename = decoded_path.rsplit("/", 1)
    month_pattern = "|".join(sorted(MONTH_MAP, key=len, reverse=True))
    match = re.search(rf"\b({month_pattern})\b\s*,?\s*(20\d{{2}})", filename, re.IGNORECASE)
    if not match:
        return []

    month = _clean_key(match.group(1)).replace(" ", "")
    year = match.group(2)
    prefix = filename[: match.start()]
    suffix = filename[match.end() :]
    candidate_names = [
        f"{prefix}{month} {year}{suffix}",
        f"{prefix} {month} {year}{suffix}",
    ]

    variants = []
    for name in candidate_names:
        if name == filename or name in variants:
            continue
        candidate_path = quote(f"{directory}/{name}", safe="/,()._-")
        variants.append(parsed._replace(path=candidate_path).geturl())
    return variants


def download_file(
    url: str,
    dest: Path,
    session: requests.Session,
    started: float,
    force: bool = False,
    quiet_missing: bool = False,
    missing_statuses: set[int] | None = None,
) -> str:
    if not _time_remaining(started):
        return "failed"

    missing_statuses = missing_statuses or {404}
    headers: dict[str, str] = {}
    if dest.exists() and not force:
        headers["If-Modified-Since"] = formatdate(dest.stat().st_mtime, usegmt=True)

    urls_to_try = [url, *_dgca_source_url_variants(url)]
    resp = None
    for idx, candidate_url in enumerate(urls_to_try):
        try:
            resp = session.get(candidate_url, headers=headers, stream=True, timeout=120)
        except requests.RequestException as exc:
            print(f"    ERROR downloading {dest.name}: {exc}", flush=True)
            return "failed"

        if resp.status_code in {403, 404} and idx < len(urls_to_try) - 1:
            continue

        if candidate_url != url and resp.status_code < 400:
            print(
                f"    Recovered via filename variant: {_filename_for_url(candidate_url)}",
                flush=True,
            )
        break

    if resp is None:
        return "failed"

    if resp.status_code == 304:
        return "cached"
    if resp.status_code in missing_statuses:
        if not quiet_missing:
            print(f"    Missing at source: {dest.name}", flush=True)
        return "missing"

    try:
        resp.raise_for_status()
    except requests.RequestException as exc:
        print(f"    ERROR downloading {dest.name}: {exc}", flush=True)
        return "failed"

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    with open(tmp, "wb") as handle:
        for chunk in resp.iter_content(chunk_size=1024 * 1024):
            if chunk:
                handle.write(chunk)
    tmp.rename(dest)

    if "Last-Modified" in resp.headers:
        try:
            server_dt = parsedate_to_datetime(resp.headers["Last-Modified"])
            os.utime(dest, (server_dt.timestamp(), server_dt.timestamp()))
        except (TypeError, ValueError, OSError):
            pass

    return "downloaded"


def download_urls(
    urls: list[str],
    dest_dir: Path,
    *,
    force: bool = False,
    quiet_missing: bool = False,
    missing_statuses: set[int] | None = None,
) -> DownloadStats:
    started = time.monotonic()
    # Keep each destination on one worker, even for differently encoded
    # links. Reuse four connections to the public workbook store.
    groups = defaultdict(list)
    for url in urls:
        groups[_filename_for_url(url)].append(url)
    batches = list(groups.items())

    def fetch_batch(batch):
        results = []
        with _session() as session:
            for name, links in batch:
                for link in links:
                    if not _time_remaining(started):
                        print("  Soft timeout reached; stopping source downloads", flush=True)
                        return results
                    results.append(download_file(
                        link,
                        dest_dir / name,
                        session=session,
                        started=started,
                        force=force,
                        quiet_missing=quiet_missing,
                        missing_statuses=missing_statuses,
                    ))
        return results

    stats = DownloadStats()
    workers = 4
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for results in pool.map(fetch_batch, (batches[i::workers] for i in range(workers))):
            for status in results:
                stats = stats.add(status)
    return stats


def _excel_files(path: Path) -> list[Path]:
    return sorted(
        file
        for file in path.glob("*")
        if file.suffix.lower() in {".xls", ".xlsx"} and not file.name.endswith(".tmp")
    )


def _pdf_files(path: Path) -> list[Path]:
    return sorted(
        file
        for file in path.glob("*")
        if file.suffix.lower() == ".pdf" and not file.name.endswith(".tmp")
    )


def _display_path(path: Path) -> Path:
    try:
        return path.relative_to(ROOT)
    except ValueError:
        return path


class SourceConflictError(ValueError):
    """Two versions compete for a single reporting unit."""


def source_key(path):
    if "CITYPAIR" in path.name.upper():
        period = _date_from_domestic_city_filename(path)
        if not period:
            raise ValueError(f"Unrecognized city-pair period in {path}")
        return ("citypair", *period)
    if meta := _international_meta(path):
        return ("international", *meta)
    return ("carrier", _normalize_airline(path.stem), _source_year_from_filename(path))


def select_sources(paths):
    """Deduplicate whole workbooks only, independently of discovery/cache order."""
    grouped = defaultdict(list)
    for path in sorted(paths):
        grouped[source_key(path)].append(path)
    selected, aliases, conflicts = [], [], []
    for key, group in grouped.items():
        if len(group) > 1:
            hashes = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in group}
            if len(set(hashes.values())) != 1:
                conflicts.append(
                    f"{key}: "
                    + ", ".join(
                        f"{p.name} ({p.stat().st_size} bytes, mtime {p.stat().st_mtime}, {digest})"
                        for p, digest in hashes.items()
                    )
                )
                continue
            for alias in group[1:]:
                aliases.append((group[0], alias))
                print(f"Source alias: {group[0].name} == {alias.name} (sha256 {hashes[alias][:12]})")
        selected.append(group[0])
    if conflicts:
        raise SourceConflictError("\n".join(conflicts))
    return selected, aliases, conflicts


def check_units(df, path, sheet=1):
    for i, row in df.iterrows():
        months = [j for j, cell in row.items() if _clean_key(cell) == "MONTH"]
        if not months:
            continue
        for offset, sub in [(3, 1), (5, 0), (6, 0), (14, 1), (15, 0)]:
            j = months[0] + offset
            value = df.iloc[i + sub, j] if j < len(row) and i + sub < len(df) else None
            if not re.search(r"\bTHOUSANDS?\b", _clean_key(value)):
                cell = f"{get_column_letter(j + 1)}{i + sub + 1}"
                raise ValueError(f"{path.name} sheet {sheet}!{cell}: expected thousands, got {value}")


def scan_source_notes(df, path, sheet, period=None):
    starred = set()
    notes = []
    for (i, j), value in df.stack().items():
        text = _clean_text(value)
        if "*" in text and (month := _month_number(text)):
            starred.add(f"{_source_year_from_filename(path)}-{month}")
        if re.search(r"not (?:been )?(?:submitted|furnished|received|reported|provided)", text, re.I):
            notes.append((f"{get_column_letter(j + 1)}{i + 1}", text))
    return [
        dict(file=path.name, sheet=sheet, cell=cell, text=text, period=m)
        for cell, text in notes
        for m in ([period] if period else sorted(starred) or ["unknown"])
    ]


def capture_control(rows, path, df, dataset, period, columns):
    if rows is None:
        return
    # Earlier domestic files have a two-direction TOTAL followed by a combined
    # GRAND TOTAL. International tables also contain operator subtotals.
    for i, row in df.iterrows():
        label = _clean_key(row.iloc[0])
        if not re.fullmatch(
            r"(?:GRAND )?TOTALS?(?: DOMESTIC (?:AND )?FOREIGN (?:OPERATORS|CARRIERS))?", label
        ):
            continue
        vals = [_to_number(row.iloc[c]) for c in columns]
        if not any(x is not None for x in vals):
            continue
        if dataset == "city" and all(v is not None for v in vals):
            measure = "direction_sum"
        else:
            measure = "passengers"
        rows.append(
            dict(
                dataset=dataset,
                period=period,
                measure=measure,
                value=sum(x or 0 for x in vals),
                file=path.name,
                row=i + 1,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            )
        )


def parse_domestic_city_file(path: Path, notes=None, controls=None) -> pd.DataFrame:
    file_date = _date_from_domestic_city_filename(path)
    if not file_date:
        return pd.DataFrame()
    year, month = file_date

    records = []
    for sheet, df in enumerate(_read_excel_sheets(path), 1):
        header_row = _find_header_row(df, ["TO CITY", "FROM CITY"])
        if header_row is None:
            continue

        header = df.iloc[header_row]
        city1_col = _find_col(header, "CITY", "1")
        city2_col = _find_col(header, "CITY", "2")
        pax_to_col = _find_col(header, "PASSENGER", "TO")
        pax_from_col = _find_col(header, "PASSENGER", "FROM")
        freight_to_col = _find_col(header, "FREIGHT", "TO")
        freight_from_col = _find_col(header, "FREIGHT", "FROM")
        mail_to_col = _find_col(header, "MAIL", "TO")
        mail_from_col = _find_col(header, "MAIL", "FROM")

        required = [city1_col, city2_col, pax_to_col, pax_from_col]
        if any(col is None for col in required):
            continue

        sheet_records = []
        for _, row in df.iloc[header_row + 1 :].iterrows():
            city1 = _clean_key(row[city1_col])
            city2 = _clean_key(row[city2_col])
            if not city1 or not city2 or "TOTAL" in city1:
                continue
            pax_to = _to_number(row[pax_to_col])
            pax_from = _to_number(row[pax_from_col])
            if pax_to is None and pax_from is None:
                continue
            for col, val in [(pax_to_col, pax_to), (pax_from_col, pax_from)]:
                if val is None and _clean_text(row[col]):
                    raise ValueError(f"{path.name} invalid passenger count at row {row.name + 1}")
            pax_to, pax_from = pax_to or 0, pax_from or 0
            sheet_records.append(
                {
                    "Year": year,
                    "Month": month,
                    "City1": city1,
                    "City2": city2,
                    "PaxToCity2": pax_to,
                    "PaxFromCity2": pax_from,
                    "FreightToCity2": _to_number(row[freight_to_col]) if freight_to_col is not None else 0,
                    "FreightFromCity2": _to_number(row[freight_from_col]) if freight_from_col is not None else 0,
                    "MailToCity2": _to_number(row[mail_to_col]) if mail_to_col is not None else 0,
                    "MailFromCity2": _to_number(row[mail_from_col]) if mail_from_col is not None else 0,
                }
            )
        if sheet_records:
            period = f"{year}-{month}"
            if notes is not None:
                notes.extend(scan_source_notes(df, path, sheet, period))
            capture_control(controls, path, df, "city", period, [pax_to_col, pax_from_col])
            records.extend(sheet_records)
            break
    return pd.DataFrame.from_records(records)


def aggregate_domestic_city(source_dir, output_dir):
    return aggregate_family(source_dir, output_dir, "domestic/city")


def _service_type_from_row(row: pd.Series) -> str | None:
    text = " ".join(_clean_key(value) for value in row.tolist())
    if "SERVICE" not in text and "SERVICES" not in text:
        return None
    is_non = "NON" in text
    if "DOMESTIC" in text:
        return "NonScheduledDomestic" if is_non else "ScheduledDomestic"
    if "INTERNATIONAL" in text:
        return "NonScheduledInternational" if is_non else "ScheduledInternational"
    return None


@cache
def cargo_only():
    carriers = yaml.safe_load((ROOT / "mappings.yaml").read_text())["airlines"]
    return {name for name, info in carriers.items() if info.get("cargo_only")}


def parse_domestic_carrier_file(path: Path, notes=None) -> pd.DataFrame:
    year = _source_year_from_filename(path)
    if year is None:
        return pd.DataFrame()
    airline = _normalize_airline(path.stem)
    df = _read_excel(path)
    check_units(df, path)
    if notes is not None:
        notes.extend(scan_source_notes(df, path, 1))

    records = []
    current_type: str | None = None
    for _, row in df.iterrows():
        service_type = _service_type_from_row(row)
        if service_type:
            current_type = service_type
            continue

        month_col = None
        month = None
        for col, value in row.items():
            month = _month_number(value)
            if month:
                month_col = int(col)
                break
        if not month or current_type is None:
            continue

        values = []
        for col in range(month_col + 1, month_col + 17):
            values.append(_to_number(row[col]) if col in row.index else None)
        # A populated freighter filing can leave the passenger block blank.
        if values[3] is None and airline in cargo_only() and (values[7] or 0) > 0:
            if any(values[4:6]):
                raise ValueError(f"{path.name}: passenger activity on cargo-only row")
            values[3] = 0
        if values[3] is None:
            continue

        records.append(
            {
                "Type": current_type,
                "Airline": airline,
                "Year": year,
                "Month": month,
                "Aircraft Number": values[0],
                "Aircraft Hours": values[1],
                "Aircraft Kilometres": values[2],
                "Passenger Number": values[3],
                "Passenger Kilometers": values[4],
                "Seat Kilometers": values[5],
                "Passenger Load Factor": values[6],
                "Freight": values[7],
                "Mail": values[8],
                "Total Cargo": values[9],
                "Passenger Tonne Kilometer": values[10],
                "Mail Tonne Kilometer": values[12],
                "Freight Tonne Kilometer": values[11],
                "Total Tonne Kilometer": values[13],
                "Available Tonne Kilometer": values[14],
                "Weight Load Factor": values[15],
            }
        )
    return pd.DataFrame.from_records(records)


def aggregate_domestic_carrier(source_dir, output_dir):
    return aggregate_family(source_dir, output_dir, "domestic/carrier")


def _international_meta(path: Path) -> tuple[int, int, str] | None:
    match = re.search(r"(\d{2})Q([1-4])_([1-4])", path.stem, flags=re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), match.group(3)


def _split_combined_pdf_city(text: str) -> tuple[str, str]:
    """Split a collapsed ``City1City2`` PDF token using known Indian endpoints."""
    city = _clean_key(text)
    compact = city.replace(" ", "")
    for label in _airport_source_labels():
        label_compact = label.replace(" ", "")
        if len(label_compact) < 3:
            continue
        if not compact.endswith(label_compact) or len(compact) <= len(label_compact):
            continue

        left_len = len(compact) - len(label_compact)
        kept: list[str] = []
        seen = 0
        for char in city:
            if char != " ":
                seen += 1
            if seen <= left_len:
                kept.append(char)
        city1 = _clean_key("".join(kept))
        if city1:
            return city1, label
    return city, ""


def _iter_pdf_text_lines(path: Path):
    """Yield positioned text lines from a text-based DGCA PDF."""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LAParams, LTTextLineHorizontal

    def visit(obj):
        if isinstance(obj, LTTextLineHorizontal):
            text = _clean_text(obj.get_text())
            if text:
                yield obj.bbox, text
            return
        if hasattr(obj, "__iter__"):
            for child in obj:
                yield from visit(child)

    laparams = LAParams(char_margin=1.0, word_margin=0.1, line_margin=0.2, boxes_flow=None)
    for page_number, page in enumerate(extract_pages(path, laparams=laparams), start=1):
        for bbox, text in visit(page):
            x0, y0, x1, _ = bbox
            yield page_number, round(float(y0), 1), float(x0), float(x1), text


def _parse_international_table4_pdf(path: Path) -> pd.DataFrame:
    meta = _international_meta(path)
    if not meta or meta[2] != "4":
        return pd.DataFrame(columns=INTERNATIONAL_COLUMNS["4"])
    year, quarter, _ = meta

    records = []
    by_page: dict[int, list[tuple[float, float, float, str]]] = {}
    for page_number, y0, x0, x1, text in _iter_pdf_text_lines(path):
        by_page.setdefault(page_number, []).append((y0, x0, x1, text))

    rows: list[list[tuple[float, float, str]]] = []
    for _, lines in sorted(by_page.items()):
        for y0, x0, x1, text in sorted(lines, key=lambda item: -item[0]):
            if rows and abs(rows[-1][0][0] - y0) <= 1.2:
                rows[-1].append((y0, x0, x1, text))
            else:
                rows.append([(y0, x0, x1, text)])

    for row in rows:
        row_tokens = [(x0, x1, text) for _, x0, x1, text in row]
        tokens = sorted(row_tokens, key=lambda item: item[0])
        first = next(
            (
                token
                for token in tokens
                if token[0] < 140 and re.match(r"^\d{1,4}\s+", token[2])
            ),
            None,
        )
        if first is None:
            continue

        match = re.match(r"^(\d{1,4})\s+(.+)$", first[2])
        if not match:
            continue

        city1 = _clean_key(match.group(2))
        city2_parts: list[str] = []
        values = [0.0, 0.0, 0.0, 0.0]
        for x0, x1, text in tokens:
            if (x0, x1, text) == first:
                continue
            if re.fullmatch(r"-|[\d,]+(?:\.\d+)?", text):
                center = (x0 + x1) / 2
                if center < 300:
                    value_idx = 0
                elif center < 360:
                    value_idx = 1
                elif center < 410:
                    value_idx = 2
                else:
                    value_idx = 3
                values[value_idx] = _to_source_number(text)
            elif 125 <= x0 < 245:
                city2_parts.append(text)

        city2 = _clean_key(" ".join(city2_parts))
        if not city2:
            city1, city2 = _split_combined_pdf_city(city1)
        if not city1 or not city2:
            continue

        records.append(
            {
                "Year": year,
                "Quarter": quarter,
                "City1": city1,
                "City2": city2,
                "PaxToCity2": values[0],
                "PaxFromCity2": values[1],
                "FreightToCity2": values[2],
                "FreightFromCity2": values[3],
            }
        )

    return pd.DataFrame.from_records(records, columns=INTERNATIONAL_COLUMNS["4"])


def _parse_international_table(path: Path, table: str, controls=None) -> pd.DataFrame:
    meta = _international_meta(path)
    if not meta:
        return pd.DataFrame(columns=INTERNATIONAL_COLUMNS[table])
    year, quarter, _ = meta
    df = _read_excel(path)

    columns = {"1": [2, 3], "2": [2, 3, 6, 7, 10, 11], "3": [2, 3], "4": [3, 4]}[table]
    capture_control(controls, path, df, "intl" + table, f"20{year:02}Q{quarter}", columns)
    records = []
    for _, row in df.iterrows():
        if len(row) <= max(columns) or "TOTAL" in _clean_key(row.iloc[0]):
            continue
        if all(_to_number(row.iloc[c]) is None for c in columns):
            continue

        if table == "1" and len(row) >= 6:
            airline = _clean_key(row.iloc[1])
            if not airline or "TOTAL" in airline:
                continue
            records.append(
                {
                    "Year": year,
                    "Quarter": quarter,
                    "Airline": airline,
                    "PaxToIndia": _to_number(row.iloc[2]),
                    "PaxFromIndia": _to_number(row.iloc[3]),
                    "FreightToIndia": _to_number(row.iloc[4]),
                    "FreightFromIndia": _to_number(row.iloc[5]),
                }
            )
        elif table == "2" and len(row) >= 14:
            airline = _clean_key(row.iloc[1])
            if not airline or "TOTAL" in airline:
                continue
            records.append(
                {
                    "Year": year,
                    "Quarter": quarter,
                    "Airline": airline,
                    "PaxToIndiaM1": _to_number(row.iloc[2]),
                    "PaxFromIndiaM1": _to_number(row.iloc[3]),
                    "FreightToIndiaM1": _to_number(row.iloc[4]),
                    "FreightFromIndiaM1": _to_number(row.iloc[5]),
                    "PaxToIndiaM2": _to_number(row.iloc[6]),
                    "PaxFromIndiaM2": _to_number(row.iloc[7]),
                    "FreightToIndiaM2": _to_number(row.iloc[8]),
                    "FreightFromIndiaM2": _to_number(row.iloc[9]),
                    "PaxToIndiaM3": _to_number(row.iloc[10]),
                    "PaxFromIndiaM3": _to_number(row.iloc[11]),
                    "FreightToIndiaM3": _to_number(row.iloc[12]),
                    "FreightFromIndiaM3": _to_number(row.iloc[13]),
                }
            )
        elif table == "3" and len(row) >= 6:
            country = _clean_key(row.iloc[1])
            if not country or "TOTAL" in country:
                continue
            records.append(
                {
                    "Year": year,
                    "Quarter": quarter,
                    "Country": country,
                    "PaxToIndia": _to_number(row.iloc[2]),
                    "PaxFromIndia": _to_number(row.iloc[3]),
                    "FreightToIndia": _to_number(row.iloc[4]),
                    "FreightFromIndia": _to_number(row.iloc[5]),
                }
            )
        elif table == "4" and len(row) >= 7:
            city1 = _clean_key(row.iloc[1])
            city2 = _clean_key(row.iloc[2])
            if not city1 or not city2 or "TOTAL" in city1:
                continue
            records.append(
                {
                    "Year": year,
                    "Quarter": quarter,
                    "City1": city1,
                    "City2": city2,
                    "PaxToCity2": _to_number(row.iloc[3]),
                    "PaxFromCity2": _to_number(row.iloc[4]),
                    "FreightToCity2": _to_number(row.iloc[5]),
                    "FreightFromCity2": _to_number(row.iloc[6]),
                }
            )
    return pd.DataFrame.from_records(records, columns=INTERNATIONAL_COLUMNS[table])


DOMESTIC_CITY_COLUMNS = [
    "Year",
    "Month",
    "City1",
    "City2",
    "PaxToCity2",
    "PaxFromCity2",
    "FreightToCity2",
    "FreightFromCity2",
    "MailToCity2",
    "MailFromCity2",
]
INTERNATIONAL_FILES = {"1": "carrier_quarterly", "2": "carrier", "3": "country", "4": "city"}


def aggregate_family(source_dir, output_dir, family, audit=None):
    """Replace whole sources. Reuse a snapshot only when its reporting unit is absent."""
    output = output_dir / (family + ".csv")
    output.parent.mkdir(parents=True, exist_ok=True)
    domestic = family.startswith("domestic/")
    city = family.endswith("/city")
    paths = _excel_files(source_dir)
    if domestic:
        paths = [p for p in paths if ("CITYPAIR" in p.name.upper()) == city]
        columns = DOMESTIC_CITY_COLUMNS if city else DOMESTIC_CARRIER_COLUMNS
    else:
        table = next(k for k, v in INTERNATIONAL_FILES.items() if family == "international/" + v)
        columns = INTERNATIONAL_COLUMNS[table]
        paths = [p for p in paths if p.stem.upper().endswith("_" + table)]
        if city:
            present = {source_key(p) for p in paths}
            paths += [
                p
                for p in _pdf_files(source_dir)
                if p.stem.upper().endswith("_4") and source_key(p) not in present
            ]
    selected, _, _ = select_sources(paths)
    frames = []
    empty_keys = set()
    notes, controls = (audit["notes"], audit["controls"]) if audit else (None, None)
    for path in selected:
        if domestic:
            frame = (
                parse_domestic_city_file(path, notes, controls)
                if city
                else parse_domestic_carrier_file(path, notes)
            )
        elif path.suffix.lower() == ".pdf":
            frame = _parse_international_table4_pdf(path)
        else:
            frame = _parse_international_table(path, table, controls)
        if audit:
            audit["hashes"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        if not frame.empty:
            frames.append(frame.assign(Source=path.name))
        else:
            empty_keys.add(source_key(path))
    if audit and output.exists():
        old = pd.read_csv(
            output,
            dtype={"Month": str},
            keep_default_na=False,
            low_memory=False,
            float_precision="round_trip",
        )
        keys = {source_key(p) for p in selected}
        for name, data in old.groupby("Source"):
            if source_key(Path(name)) in empty_keys:
                raise ValueError(f"Previously populated source now parses empty: {name}")
            if source_key(Path(name)) not in keys:
                frames.append(data)
    combined = (
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=[*columns, "Source"])
    )
    for column in columns:
        if column not in {"City1", "City2", "Airline", "Type", "Country", "Month", "Year", "Quarter"}:
            combined[column] = combined[column].replace("", None).astype(float)
    combined = combined[[*columns, "Source"]].sort_values(
        [
            c
            for c in [
                "Type",
                "Airline",
                "Country",
                "City1",
                "City2",
                "Year",
                "Month",
                "Quarter",
                "Source",
            ]
            if c in combined
        ],
        kind="stable",
    )
    combined.to_csv(
        output, index=False, float_format=lambda x: str(int(x)) if x.is_integer() else repr(float(x))
    )
    print(f"  Saved: {_display_path(output)} ({len(combined):,} rows)", flush=True)
    return combined


def aggregate_international(source_dir, output_dir, audit=None):
    return {
        name: aggregate_family(source_dir, output_dir, "international/" + name, audit)
        for name in INTERNATIONAL_FILES.values()
    }


def aggregate_all():
    out = AGGREGATED_DIR
    register = out / "sources.json"
    audit = dict(
        notes=[],
        controls=[],
        hashes={},
        stale={},
        old_hashes=json.loads(register.read_text())["hashes"] if register.exists() else {},
    )
    for name in ("city", "carrier"):
        aggregate_family(DGCA_RAW_DIR / "xlsx/domestic", out, "domestic/" + name, audit)
    aggregate_international(DGCA_RAW_DIR / "xlsx/international", out, audit)
    # Some workbooks supply only a filing note or control. Track missing
    # sources by reporting unit, including those without any traffic rows.
    refreshed = {source_key(Path(name)) for name in audit["hashes"]}
    for name, digest in audit["old_hashes"].items():
        if source_key(Path(name)) not in refreshed:
            audit["stale"][name] = audit["hashes"][name] = digest
    for key, name, columns in [
        ("notes", "domestic/source_notes.csv", ["file", "sheet", "cell", "text", "period"]),
        (
            "controls",
            "control_totals.csv",
            ["dataset", "period", "measure", "value", "file", "row", "sha256"],
        ),
    ]:
        path = out / name
        fresh = pd.DataFrame(audit[key], columns=columns)
        if path.exists() and audit["stale"]:
            old = pd.read_csv(path)
            fresh = pd.concat([fresh, old[old.file.isin(audit["stale"])]])
        fresh.sort_values(["file", "period"]).to_csv(path, index=False)
    register.write_text(
        json.dumps({k: audit[k] for k in ("hashes", "stale")}, sort_keys=True, indent=2) + "\n"
    )


def ingest_aviation_sources(
    *,
    force: bool = False,
    refresh_urls: bool = True,
    aggregate: bool = True,
    timeout_started_at: float | None = None,
) -> None:
    global _TIMEOUT_STARTED_AT
    _TIMEOUT_STARTED_AT = timeout_started_at or time.monotonic()

    print("\n── Official aviation sources ──", flush=True)
    domestic_urls = discover_dgca_domestic_urls(refresh=refresh_urls)
    international_urls = generate_dgca_international_urls()

    print(f"  Downloading DGCA domestic files: {len(domestic_urls):,}", flush=True)
    domestic_stats = download_urls(
        domestic_urls,
        DGCA_RAW_DIR / "xlsx" / "domestic",
        force=force,
    )
    print(f"    {domestic_stats}", flush=True)

    print(f"  Downloading DGCA international candidates: {len(international_urls):,}", flush=True)
    international_stats = download_urls(
        international_urls,
        DGCA_RAW_DIR / "xlsx" / "international",
        force=force,
        quiet_missing=True,
    )
    print(f"    {international_stats}", flush=True)
    download_international_pdf_fallbacks(
        DGCA_RAW_DIR / "xlsx" / "international",
        force=force,
    )

    if aggregate:
        aggregate_all()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="redownload existing files")
    parser.add_argument(
        "--use-cached-urls",
        action="store_true",
        help="reuse cached DGCA domestic URL manifest instead of rediscovering",
    )
    parser.add_argument(
        "--aggregate-only",
        action="store_true",
        help="skip network downloads and rebuild aggregate CSVs from local raw files",
    )
    args = parser.parse_args()

    if args.aggregate_only:
        aggregate_all()
        return

    ingest_aviation_sources(
        force=args.force,
        refresh_urls=not args.use_cached_urls,
    )


if __name__ == "__main__":
    main()
