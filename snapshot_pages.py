"""
Save the pages behind every AI candidate (kept and rejected), exactly as the engine sees them,
so the page check can be replayed offline as often as we like without paying for another AI run.

Reads data/<city>/picks.json (this run's kept picks) and data/<city>/ai-unverified.json.
Writes <out>/index.json and <out>/pages/<id>.html. Respects robots.txt and bot blocks like the
rest of the engine: a blocked page is recorded as blocked, not worked around.

Run by .github/workflows/snapshot.yml (manual only). The snapshots are uploaded as a workflow
artifact, not committed, so copies of other people's pages aren't published in this repo.
"""

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from common import DATA_DIR, FetchError, fetch, read_json


def main() -> int:
    slug = sys.argv[1] if len(sys.argv) > 1 else "greensboro-nc"
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "snapshots")
    (out / "pages").mkdir(parents=True, exist_ok=True)
    folder = DATA_DIR / slug
    unverified = read_json(folder / "ai-unverified.json", {})
    log = read_json(folder / "ai-research-log.json", {})
    kept = [p for p in read_json(folder / "picks.json", {}).get("picks", [])
            if p.get("job") and p.get("checked") == log.get("date")]
    urls = sorted({c.get("url", "") for c in unverified.get("candidates", []) + kept} - {""})
    index = []
    for url in urls:
        entry = {"url": url, "id": hashlib.sha1(url.encode()).hexdigest()[:16],
                 "fetchedAt": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            final, ctype, text = fetch(url, accept="text/html,*/*")
            (out / "pages" / f"{entry['id']}.html").write_text(text, encoding="utf-8")
            entry.update(status="ok", finalUrl=final, contentType=ctype, bytes=len(text),
                         sha256=hashlib.sha256(text.encode()).hexdigest())
        except FetchError as err:
            entry.update(status="failed", error=str(err)[:200])
        index.append(entry)
        print(f"{entry['status']:7} {url}", flush=True)
    (out / "index.json").write_text(json.dumps(
        {"city": slug, "researchDate": log.get("date"), "pages": index}, indent=1))
    print(f"{sum(e['status'] == 'ok' for e in index)} of {len(index)} pages saved.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
