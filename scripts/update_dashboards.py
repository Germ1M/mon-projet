from __future__ import annotations

import argparse
import difflib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from tb_dashboards.sources import HttpFetcher, SourceError
from tb_dashboards.updater import PublishError, Updater, publish_update


def parse_arguments() -> argparse.Namespace:
    default_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Met à jour les tableaux de bord TB")
    parser.add_argument("--repo-root", type=Path, default=default_root)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--publish", action="store_true")
    return parser.parse_args()


def print_result(result: object, repo_root: Path, show_diff: bool) -> None:
    for status in result.statuses:
        print(f"{status.page}: {status.status} — {status.message}")
    if not show_diff:
        return
    for filename, content in result.changes.items():
        path = repo_root / filename
        previous = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        difference = list(
            difflib.unified_diff(
                previous,
                content.splitlines(),
                fromfile=f"a/{filename}",
                tofile=f"b/{filename}",
                n=1,
            )
        )
        print("\n".join(difference[:300]))
        if len(difference) > 300:
            print(f"Diff tronqué pour {filename} ({len(difference)} lignes)")


def main() -> int:
    arguments = parse_arguments()
    repo_root = arguments.repo_root.resolve()
    config_path = arguments.config or repo_root / "config" / "dashboards.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    fetcher = HttpFetcher()
    try:
        if arguments.publish:
            result = publish_update(repo_root, config, fetcher, now)
        else:
            result = Updater(repo_root, config, fetcher).build_update(now)
    except (PublishError, SourceError, OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Erreur: {error}", file=sys.stderr)
        return 1
    print_result(result, repo_root, show_diff=not arguments.publish)
    if not result.statuses or result.error_count == len(result.statuses):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
