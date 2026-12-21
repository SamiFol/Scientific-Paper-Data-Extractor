"""Download the PDFs of a reading list into papers/.
Usage: python -m pipeline.download papers_pqc.txt     (each line: <file name> <PDF link>; '#' starts a comment)
Files that already exist are skipped. A download is kept only if it really is a PDF."""
import re
import ssl
import sys
import time
import urllib.request
from pathlib import Path

from pipeline import config

AGENT = "Mozilla/5.0 (paper-project reading-list downloader; polite, 1 request per 3 s)"


def parse_list(text):
    """[(file name, url)] from the list file."""
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name, _, url = line.partition(" ")
        url = url.strip()
        if not re.fullmatch(r"[\w.-]+\.pdf", name) or not url.startswith(("http://", "https://", "file://")):
            raise ValueError(f"bad line (expected '<name>.pdf <link>'): {line!r}")
        out.append((name, url))
    return out


def _context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def fetch(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=_context()) as r:
        return r.read()


def run(list_file, dest=None, pause=3.0, fetcher=fetch):
    """Download every missing PDF. Returns {'ok': [...], 'skipped': [...], 'failed': [(name, reason)]}."""
    dest = Path(dest or config.PAPERS_DIR)
    dest.mkdir(parents=True, exist_ok=True)
    result = {"ok": [], "skipped": [], "failed": []}
    items = parse_list(Path(list_file).read_text(encoding="utf-8"))
    for n, (name, url) in enumerate(items, 1):
        target = dest / name
        if target.exists():
            result["skipped"].append(name)
            print(f"[{n}/{len(items)}] {name}: already there")
            continue
        try:
            data = fetcher(url)
            if not data.startswith(b"%PDF"):
                raise ValueError("the link did not return a PDF (a web page or a login/bot check?)")
            target.write_bytes(data)
            result["ok"].append(name)
            print(f"[{n}/{len(items)}] {name}: {len(data) // 1024} KB")
        except Exception as e:                    # keep going: one dead link must not stop the others
            result["failed"].append((name, str(e)[:120]))
            print(f"[{n}/{len(items)}] {name}: FAILED ({str(e)[:120]})")
        time.sleep(pause)
    print(f"done: {len(result['ok'])} downloaded, {len(result['skipped'])} skipped, {len(result['failed'])} failed")
    for name, why in result["failed"]:
        print(f"  open the link in your browser and save it as papers/{name}: {why}")
    return result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    sys.exit(1 if run(sys.argv[1])["failed"] else 0)