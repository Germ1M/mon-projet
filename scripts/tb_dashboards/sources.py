from __future__ import annotations

import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup, Tag

from .models import Article, BigTide, TideData, TideDay, TideEvent, WeatherData


class SourceError(RuntimeError):
    pass


MONTHS = {
    "janvier": 1,
    "janv": 1,
    "fevrier": 2,
    "février": 2,
    "fevr": 2,
    "févr": 2,
    "mars": 3,
    "avril": 4,
    "avr": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "juil": 7,
    "aout": 8,
    "août": 8,
    "septembre": 9,
    "sept": 9,
    "octobre": 10,
    "oct": 10,
    "novembre": 11,
    "nov": 11,
    "decembre": 12,
    "décembre": 12,
    "dec": 12,
    "déc": 12,
}


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", unescape(value)).strip()


def normalize_search_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.lower())
    return "".join(character for character in normalized if not unicodedata.combining(character))


def keyword_matches(keyword: str, text: str) -> bool:
    normalized_keyword = normalize_search_text(keyword)
    normalized_text = normalize_search_text(text)
    pattern = r"(?<![\w])" + re.escape(normalized_keyword).replace(r"\ ", r"\s+") + r"(?![\w])"
    return re.search(pattern, normalized_text) is not None


def plain_text(fragment: str) -> str:
    return normalize_text(BeautifulSoup(fragment, "html.parser").get_text(" ", strip=True))


def validate_https_url(value: str) -> str:
    url = normalize_text(value)
    if any(ord(character) < 32 for character in url):
        raise SourceError("URL contenant des caractères de contrôle")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise SourceError(f"URL HTTPS invalide: {url}")
    return url


class HttpFetcher:
    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "TB-Dashboards/1.0 (+https://github.com/Germ1M/mon-projet)",
                "Accept": "text/html,application/xhtml+xml,application/rss+xml,application/xml;q=0.9,*/*;q=0.8",
            }
        )
        self.session.max_redirects = 3

    def get(self, url: str) -> bytes:
        validate_https_url(url)
        try:
            response = self.session.get(url, timeout=self.timeout)
        except requests.RequestException as error:
            raise SourceError(f"Échec de lecture de {url}: {error}") from error
        if response.status_code != 200:
            raise SourceError(f"HTTP {response.status_code} pour {url}")
        if not response.content:
            raise SourceError(f"Réponse vide pour {url}")
        validate_https_url(response.url)
        return response.content


def _match(pattern: str, text: str, label: str, flags: int = re.IGNORECASE) -> re.Match[str]:
    match = re.search(pattern, text, flags)
    if not match:
        position = text.lower().find(label.lower())
        start = max(0, position - 200) if position >= 0 else 0
        excerpt = text[start : start + 1200]
        raise SourceError(f"Donnée météo introuvable: {label} ; extrait: {excerpt}")
    return match


def parse_weather(content: bytes, day: date) -> WeatherData:
    soup = BeautifulSoup(content, "html.parser")
    text = normalize_text(soup.get_text(" ", strip=True))
    vigilance_match = re.search(r"Vigilance\s+(ROUGE|ORANGE|JAUNE)\s+en\s+cours", text, re.IGNORECASE)
    vigilance = (
        f"Vigilance {vigilance_match.group(1).upper()} en cours (Météo-France)"
        if vigilance_match
        else "Pas de vigilance signalée (Météo-France)"
    )
    precipitation_match = _match(
        r"Précipitations dans l['’]heure\s+(.+?)(?=\s+\d{1,2}h\d{2}(?:\s|$)|\s+Comparaison aux normales)",
        text,
        "précipitations",
    )
    precipitation = normalize_text(precipitation_match.group(1))
    temperature_match = _match(
        r"Minimale\s*du\s*jour\s*(?:Ecart|Écart)\s*([+-]?\d+)\s*°\s*([+-]?\d+)\s*°\s*"
        r"Maximale\s*du\s*jour\s*(?:Ecart|Écart)\s*([+-]?\d+)\s*°\s*([+-]?\d+)\s*°",
        text,
        "températures",
    )
    sunrise_match = _match(r"Lever du soleil à\s*(\d{1,2}h\d{2})", text, "lever du soleil")
    sunset_match = _match(r"Coucher du soleil à\s*(\d{1,2}h\d{2})", text, "coucher du soleil")
    moon_segment = text[sunrise_match.end() : sunrise_match.end() + 400]
    phase_match = re.search(
        r"Nouvelle\s+Lune|Premier\s+[Qq]uartier|Dernier\s+[Qq]uartier|Pleine\s+[Ll]une|"
        r"Premier\s+Croissant|Dernière\s+Croissante|Gibbeuse\s+\w+",
        moon_segment,
    )
    moon_phase = normalize_text(phase_match.group(0)) if phase_match else "Phase lunaire indisponible"
    moonrise_match = re.search(r"Lever de lune à\s*(\d{1,2}h\d{2})", text, re.IGNORECASE)
    moonset_match = re.search(r"Coucher de lune à\s*(\d{1,2}h\d{2})", text, re.IGNORECASE)
    return WeatherData(
        vigilance=vigilance,
        precipitation=precipitation,
        min_temp=int(temperature_match.group(1)),
        min_delta=int(temperature_match.group(2)),
        max_temp=int(temperature_match.group(3)),
        max_delta=int(temperature_match.group(4)),
        sunrise=sunrise_match.group(1),
        sunset=sunset_match.group(1),
        moon_phase=moon_phase,
        moonrise=moonrise_match.group(1) if moonrise_match else None,
        moonset=moonset_match.group(1) if moonset_match else None,
        day=day,
    )


def _json_payload(content: bytes) -> dict[str, object]:
    try:
        payload = json.loads(content)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise SourceError(f"Réponse JSON invalide: {error}") from error
    if not isinstance(payload, dict):
        raise SourceError("Réponse JSON inattendue")
    return payload


def _daily_value(payload: dict[str, object], key: str, day: date, required: bool = True) -> object:
    daily = payload.get("daily", {})
    times = daily.get("time", []) if isinstance(daily, dict) else []
    values = daily.get(key, []) if isinstance(daily, dict) else []
    try:
        index = times.index(day.isoformat())
        value = values[index]
    except (ValueError, IndexError):
        value = None
    if value is None and required:
        raise SourceError(f"Valeur API absente pour {key} le {day}")
    return value


def _api_time(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise SourceError(f"Horaire API absent pour {label}")
    try:
        return datetime.fromisoformat(value).strftime("%Hh%M")
    except ValueError as error:
        raise SourceError(f"Horaire API invalide pour {label}: {value}") from error


def _moon_phase(value: object) -> str:
    if not isinstance(value, (int, float)):
        return "Phase lunaire indisponible"
    phases = [
        "Nouvelle Lune",
        "Premier Croissant",
        "Premier Quartier",
        "Gibbeuse croissante",
        "Pleine Lune",
        "Gibbeuse décroissante",
        "Dernier Quartier",
        "Dernier Croissant",
    ]
    index = int((float(value) + 0.0625) // 0.125) % len(phases)
    return phases[index]


def parse_weather_api(content: bytes, now: datetime, astronomy_content: bytes | None = None) -> WeatherData:
    payload = _json_payload(content)
    local_now = now.astimezone(ZoneInfo("Europe/Paris"))
    day = local_now.date()
    min_temp = _daily_value(payload, "temperature_2m_min", day)
    max_temp = _daily_value(payload, "temperature_2m_max", day)
    sunrise = _daily_value(payload, "sunrise", day)
    sunset = _daily_value(payload, "sunset", day)
    if not isinstance(min_temp, (int, float)) or not isinstance(max_temp, (int, float)):
        raise SourceError("Températures API invalides")
    hourly = payload.get("hourly", {})
    times = hourly.get("time", []) if isinstance(hourly, dict) else []
    values = hourly.get("precipitation", []) if isinstance(hourly, dict) else []
    target = local_now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    precipitation: object = None
    for time_value, value in zip(times, values):
        if datetime.fromisoformat(time_value) == target:
            precipitation = value
            break
    if not isinstance(precipitation, (int, float)):
        raise SourceError("Précipitation horaire API absente")
    precipitation_text = (
        "Pas de précipitations"
        if float(precipitation) == 0
        else f"{float(precipitation):.1f} mm dans l’heure".replace(".", ",")
    )
    moon_phase = "Phase lunaire indisponible"
    moonrise: str | None = None
    moonset: str | None = None
    if astronomy_content:
        astronomy = _json_payload(astronomy_content)
        moon_phase = _moon_phase(_daily_value(astronomy, "moon_phase", day, required=False))
        moonrise_value = _daily_value(astronomy, "moonrise", day, required=False)
        moonset_value = _daily_value(astronomy, "moonset", day, required=False)
        moonrise = _api_time(moonrise_value, "lever de lune") if moonrise_value else None
        moonset = _api_time(moonset_value, "coucher de lune") if moonset_value else None
    return WeatherData(
        vigilance="Vigilance : consultez Météo-France (flux officiel non disponible)",
        precipitation=precipitation_text,
        min_temp=round(min_temp),
        min_delta=None,
        max_temp=round(max_temp),
        max_delta=None,
        sunrise=_api_time(sunrise, "lever du soleil"),
        sunset=_api_time(sunset, "coucher du soleil"),
        moon_phase=moon_phase,
        moonrise=moonrise,
        moonset=moonset,
        day=day,
    )


def parse_french_date(value: str, today: date) -> date:
    normalized = normalize_text(value).lower().replace("1er", "1")
    match = re.search(r"(\d{1,2})\s+([a-zà-ÿ]+)\.?(?:\s+(\d{4}))?", normalized)
    if not match:
        raise SourceError(f"Date française invalide: {value}")
    day_number = int(match.group(1))
    month_name = match.group(2)
    if month_name not in MONTHS:
        raise SourceError(f"Mois inconnu: {month_name}")
    month = MONTHS[month_name]
    explicit_year = match.group(3)
    year = int(explicit_year) if explicit_year else today.year
    candidate = date(year, month, day_number)
    if not explicit_year:
        while candidate < today - timedelta(days=1):
            year += 1
            candidate = date(year, month, day_number)
        while candidate > today + timedelta(days=366):
            year -= 1
            candidate = date(year, month, day_number)
    return candidate


def _tide_events(text: str) -> list[TideEvent]:
    pattern = re.compile(
        r"(?P<time>\d{2}:\d{2})\s*(?P<kind>Marée\s+(?:basse|haute))\s*·\s*"
        r"(?P<height>\d+(?:[,.]\d+)?)\s*m\b(?P<tail>.*?)(?=\d{2}:\d{2}\s*Marée|$)",
        re.IGNORECASE,
    )
    events: list[TideEvent] = []
    for match in pattern.finditer(text):
        coefficient_match = re.search(r"coef\.\s*(\d+)", match.group("tail"), re.IGNORECASE)
        kind = "BM" if "basse" in match.group("kind").lower() else "PM"
        events.append(
            TideEvent(
                time=match.group("time"),
                kind=kind,
                height=float(match.group("height").replace(",", ".")),
                coefficient=int(coefficient_match.group(1)) if coefficient_match else None,
            )
        )
    return events


def _next_big_tide(text: str, today: date) -> BigTide | None:
    pattern = re.compile(
        r"du\s+(\d{1,2})\s+([a-zà-ÿ]+)\.?\s+au\s+(\d{1,2})\s+([a-zà-ÿ]+)\.?\s+"
        r"(\d{4})\s+coef\.\s*(\d+)",
        re.IGNORECASE,
    )
    candidates: list[BigTide] = []
    for match in pattern.finditer(text):
        year = int(match.group(5))
        start = parse_french_date(f"{match.group(1)} {match.group(2)} {year}", today)
        end = parse_french_date(f"{match.group(3)} {match.group(4)} {year}", today)
        coefficient = int(match.group(6))
        if end >= today and coefficient >= 100:
            candidates.append(BigTide(start=start, end=end, coefficient=coefficient))
    return min(candidates, key=lambda item: item.start) if candidates else None


def parse_tides(content: bytes, today: date) -> TideData:
    soup = BeautifulSoup(content, "html.parser")
    days: dict[date, dict[tuple[str, str, float], TideEvent]] = {}
    day_texts: dict[date, str] = {}
    headings = soup.find_all(re.compile(r"^h[1-6]$"))
    for heading in headings:
        try:
            day = parse_french_date(heading.get_text(" ", strip=True), today)
        except (SourceError, ValueError):
            continue
        if day < today or day > today + timedelta(days=6):
            continue
        parts: list[str] = []
        for sibling in heading.next_siblings:
            if isinstance(sibling, Tag) and re.match(r"^h[1-6]$", sibling.name or ""):
                break
            if isinstance(sibling, Tag):
                parts.append(sibling.get_text(" ", strip=True))
            elif isinstance(sibling, str):
                parts.append(sibling)
        if not parts and heading.parent is not None:
            parts.append(heading.parent.get_text(" ", strip=True))
        text = normalize_text(" ".join(parts))
        day_texts[day] = text
        events = _tide_events(text)
        day_events = days.setdefault(day, {})
        for event in events:
            key = (event.time, event.kind, event.height)
            day_events[key] = event
    selected = [days[day] for day in sorted(days) if today <= day <= today + timedelta(days=6)]
    if len(selected) != 7:
        raise SourceError(f"Sept jours de marées requis, {len(selected)} trouvés")
    tide_days: list[TideDay] = []
    for day, event_map in zip(sorted(days), selected):
        events = tuple(sorted(event_map.values(), key=lambda event: event.time))
        if not events or not any(event.coefficient is not None for event in events):
            event_details = [(event.time, event.kind, event.height, event.coefficient) for event in events]
            excerpt = day_texts.get(day, "")[:1200]
            raise SourceError(
                f"Marées ou coefficients incomplets pour {day} ; événements: {event_details} ; extrait: {excerpt}"
            )
        tide_days.append(TideDay(day=day, events=events))
    full_text = normalize_text(soup.get_text(" ", strip=True))
    return TideData(days=tuple(tide_days), next_big_tide=_next_big_tide(full_text, today))


def parse_tide_extrema(content: bytes, today: date) -> TideData:
    payload = _json_payload(content)
    if payload.get("site_id") != "brest":
        raise SourceError("La réponse de marée ne concerne pas Brest")
    days: list[TideDay] = []
    for entry in payload.get("data", []):
        try:
            day = date.fromisoformat(str(entry["date"]))
        except (KeyError, ValueError) as error:
            raise SourceError("Date de marée API invalide") from error
        if day < today or day > today + timedelta(days=6):
            continue
        events: list[TideEvent] = []
        for item in entry.get("extrema", []):
            kind = str(item.get("type", ""))
            time_value = str(item.get("time", ""))
            if kind not in {"PM", "BM"} or not re.match(r"^\d{2}:\d{2}$", time_value):
                raise SourceError(f"Extremum de marée invalide pour {day}")
            try:
                height = float(item["height"])
            except (KeyError, TypeError, ValueError) as error:
                raise SourceError(f"Hauteur de marée invalide pour {day}") from error
            coefficient = item.get("coef")
            if not 0 <= height <= 20 or coefficient is not None and not 20 <= int(coefficient) <= 120:
                raise SourceError(f"Valeur de marée hors limites pour {day}")
            events.append(
                TideEvent(
                    time=time_value,
                    kind=kind,
                    height=height,
                    coefficient=int(coefficient) if coefficient is not None else None,
                )
            )
        events.sort(key=lambda event: event.time)
        if not events or not any(event.coefficient is not None for event in events):
            raise SourceError(f"Marées ou coefficients API incomplets pour {day}")
        days.append(TideDay(day=day, events=tuple(events)))
    days.sort(key=lambda item: item.day)
    if len(days) != 7 or days[0].day != today or days[-1].day != today + timedelta(days=6):
        raise SourceError(f"Sept jours de marées API requis, {len(days)} trouvés")
    return TideData(days=tuple(days), next_big_tide=None)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(item: ET.Element, names: set[str]) -> str:
    for child in item.iter():
        if child is item:
            continue
        if _local_name(child.tag) in names and child.text:
            return normalize_text(child.text)
    return ""


def _child_element(item: ET.Element, names: set[str]) -> ET.Element | None:
    for child in item.iter():
        if child is not item and _local_name(child.tag) in names:
            return child
    return None


def _parse_datetime(value: str) -> datetime:
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _summary(fragment: str) -> str:
    text = plain_text(fragment)
    sentences = re.split(r"(?<=[.!?])\s+", text)
    summary = normalize_text(" ".join(sentences[:2]))
    if len(summary) > 500:
        summary = summary[:497].rsplit(" ", 1)[0] + "…"
    return summary


def parse_feed(content: bytes, source: dict[str, object], now: datetime) -> list[Article]:
    try:
        root = ET.fromstring(content)
    except ET.ParseError as error:
        raise SourceError(f"Flux XML invalide: {error}") from error
    items = root.findall(".//item")
    items.extend(root.findall(".//{http://www.w3.org/2005/Atom}entry"))
    articles: list[Article] = []
    for item in items:
        title = _child_text(item, {"title"})
        link_element = _child_element(item, {"link"})
        link = ""
        if link_element is not None:
            link = normalize_text(link_element.text or link_element.attrib.get("href", ""))
        if not link:
            link = _child_text(item, {"guid", "id"})
        fragment = _child_text(item, {"encoded", "description", "summary", "content"})
        published_text = _child_text(item, {"pubdate", "published", "updated", "date"})
        try:
            url = validate_https_url(link)
            published = _parse_datetime(published_text)
        except (SourceError, TypeError, ValueError):
            continue
        if urlsplit(url).hostname == "news.google.com":
            continue
        if published < now - timedelta(days=7) or published > now + timedelta(days=1):
            continue
        summary = _summary(fragment)
        if not title or not summary:
            continue
        articles.append(
            Article(
                title=title,
                url=url,
                source=str(source.get("source", "Source RSS")),
                published=published,
                summary=summary,
                score=int(round(float(source.get("weight", 1.0)) * 10)),
            )
        )
    if not articles:
        raise SourceError("Aucun article RSS valide et récent")
    return articles


def canonical_url(url: str) -> str:
    parsed = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parsed.query) if not key.lower().startswith("utm_")]
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit((parsed.scheme, parsed.netloc, path, urlencode(query), ""))


def select_articles(articles: list[Article], config: dict[str, object], now: datetime) -> list[Article]:
    include = [normalize_search_text(str(value)) for value in config.get("include", [])]
    require = [normalize_search_text(str(value)) for value in config.get("require", [])]
    exclude = [normalize_search_text(str(value)) for value in config.get("exclude", [])]
    boosts = {normalize_search_text(str(key)): int(value) for key, value in config.get("boosts", {}).items()}
    categories = config.get("categories", [])
    selected: dict[str, Article] = {}
    for article in articles:
        searchable = normalize_search_text(f"{article.title} {article.summary}")
        if include and not any(keyword_matches(keyword, searchable) for keyword in include):
            continue
        if require and not any(keyword_matches(keyword, searchable) for keyword in require):
            continue
        if any(keyword_matches(keyword, searchable) for keyword in exclude):
            continue
        if article.published < now - timedelta(days=7) or article.published > now + timedelta(days=1):
            continue
        score = article.score + sum(value for keyword, value in boosts.items() if keyword_matches(keyword, searchable))
        category = ""
        category_score = 0
        title_searchable = normalize_search_text(article.title)
        summary_searchable = normalize_search_text(article.summary)
        for category_config in categories:
            keywords = [normalize_search_text(str(value)) for value in category_config.get("keywords", [])]
            current_score = sum(3 for keyword in keywords if keyword_matches(keyword, title_searchable))
            current_score += sum(1 for keyword in keywords if keyword_matches(keyword, summary_searchable))
            if current_score > category_score:
                category = str(category_config["name"])
                category_score = current_score
        if category:
            score += 2
        ranked = Article(
            title=article.title,
            url=article.url,
            source=article.source,
            published=article.published,
            summary=article.summary,
            score=score,
            category=category,
        )
        key = canonical_url(article.url)
        if key not in selected or ranked.score > selected[key].score:
            selected[key] = ranked
    ranked_articles = sorted(selected.values(), key=lambda article: (-article.score, -article.published.timestamp()))
    limit = int(config.get("limit", 6))
    minimum = int(config.get("min_items", 3))
    result = ranked_articles[:limit]
    if len(result) < minimum:
        raise SourceError(f"Seulement {len(result)} articles retenus, minimum {minimum}")
    return result
