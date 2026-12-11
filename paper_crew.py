# paper_crew.py
import os
import re
import subprocess
import asyncio
import hashlib
import diskcache
from pathlib import Path
from crewai import Crew, Process

from agent_researcher import researcher
from agent_strategist import strategist
from agent_writer import writer
from tasks import task_extract, task_plan, task_write

# --- CONFIGURARE CACHE ---
CACHE_DIR = Path(".cache_papers")
cache = diskcache.Cache(str(CACHE_DIR))


def _get_cache_key(input_papers: str, target_conference: str) -> str:
    """Generează o cheie unică (hash) bazată pe input."""
    content = f"{input_papers}||{target_conference}"
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


# --- FUNCȚII EXISTENTE ---
def clean_latex(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```(?:latex|tex)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("\\documentclass")
    if start != -1:
        text = text[start:]
    if "\\begin{document}" in text and "\\end{document}" not in text:
        print("[INFO] Auto-reparare: Modelul a fost tăiat. Adăugăm \\end{document} la final.")
        text += "\n\\end{document}\n"
    return text.strip() + "\n"


def try_compile(tex_file: str) -> None:
    try:
        r = subprocess.run(
            ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", tex_file],
            capture_output=True, text=True, timeout=120
        )
        if r.returncode == 0:
            print("[OK] LaTeX a compilat cu succes -> PDF generat.")
    except FileNotFoundError:
        print("[INFO] pdflatex nu este instalat — sar peste compilare.")
    except subprocess.TimeoutExpired:
        print("[WARN] pdflatex a depășit timeout-ul.")


# --- FUNCȚIA PRINCIPALĂ ASINCRONĂ (CU CACHE) ---
async def run_paper_generation_async(
        input_papers: str,
        target_conference: str,
        output_file: str = "generated_paper.tex"
) -> str:
    # 1. Verificăm dacă avem deja rezultatul în cache
    cache_key = _get_cache_key(input_papers, target_conference)

    if cache_key in cache:
        print(f"\n[CACHE HIT] ✅ Am găsit rezultatul în cache! Economisim ~30.000 tokeni API.")
        latex = cache[cache_key]

        with open(output_file, "w", encoding="utf-8") as f:
            f.write(latex)

        print(f"[SUCCESS] Fișier generat din cache: {output_file} ({len(latex)} caractere)")
        try_compile(output_file)
        return latex

    # 2. Dacă nu e în cache, rulăm pipeline-ul normal
    print(f"\n[CACHE MISS] ❌ Nu există în cache. Pornim fluxul cu agenți separați...")

    academic_crew = Crew(
        agents=[researcher, strategist, writer],
        tasks=[task_extract, task_plan, task_write],
        process=Process.sequential,
        verbose=True
    )

    inputs = {
        'input_papers': input_papers,
        'target_conference': target_conference
    }

    result = await academic_crew.kickoff_async(inputs=inputs)
    raw = result.raw if hasattr(result, "raw") else str(result)
    latex = clean_latex(raw)

    with open(output_file, "w", encoding="utf-8") as f:
        f.write(latex)

    print(f"\n[SUCCESS] Fișier generat: {output_file} ({len(latex)} caractere)")

    if "\\begin{document}" not in latex or "\\end{document}" not in latex:
        print("[WARN] LaTeX-ul generat nu conține \\begin{document}/\\end{document}.")

    # 3. Salvăm rezultatul în cache pentru data viitoare (expiră în 7 zile)
    cache.set(cache_key, latex, expire=7 * 24 * 60 * 60)
    print("[CACHE SAVE] 💾 Rezultatul a fost salvat în cache.")

    try_compile(output_file)
    return latex


# --- WRAPPER SINCRON (pentru CLI) ---
def run_paper_generation(
        input_papers: str,
        target_conference: str,
        output_file: str = "generated_paper.tex"
) -> str:
    return asyncio.run(run_paper_generation_async(input_papers, target_conference, output_file))