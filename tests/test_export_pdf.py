import subprocess
import pytest
from pipeline import export_pdf as pdf


class R:
    def __init__(self, rc, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def test_silent_tectonic_failure_is_retried_verbosely_and_logged(tmp_path, monkeypatch):
    tex = tmp_path / "paper.tex"
    tex.write_text("\\documentclass{article}\\begin{document}x\\end{document}")
    monkeypatch.setattr(pdf, "find_engine", lambda: "tectonic")
    calls = []

    def fake(cmd, cwd=None, **k):
        calls.append(cmd)
        return R(1) if "--print" not in cmd else R(1, "", "error: paper.tex:7: Undefined control sequence")
    monkeypatch.setattr(pdf.subprocess, "run", fake)
    with pytest.raises(RuntimeError) as e:
        pdf.compile_latex(tex)
    assert "Undefined control sequence" in str(e.value) and "exit code 1" in str(e.value)
    assert "--print" in calls[1] and (tmp_path / "latex_build.log").read_text().count("Undefined") == 1


def test_failure_message_for_non_silent_engine(tmp_path, monkeypatch):
    tex = tmp_path / "paper.tex"
    tex.write_text("x")
    monkeypatch.setattr(pdf, "find_engine", lambda: "pdflatex")
    monkeypatch.setattr(pdf.subprocess, "run", lambda cmd, cwd=None, **k: R(1, "! LaTeX Error: File `foo.sty' not found.\n"))
    with pytest.raises(RuntimeError, match="foo.sty"):
        pdf.compile_latex(tex)


def test_windows_startup_crash_gets_a_clear_hint(tmp_path, monkeypatch):
    tex = tmp_path / "paper.tex"
    tex.write_text("x")
    monkeypatch.setattr(pdf, "find_engine", lambda: "tectonic")
    monkeypatch.setattr(pdf.subprocess, "run", lambda cmd, cwd=None, **k: R(3221225785))
    with pytest.raises(RuntimeError, match="crashed on startup.*0xC0000139"):
        pdf.compile_latex(tex)


def test_blocked_engine_is_skipped_and_the_next_one_is_used(tmp_path, monkeypatch):
    tex = tmp_path / "paper.tex"
    tex.write_text("x")
    monkeypatch.setattr(pdf, "_engines", lambda: ["tectonic", "pdflatex"])
    used = []

    def fake(cmd, cwd=None, **k):
        used.append(cmd[0])
        if cmd[0] == "tectonic":
            raise OSError(4551, "An Application Control policy has blocked this file")
        (tmp_path / "paper.pdf").write_bytes(b"%PDF-1.4")
        return R(0)
    monkeypatch.setattr(pdf.subprocess, "run", fake)
    out = pdf.compile_latex(tex, tmp_path / "out.pdf")
    assert used[0] == "tectonic" and "pdflatex" in used and out.exists()


def test_all_engines_blocked_gives_one_clear_error_and_html_fallback_is_used(tmp_path, monkeypatch):
    tex, md = tmp_path / "paper.tex", tmp_path / "paper_draft.md"
    tex.write_text("x")
    md.write_text("# T")
    monkeypatch.setattr(pdf, "_engines", lambda: ["tectonic"])
    monkeypatch.setattr(pdf, "find_engine", lambda: "tectonic")
    monkeypatch.setattr(pdf.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError(4551, "blocked")))
    with pytest.raises(pdf.EngineUnavailable, match="Overleaf"):
        pdf.run(tex, md, tmp_path / "o.pdf")
    monkeypatch.setattr(pdf, "html_to_pdf", lambda m, p=None: tmp_path / "html.pdf")
    monkeypatch.setattr(pdf, "report_pages", lambda p: None)
    assert pdf.run(tex, md, tmp_path / "o.pdf", allow_fallback=True) == tmp_path / "html.pdf"
