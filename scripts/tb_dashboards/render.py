from __future__ import annotations

import re
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from .models import Article, TideData, WeatherData


class RenderError(RuntimeError):
    pass


MONTHS = [
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
]
MONTHS_SHORT = ["jan", "fév", "mar", "avr", "mai", "juin", "juil", "août", "sept", "oct", "nov", "déc"]
WEEKDAYS_SHORT = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]
PARIS = ZoneInfo("Europe/Paris")

PAGE_PRESENTATION = {
    "presse-crypto": {
        "title": "🪙 Presse Crypto · Ethereum & TRON",
        "location": "Brest, Finistère",
        "intro": "Veille des 7 derniers jours : crypto-actifs, blockchain, focus ETH et TRX.",
    },
    "presse-navale": {
        "title": "⚓ Presse Navale · Marine nationale & Brest",
        "location": "Brest, Finistère",
        "intro": "Veille des 7 derniers jours : Marine nationale, industrie navale, rade de Brest.",
    },
    "presse-defense": {
        "title": "🛡️ Presse Défense · Ministère des Armées & industrie",
        "location": "France",
        "intro": "Veille des 7 derniers jours : ministère des Armées, opérations, industrie de défense et enjeux stratégiques.",
    },
}


def paris_now(now: datetime) -> datetime:
    return now.astimezone(PARIS)


def format_timestamp(now: datetime) -> str:
    local = paris_now(now)
    return f"{local.day} {MONTHS[local.month - 1]} {local.year}, {local:%H:%M} (Europe/Paris)"


def format_full_date(value: datetime | object) -> str:
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


def format_article_date(value: datetime) -> str:
    local = paris_now(value)
    return f"{local.day} {MONTHS_SHORT[local.month - 1]}. {local.year}"


def _temperature(value: int, delta: int | None) -> str:
    if delta is None:
        return f"{value} °C (écart indisponible)"
    formatted_delta = f"+{delta}" if delta >= 0 else str(delta)
    return f"{value} °C (écart {formatted_delta} °)"


def replace_main(shell: str, main: str, footer: str) -> str:
    navigation = re.search(r"  <div class=\"nav\">.*?</div>\n", shell, re.DOTALL)
    footer_match = re.search(r"<p class=\"foot\">.*?</p></div></body></html>\s*$", shell, re.DOTALL)
    if not navigation or not footer_match:
        raise RenderError("Structure HTML attendue introuvable")
    return shell[: navigation.end()] + main.strip("\n") + "\n" + footer.strip("\n") + "</div></body></html>\n"


def render_weather(shell: str, data: WeatherData, now: datetime, source_url: str, source_label: str = "Météo-France") -> str:
    moon = data.moon_phase
    if data.moonrise or data.moonset:
        details = []
        if data.moonrise:
            details.append(f"lever {data.moonrise}")
        if data.moonset:
            details.append(f"coucher {data.moonset}")
        moon += " · " + ", ".join(details)
    vigilance_class = "warn" if "ORANGE" in data.vigilance or "ROUGE" in data.vigilance else "meta"
    main = f"""
  <h1>⛅ Brest · Météo</h1><p class="meta">Brest, Finistère · généré le {escape(format_timestamp(now))}</p>
  <div class="card"><span class="{vigilance_class}">{escape(data.vigilance)}</span></div>
  <div class="card"><h2>Journée du {data.day.day} {MONTHS[data.day.month - 1]}</h2>
  <table>
  <tr><th>Minimale du jour</th><td>{_temperature(data.min_temp, data.min_delta)}</td></tr>
  <tr><th>Maximale du jour</th><td>{_temperature(data.max_temp, data.max_delta)}</td></tr>
  <tr><th>Précipitations (heure)</th><td>{escape(data.precipitation)}</td></tr>
  <tr><th>Lever du soleil</th><td>{escape(data.sunrise)}</td></tr>
  <tr><th>Coucher du soleil</th><td>{escape(data.sunset)}</td></tr>
  <tr><th>Lune</th><td>{escape(moon)}</td></tr>
  </table></div>"""
    vigilance_link = ""
    if source_label != "Météo-France":
        vigilance_link = ' ; vigilance : <a href="https://meteofrance.com/previsions-meteo-france/brest/29200">Météo-France</a>'
    footer = f'  <p class="foot">Source : <a href="{escape(source_url, quote=True)}">{escape(source_label)}</a>{vigilance_link}. Prévisions détaillées sur le site source.</p>'
    return replace_main(shell, main, footer)


def _coefficient_text(coefficients: tuple[int, ...]) -> str:
    lowest = min(coefficients)
    highest = max(coefficients)
    return str(lowest) if lowest == highest else f"{lowest}-{highest}"


def _big_tide_text(data: TideData) -> str:
    big_tide = data.next_big_tide
    if not big_tide:
        return ""
    if big_tide.start.month == big_tide.end.month and big_tide.start.year == big_tide.end.year:
        period = f"{big_tide.start.day}-{big_tide.end.day} {MONTHS[big_tide.start.month - 1]} {big_tide.start.year}"
    else:
        period = f"{format_full_date(big_tide.start)} au {format_full_date(big_tide.end)}"
    return f" Prochaines grandes marées : {period} (coef. {big_tide.coefficient})."


def render_tides(shell: str, data: TideData, now: datetime, source_url: str, source_label: str = "prédictions SHOM via cabaigne.net") -> str:
    rows: list[str] = []
    for day in data.days:
        events = " · ".join(
            f'<span class="{event.kind.lower()}">{escape(event.time)} {event.kind} {event.height:.2f} m</span>'
            for event in day.events
        )
        coefficients = day.coefficients
        average = sum(coefficients) / len(coefficients)
        width = max(0, min(100, round(average - 20)))
        day_label = f"{WEEKDAYS_SHORT[day.day.weekday()]} {day.day.day} {MONTHS_SHORT[day.day.month - 1]}"
        rows.append(
            f'<tr><td><b>{escape(day_label)}</b></td><td>{events}</td><td>{_coefficient_text(coefficients)}</td>'
            f'<td><span class="bar"><span class="fill" style="width:{width}%"></span></span></td></tr>'
        )
    current_coefficients = data.days[0].coefficients
    current_average = sum(current_coefficients) / len(current_coefficients)
    if current_average < 55:
        regime = "mortes-eaux"
    elif current_average < 70:
        regime = "marée moyenne"
    else:
        regime = "vives-eaux"
    main = f"""
  <h1>🌊 Brest · Marées</h1><p class="meta">Brest, Finistère · généré le {escape(format_timestamp(now))}</p>
  <p>Marées des 7 prochains jours à Brest (repère marine).</p>
  <table><tr><th>Jour</th><th>Marées</th><th>Coef.</th><th>Amplitude (20→120)</th></tr>{''.join(rows)}</table>
  <p class="meta">Régime actuel : {regime} (coefficient moyen {current_average:.0f}).{_big_tide_text(data)}</p>"""
    license_link = ""
    if "api-maree.fr" in source_url:
        license_link = ' · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>'
    footer = f'  <p class="foot">Source : <a href="{escape(source_url, quote=True)}">{escape(source_label)}</a>{license_link}. Ces données ne conviennent pas à la navigation.</p>'
    return replace_main(shell, main, footer)


def _article_card(article: Article) -> str:
    return (
        f'<div class="card"><h3><a href="{escape(article.url, quote=True)}">{escape(article.title)}</a></h3>'
        f'<p>{escape(article.summary)}</p>'
        f'<p class="src">Source : {escape(article.source)} · {escape(format_article_date(article.published))}</p></div>'
    )


def render_news(
    shell: str,
    articles: list[Article],
    page: str,
    config: dict[str, object],
    now: datetime,
) -> str:
    presentation = PAGE_PRESENTATION[page]
    categories = config.get("categories", [])
    groups: list[tuple[str, list[Article]]] = []
    if categories:
        for category in categories:
            name = str(category["name"])
            matching = [article for article in articles if article.category == name]
            if matching:
                groups.append((name, matching))
        uncategorized = [article for article in articles if not article.category]
        if uncategorized:
            groups.append(("Actualités", uncategorized))
    else:
        groups.append(("", articles))
    content: list[str] = []
    for category, group in groups:
        if category:
            content.append(f"  <h2>{escape(category)}</h2>")
        content.extend(_article_card(article) for article in group)
    sources = list(dict.fromkeys(article.source for article in articles))
    main = f"""
  <h1>{escape(str(presentation['title']))}</h1><p class="meta">{escape(str(presentation['location']))} · généré le {escape(format_timestamp(now))}</p>
  <p>{escape(str(presentation['intro']))}</p>{''.join(content)}"""
    footer = f'  <p class="foot">Sources : {escape(", ".join(sources))}. Collecte RSS le {escape(format_timestamp(now))}.</p>'
    return replace_main(shell, main, footer)
