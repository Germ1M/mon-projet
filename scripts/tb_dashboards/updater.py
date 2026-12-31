from __future__ import annotations

import json
import os
import subprocess
from dataclasses import asdict
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

from .models import Article, PageStatus, UpdateResult
from .render import RenderError, format_timestamp, paris_now, render_news, render_tides, render_weather
from .sources import (
    HttpFetcher,
    SourceError,
    parse_feed,
    parse_tide_extrema,
    parse_tides,
    parse_weather,
    parse_weather_api,
    select_articles,
)


class PublishError(RuntimeError):
    pass


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


def _hash(value: object) -> str:
    return sha256(_canonical(value).encode("utf-8")).hexdigest()


def _article_data(article: Article) -> dict[str, object]:
    return {
        "title": article.title,
        "url": article.url,
        "source": article.source,
        "published": article.published.isoformat(),
        "summary": article.summary,
        "score": article.score,
        "category": article.category,
    }


class Updater:
    def __init__(self, repo_root: Path, config: dict[str, object], fetcher: HttpFetcher) -> None:
        self.repo_root = repo_root
        self.config = config
        self.fetcher = fetcher

    def _news(self, page: str, page_config: dict[str, object], now: datetime) -> tuple[list[Article], list[str]]:
        articles: list[Article] = []
        errors: list[str] = []
        counts: list[str] = []
        for feed in page_config.get("feeds", []):
            try:
                fetched = parse_feed(self.fetcher.get(str(feed["url"])), feed, now)
                articles.extend(fetched)
                counts.append(f"{feed['url']}={len(fetched)} articles")
            except SourceError as error:
                errors.append(str(error))
        try:
            selected = select_articles(articles, page_config, now)
        except SourceError as error:
            errors.append(str(error))
            candidates = "; ".join(
                f"{article.published.isoformat()} {article.title[:120]}" for article in articles[:10]
            )
            details = counts + errors + [f"candidats: {candidates}"]
            raise SourceError(" | ".join(details)) from error
        return selected, errors

    def _weather(self, now: datetime) -> tuple[object, dict[str, str], list[str]]:
        config = self.config["weather"]
        today = paris_now(now).date()
        warnings: list[str] = []
        try:
            content = self.fetcher.get(str(config["api_url"]))
            astronomy_content = None
            if config.get("astronomy_url"):
                try:
                    astronomy_content = self.fetcher.get(str(config["astronomy_url"]))
                except SourceError as error:
                    warnings.append(f"Astronomie: {error}")
            data = parse_weather_api(content, now, astronomy_content)
            source = {
                "label": str(config["api_label"]),
                "url": str(config["api_source_url"]),
            }
            return data, source, warnings
        except SourceError as api_error:
            warnings.append(f"API: {api_error}")
            try:
                data = parse_weather(self.fetcher.get(str(config["url"])), today)
                source = {"label": "Météo-France", "url": str(config["source_url"])}
                return data, source, warnings
            except SourceError as html_error:
                warnings.append(f"HTML: {html_error}")
                raise SourceError(" | ".join(warnings)) from html_error

    def _tides(self, now: datetime) -> tuple[object, dict[str, str], list[str]]:
        config = self.config["tides"]
        today = paris_now(now).date()
        warnings: list[str] = []
        try:
            url = str(config["api_url"]).format(
                **{"from": today.isoformat(), "to": (today + timedelta(days=6)).isoformat()}
            )
            data = parse_tide_extrema(self.fetcher.get(url), today)
            source = {
                "label": str(config["api_label"]),
                "url": str(config["api_source_url"]),
            }
            return data, source, warnings
        except SourceError as api_error:
            warnings.append(f"API: {api_error}")
            try:
                data = parse_tides(self.fetcher.get(str(config["url"])), today)
                source = {
                    "label": "prédictions SHOM via cabaigne.net",
                    "url": str(config["source_url"]),
                }
                return data, source, warnings
            except SourceError as html_error:
                warnings.append(f"HTML: {html_error}")
                raise SourceError(" | ".join(warnings)) from html_error

    def build_update(self, now: datetime) -> UpdateResult:
        result = UpdateResult()
        state_path = self.repo_root / str(self.config.get("state_file", ".tb-dashboards-state.json"))
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
        else:
            state = {"pages": {}}
        new_state = json.loads(json.dumps(state))
        new_state.setdefault("pages", {})
        pages = self.config.get("pages", {})
        for page, raw_config in pages.items():
            page_config = dict(raw_config)
            filename = str(page_config["file"])
            path = self.repo_root / filename
            warnings: list[str] = []
            try:
                if page == "meteo":
                    data, source, warnings = self._weather(now)
                    canonical = {"data": asdict(data), "source": source}
                elif page == "marees":
                    data, source, warnings = self._tides(now)
                    canonical = {"data": asdict(data), "source": source}
                else:
                    data, warnings = self._news(page, page_config, now)
                    canonical = [_article_data(article) for article in data]
                digest = _hash(canonical)
                previous = new_state["pages"].get(page, {})
                if path.exists() and previous.get("hash") == digest:
                    result.statuses.append(PageStatus(page, "unchanged", "Données inchangées"))
                    continue
                shell = path.read_text(encoding="utf-8")
                if page == "meteo":
                    rendered = render_weather(shell, data, now, source["url"], source["label"])
                elif page == "marees":
                    rendered = render_tides(shell, data, now, source["url"], source["label"])
                else:
                    rendered = render_news(shell, data, page, page_config, now)
                changes_key = filename
                result.changes[changes_key] = rendered
                new_state["pages"][page] = {
                    "hash": digest,
                    "updated_at": paris_now(now).isoformat(),
                }
                message = "Page régénérée"
                if warnings:
                    message += " ; " + " | ".join(warnings)
                result.statuses.append(PageStatus(page, "updated", message))
            except (SourceError, RenderError, AttributeError, TypeError, ValueError, KeyError, OSError, json.JSONDecodeError) as error:
                result.statuses.append(PageStatus(page, "error", str(error)))
        if any(status.status == "updated" for status in result.statuses):
            result.changes[str(self.config.get("state_file", ".tb-dashboards-state.json"))] = (
                json.dumps(new_state, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            )
        result.state = new_state
        return result


def apply_changes(repo_root: Path, changes: dict[str, str]) -> None:
    for filename, content in changes.items():
        path = repo_root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def _git(repo_root: Path, arguments: list[str]) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        ["git", "-C", str(repo_root), *arguments],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise PublishError(completed.stderr.strip() or completed.stdout.strip())
    return completed


def publish_update(repo_root: Path, config: dict[str, object], fetcher: HttpFetcher, now: datetime) -> UpdateResult:
    if not os.environ.get("TB_GITHUB_TOKEN"):
        raise PublishError("TB_GITHUB_TOKEN est requis pour publier")
    branch = str(config.get("branch", "master"))
    current_branch = _git(repo_root, ["branch", "--show-current"]).stdout.strip()
    if current_branch != branch:
        raise PublishError(f"La publication doit partir de {branch}, pas de {current_branch}")
    status = _git(repo_root, ["status", "--porcelain", "--untracked-files=no"]).stdout.strip()
    if status:
        raise PublishError(f"Modifications suivies à valider avant publication: {status}")
    _git(repo_root, ["fetch", "origin", branch])
    _git(repo_root, ["merge", "--ff-only", f"origin/{branch}"])
    updater = Updater(repo_root, config, fetcher)
    result = updater.build_update(now)
    if not result.changes:
        return result
    apply_changes(repo_root, result.changes)
    _git(repo_root, ["config", "user.name", "github-actions[bot]"])
    _git(repo_root, ["config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"])
    _git(repo_root, ["add", "--", *result.changes.keys()])
    _git(repo_root, ["diff", "--cached", "--check"])
    message = f"TB : mise à jour automatique du {format_timestamp(now)}"
    _git(repo_root, ["commit", "-m", message])
    _git(repo_root, ["push", "origin", branch])
    return result
