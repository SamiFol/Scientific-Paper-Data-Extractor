import pytest
from pipeline import download


def test_parse_list_skips_comments_and_validates():
    text = "# c\n\na.pdf https://x.org/a.pdf   # tail\nb.pdf  https://x.org/b\n"
    assert download.parse_list(text) == [("a.pdf", "https://x.org/a.pdf"), ("b.pdf", "https://x.org/b")]
    with pytest.raises(ValueError):
        download.parse_list("notapdf.txt https://x.org")
    with pytest.raises(ValueError):
        download.parse_list("a.pdf ftp://x.org/a")


def test_run_keeps_only_real_pdfs_and_skips_existing(tmp_path):
    lst = tmp_path / "list.txt"
    lst.write_text("good.pdf https://x/good\nhtml.pdf https://x/html\nboom.pdf https://x/boom\nhave.pdf https://x/have\n")
    dest = tmp_path / "papers"
    dest.mkdir()
    (dest / "have.pdf").write_bytes(b"%PDF-old")

    def fake(url):
        if url.endswith("good"):
            return b"%PDF-1.4 data"
        if url.endswith("html"):
            return b"<html>Making sure you're not a bot</html>"
        raise OSError("timed out")

    res = download.run(lst, dest, pause=0, fetcher=fake)
    assert res["ok"] == ["good.pdf"] and res["skipped"] == ["have.pdf"]
    assert [n for n, _ in res["failed"]] == ["html.pdf", "boom.pdf"]
    assert not (dest / "html.pdf").exists() and (dest / "good.pdf").read_bytes().startswith(b"%PDF")
    assert (dest / "have.pdf").read_bytes() == b"%PDF-old"          # never overwritten


def test_shipped_reading_list_is_valid():
    from pathlib import Path
    items = download.parse_list((Path(__file__).resolve().parent.parent / "papers_pqc.txt").read_text(encoding="utf-8"))
    assert 10 <= len(items) <= 20 and len({n for n, _ in items}) == len(items)