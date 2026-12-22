"""Shared regexes and helpers used by lint, gate and the LaTeX exporter."""
import hashlib
import re

# [Author et al., 2023] or [A, 2020; B, 2021]
# [Author et al., 2023], [A, 2020; B, 2021] and with a locator: [Author, 2023, p. 5], [Author, 2023, Table 2]
CITE_RE = re.compile(r"\[([^\[\]]*?[A-Za-z][^\[\]]*?,\s*(?:\d{4}[a-z]?|n\.d\.)(?:\s*,\s*[^\[\];]+)?(?:\s*;[^\[\]]+)?)\]")
LOCATOR_RE = re.compile(r"^(.*?,\s*(?:\d{4}[a-z]?|n\.d\.))\s*,\s*(.+)$")
PLACEHOLDER_RE = re.compile(r"\[TODO|TODO:|Target venue|Author Name|Anonymous Author", re.I)


def norm(s):
    """Collapse whitespace."""
    return re.sub(r"\s+", " ", s).strip()


def split_locator(part):
    """'Chhetri et al., 2025, Table 2' -> ('Chhetri et al., 2025', 'Table 2'); no locator -> (part, '')."""
    part = norm(part)
    m = LOCATOR_RE.match(part)
    return (norm(m.group(1)), norm(m.group(2))) if m else (part, "")


LABEL_AS_LOC = re.compile(r"^[A-Z][\w .&'’\-]*?,\s*\d{4}[a-z]?$")


def split_cites(group):
    """'A, 2020; B, 2021, p. 5' -> [('A, 2020', ''), ('B, 2021', 'p. 5')]. A writer who joins two citations with a comma
    ('A, 2020, B et al., 2021') would otherwise get the second citation read as a locator of the first: it becomes its own entry."""
    out = []
    for p in group.split(";"):
        lab, loc = split_locator(p)
        while loc and LABEL_AS_LOC.match(loc):
            out.append((lab, ""))
            lab, loc = split_locator(loc)
        out.append((lab, loc))
    return out


def cite_parts(group):
    """'A, 2020; B, 2021' -> ['[A, 2020]', '[B, 2021]'] (the cite_key format); a locator is dropped."""
    return [f"[{lab}]" for lab, _ in split_cites(group)]


def strip_code(text):
    """Remove fenced code blocks (TikZ, listings)."""
    return re.sub(r"```.*?```", " ", text, flags=re.S)


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def bibkey(first_author, year):
    """BibTeX key 'yao2023' from the first author's last name."""
    name = (first_author or "x").strip()
    last = name.split(",")[0] if "," in name else name.split()[-1]
    return re.sub(r"[^a-z0-9]", "", last.lower()) + str(year or "")


def fix_year(year, arxiv_id):
    """An arXiv id YYMM.nnnn cannot be older than its own submission: if the sheet's year is earlier, use the id's year."""
    m = re.match(r"(\d{2})(0[1-9]|1[0-2])\.\d+", str(arxiv_id or ""))
    return 2000 + int(m.group(1)) if m and isinstance(year, int) and year < 2000 + int(m.group(1)) else year
