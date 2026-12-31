from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from tb_dashboards.models import Article, UpdateResult
from tb_dashboards.render import render_news, render_tides, render_weather
from tb_dashboards.sources import (
    SourceError,
    keyword_matches,
    parse_feed,
    parse_tide_extrema,
    parse_tides,
    parse_weather,
    parse_weather_api,
    select_articles,
    validate_https_url,
)
from tb_dashboards.updater import PublishError, Updater, apply_changes, publish_update

NOW = datetime(2026, 12, 31, 16, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 31)
FIXTURES = ROOT / "tests" / "fixtures"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def test_config() -> dict[str, object]:
    config = json.loads((ROOT / "config" / "dashboards.json").read_text(encoding="utf-8"))
    config["weather"]["url"] = "https://sources.test/weather"
    config["weather"]["api_url"] = "https://sources.test/weather-api"
    config["weather"]["astronomy_url"] = "https://sources.test/astronomy"
    config["weather"]["api_label"] = "Open-Meteo test"
    config["tides"]["url"] = "https://sources.test/tides"
    config["tides"]["api_url"] = "https://sources.test/tides-api?from={from}&to={to}"
    for page in ("presse-crypto", "presse-navale", "presse-defense"):
        config["pages"][page]["feeds"] = [
            {
                "url": f"https://sources.test/{page}",
                "source": f"Source {page}",
                "weight": 1.0,
            }
        ]
    return config


class FakeFetcher:
    def __init__(self) -> None:
        self.mapping = {
            "https://sources.test/weather": fixture("weather.html"),
            "https://sources.test/weather-api": fixture("weather-api.json"),
            "https://sources.test/astronomy": fixture("astronomy.json"),
            "https://sources.test/tides": fixture("tides.html"),
            "https://sources.test/tides-api?from=2026-12-31&to=2027-01-06": fixture("tides-api.json"),
            "https://sources.test/presse-crypto": fixture("crypto.xml"),
            "https://sources.test/presse-navale": fixture("naval.xml"),
            "https://sources.test/presse-defense": fixture("defense.xml"),
        }
        self.failures: set[str] = set()

    def get(self, url: str) -> bytes:
        if url in self.failures:
            raise SourceError(f"Panne simulée pour {url}")
        return self.mapping[url]


class SourceTests(unittest.TestCase):
    def test_weather_parser(self) -> None:
        data = parse_weather(fixture("weather.html"), TODAY)
        self.assertEqual(data.vigilance, "Vigilance ORANGE en cours (Météo-France)")
        self.assertEqual(data.precipitation, "Pas de précipitations")
        self.assertEqual((data.min_temp, data.min_delta), (6, 0))
        self.assertEqual((data.max_temp, data.max_delta), (13, 2))
        self.assertEqual((data.sunrise, data.sunset), ("09h10", "17h33"))
        self.assertEqual(data.moon_phase, "Dernier Quartier")
        self.assertEqual((data.moonrise, data.moonset), ("01h49", "12h52"))

    def test_weather_api_parser(self) -> None:
        data = parse_weather_api(fixture("weather-api.json"), NOW, fixture("astronomy.json"))
        self.assertEqual((data.min_temp, data.max_temp), (6, 13))
        self.assertIsNone(data.min_delta)
        self.assertIsNone(data.max_delta)
        self.assertEqual(data.precipitation, "0,2 mm dans l’heure")
        self.assertEqual((data.sunrise, data.sunset), ("09h10", "17h33"))
        self.assertEqual(data.moon_phase, "Dernier Quartier")
        self.assertEqual((data.moonrise, data.moonset), ("01h49", "12h52"))

    def test_tide_api_parser(self) -> None:
        data = parse_tide_extrema(fixture("tides-api.json"), TODAY)
        self.assertEqual(len(data.days), 7)
        self.assertEqual(data.days[0].events[0].height, 2.416)
        self.assertEqual(data.days[0].coefficients, (55, 51))
        self.assertEqual(data.days[-1].day, date(2027, 1, 6))

    def test_weather_parser_rejects_missing_values(self) -> None:
        with self.assertRaises(SourceError):
            parse_weather(b"<html><body>Incomplet</body></html>", TODAY)

    def test_tides_parser(self) -> None:
        data = parse_tides(fixture("tides.html"), TODAY)
        self.assertEqual(len(data.days), 7)
        self.assertEqual(data.days[0].day, TODAY)
        self.assertEqual(len(data.days[0].events), 4)
        self.assertEqual(data.days[0].coefficients, (55, 51))
        self.assertEqual(data.days[-1].day, date(2027, 1, 6))
        self.assertIsNotNone(data.next_big_tide)
        self.assertEqual(data.next_big_tide.start, date(2027, 1, 23))
        self.assertEqual(data.next_big_tide.coefficient, 106)

    def test_tides_parser_requires_seven_days(self) -> None:
        incomplete = fixture("tides.html").split(b"<h4>Vendredi")[0]
        with self.assertRaises(SourceError):
            parse_tides(incomplete, TODAY)

    def test_feed_selection_deduplicates_and_filters(self) -> None:
        source = {"url": "https://sources.test/presse-crypto", "source": "Journal du Coin", "weight": 1.0}
        articles = parse_feed(fixture("crypto.xml"), source, NOW)
        self.assertEqual(len(articles), 5)
        config = test_config()["pages"]["presse-crypto"]
        selected = select_articles(articles, config, NOW)
        self.assertEqual(len(selected), 3)
        self.assertEqual(
            {article.title for article in selected},
            {
                "Ethereum active une mise à jour majeure",
                "TRON accroît sa part d'USDT",
                "Bitcoin et les marchés crypto progressent",
            },
        )
        self.assertEqual(selected[0].score, max(article.score for article in selected))
        self.assertEqual(len({article.url for article in selected}), 3)
        self.assertTrue(all(article.url.startswith("https://") for article in selected))
        self.assertFalse(any("bonus" in article.title.lower() for article in selected))

    def test_short_keywords_match_whole_words(self) -> None:
        self.assertFalse(keyword_matches("eth", "la methode ethique"))
        self.assertTrue(keyword_matches("eth", "ethereum et eth"))
        self.assertTrue(keyword_matches("marine nationale", "la Marine nationale arrive"))

    def test_naval_require_excludes_general_brest_news(self) -> None:
        articles = [
            Article(
                title="Attaque du commissariat de Brest",
                url="https://example.com/commissariat",
                source="France 3",
                published=NOW,
                summary="Une audience est reportée à Brest.",
            ),
            Article(
                title="Brest : la Marine nationale crée une flottille de drones",
                url="https://example.com/flottille",
                source="Zone Militaire",
                published=NOW,
                summary="La Marine nationale installe une flottille de drones à Brest.",
            ),
        ]
        config = test_config()["pages"]["presse-navale"]
        config["min_items"] = 1
        selected = select_articles(articles, config, NOW)
        self.assertEqual(len(selected), 1)
        self.assertIn("Marine nationale", selected[0].title)

    def test_malformed_feed_is_rejected(self) -> None:
        with self.assertRaises(SourceError):
            parse_feed(b"<rss><channel>", {"source": "Test"}, NOW)

    def test_configuration_uses_https_sources(self) -> None:
        config = test_config()
        validate_https_url(config["weather"]["url"])
        validate_https_url(config["weather"]["api_url"])
        validate_https_url(config["weather"]["astronomy_url"])
        validate_https_url(config["tides"]["url"])
        validate_https_url(config["tides"]["api_url"])
        for page in config["pages"].values():
            for feed in page.get("feeds", []):
                validate_https_url(feed["url"])


class RenderTests(unittest.TestCase):
    def test_weather_render_preserves_style_and_escapes_text(self) -> None:
        shell = (ROOT / "meteo.html").read_text(encoding="utf-8")
        data = parse_weather(fixture("weather.html"), TODAY)
        data = replace(data, vigilance="<img src=x onerror=alert(1)>")
        rendered = render_weather(shell, data, NOW, "https://meteofrance.com/previsions-meteo-france/brest/29200")
        self.assertEqual(shell.split("</style>")[0], rendered.split("</style>")[0])
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", rendered)
        self.assertNotIn("<img src=x", rendered)
        self.assertIn('<div class="nav">', rendered)

    def test_tides_render_contains_seven_days_and_big_tide(self) -> None:
        shell = (ROOT / "marees.html").read_text(encoding="utf-8")
        data = parse_tides(fixture("tides.html"), TODAY)
        rendered = render_tides(shell, data, NOW, "https://www.cabaigne.net/france/bretagne/brest/horaire-marees/mois/all/")
        self.assertEqual(rendered.count("<tr><td><b>"), 7)
        self.assertIn("Prochaines grandes marées : 23-25 janvier 2027 (coef. 106)", rendered)
        self.assertIn("ne conviennent pas à la navigation", rendered)

    def test_news_render_escapes_feed_content(self) -> None:
        shell = (ROOT / "presse-crypto.html").read_text(encoding="utf-8")
        source = {"source": "Journal du Coin", "weight": 1.0}
        articles = parse_feed(fixture("crypto.xml"), source, NOW)
        config = test_config()["pages"]["presse-crypto"]
        selected = select_articles(articles, config, NOW)
        selected[0] = replace(selected[0], title="<script>alert(1)</script>")
        rendered = render_news(shell, selected, "presse-crypto", config, NOW)
        self.assertNotIn("<script>alert(1)</script>", rendered)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)
        self.assertIn("Ethereum", rendered)
        self.assertIn("TRON / TRX", rendered)


class UpdaterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.config = test_config()
        for page in self.config["pages"].values():
            filename = page["file"]
            (self.root / filename).write_text((ROOT / filename).read_text(encoding="utf-8"), encoding="utf-8")
        self.fetcher = FakeFetcher()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def updater(self) -> Updater:
        return Updater(self.root, self.config, self.fetcher)

    def test_update_noop_and_isolated_source_failure(self) -> None:
        first = self.updater().build_update(NOW)
        self.assertEqual(first.error_count, 0)
        self.assertEqual(len(first.changes), 6)
        self.assertEqual(sum(status.status == "updated" for status in first.statuses), 5)
        apply_changes(self.root, first.changes)
        second = self.updater().build_update(NOW)
        self.assertEqual(second.changes, {})
        self.assertEqual(sum(status.status == "unchanged" for status in second.statuses), 5)
        self.fetcher.failures.add("https://sources.test/presse-crypto")
        third = self.updater().build_update(NOW)
        self.assertEqual(third.error_count, 1)
        self.assertNotIn("presse-crypto.html", third.changes)
        crypto_status = next(status for status in third.statuses if status.page == "presse-crypto")
        self.assertEqual(crypto_status.status, "error")

    def test_new_article_only_changes_its_page(self) -> None:
        first = self.updater().build_update(NOW)
        apply_changes(self.root, first.changes)
        additional = b'<item><title>TRON bat un nouveau record</title><link>https://journalducoin.com/tron/record-2027/</link><pubDate>Thu, 31 Dec 2026 13:00:00 GMT</pubDate><description>TRON bat un record. Les utilisateurs augmentent.</description></item>'
        self.fetcher.mapping["https://sources.test/presse-crypto"] = fixture("crypto.xml").replace(b"</channel>", additional + b"</channel>")
        second = self.updater().build_update(NOW)
        self.assertEqual(set(second.changes), {"presse-crypto.html", ".tb-dashboards-state.json"})
        self.assertIn("TRON bat un nouveau record", second.changes["presse-crypto.html"])

    def test_render_failure_is_isolated(self) -> None:
        (self.root / "presse-crypto.html").write_text("<html>gabarit cassé</html>", encoding="utf-8")
        result = self.updater().build_update(NOW)
        self.assertEqual(result.error_count, 1)
        self.assertNotIn("presse-crypto.html", result.changes)
        self.assertEqual(sum(status.status == "updated" for status in result.statuses), 4)

    def test_api_sources(self) -> None:
        self.fetcher.failures.update({"https://sources.test/weather", "https://sources.test/tides"})
        result = self.updater().build_update(NOW)
        self.assertEqual(result.error_count, 0)
        self.assertIn("Open-Meteo test", result.changes["meteo.html"])
        self.assertIn("écart indisponible", result.changes["meteo.html"])
        self.assertIn("api-maree.fr", result.changes["marees.html"])
        self.assertIn("coefficients estimés", result.changes["marees.html"])
        self.assertIn("CC BY 4.0", result.changes["marees.html"])

    def test_html_fallbacks(self) -> None:
        self.fetcher.failures.update(
            {
                "https://sources.test/weather-api",
                "https://sources.test/tides-api?from=2026-12-31&to=2027-01-06",
            }
        )
        result = self.updater().build_update(NOW)
        self.assertEqual(result.error_count, 0)
        self.assertIn("Vigilance ORANGE", result.changes["meteo.html"])
        self.assertIn("Météo-France", result.changes["meteo.html"])
        self.assertIn("prédictions SHOM", result.changes["marees.html"])
        self.assertIn("Prochaines grandes marées", result.changes["marees.html"])

    def test_private_markers_are_absent(self) -> None:
        result = self.updater().build_update(NOW)
        for content in result.changes.values():
            self.assertNotIn("TB EMAIL", content)
            self.assertNotIn("4 rue Christophe", content)

    def test_all_sources_failed_produces_no_changes(self) -> None:
        self.fetcher.failures.update(self.fetcher.mapping)
        result = self.updater().build_update(NOW)
        self.assertEqual(result.error_count, 5)
        self.assertEqual(result.changes, {})


class PublishTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.config = test_config()
        self.fetcher = FakeFetcher()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_tracked_modification_blocks_publish_with_status(self) -> None:
        calls: list[list[str]] = []

        def fake_git(repo_root: Path, arguments: list[str]) -> subprocess.CompletedProcess[str]:
            calls.append(arguments)
            if arguments == ["branch", "--show-current"]:
                return subprocess.CompletedProcess(arguments, 0, "master\n", "")
            if arguments[0] == "status":
                return subprocess.CompletedProcess(arguments, 0, " M README.md\n", "")
            raise AssertionError(f"Commande inattendue: {arguments}")

        with patch.dict(os.environ, {"TB_GITHUB_TOKEN": "test-token"}), patch(
            "tb_dashboards.updater._git", side_effect=fake_git
        ):
            with self.assertRaises(PublishError) as context:
                publish_update(self.root, self.config, self.fetcher, NOW)
        self.assertIn("README.md", str(context.exception))
        self.assertIn(["status", "--porcelain", "--untracked-files=no"], calls)

    def test_untracked_tool_files_do_not_block_publish(self) -> None:
        calls: list[list[str]] = []

        def fake_git(repo_root: Path, arguments: list[str]) -> subprocess.CompletedProcess[str]:
            calls.append(arguments)
            if arguments == ["branch", "--show-current"]:
                return subprocess.CompletedProcess(arguments, 0, "master\n", "")
            return subprocess.CompletedProcess(arguments, 0, "", "")

        with patch.dict(os.environ, {"TB_GITHUB_TOKEN": "test-token"}), patch(
            "tb_dashboards.updater._git", side_effect=fake_git
        ), patch("tb_dashboards.updater.Updater.build_update", return_value=UpdateResult()):
            result = publish_update(self.root, self.config, self.fetcher, NOW)
        self.assertEqual(result.changes, {})
        self.assertIn(["status", "--porcelain", "--untracked-files=no"], calls)


class WorkflowTests(unittest.TestCase):
    def test_schedule_and_publication_gate(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "tb-dashboards.yml").read_text(encoding="utf-8")
        self.assertIn('cron: "0 */4 * * *"', workflow)
        self.assertIn("workflow_dispatch", workflow)
        self.assertIn("pull_request", workflow)
        self.assertIn("github.event_name != 'schedule' || vars.TB_PUBLISH_ENABLED == 'true'", workflow)
        self.assertIn("python scripts/update_dashboards.py --publish", workflow)
        self.assertIn("python -m unittest discover -s tests -v", workflow)


if __name__ == "__main__":
    unittest.main()
