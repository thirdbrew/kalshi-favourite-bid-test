"""Constitution rule 1, enforced: shipped code can only read public data.

Scans ledger/ and .github/workflows/ (not tests/, which must name the patterns).
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = [
    (r"\.(post|put|patch|delete)\s*\(", "non-GET HTTP method"),
    (r"requests\.request\s*\(", "generic request call"),
    (r"(?i)authorization", "auth header"),
    (r"(?i)kalshi-access", "Kalshi API-key header"),
    (r"/portfolio", "portfolio endpoint"),
    (r"/orders?\b", "order endpoint"),
]


def shipped_files(root: Path) -> list[Path]:
    return [*sorted((root / "ledger").rglob("*.py")), *sorted((root / ".github" / "workflows").glob("*.yml"))]


def find_violations(paths: list[Path], root: Path) -> list[str]:
    hits = []
    for path in paths:
        text = path.read_text()
        for pattern, why in FORBIDDEN:
            for m in re.finditer(pattern, text):
                hits.append(f"{path.relative_to(root)}: {why}: {m.group(0)!r}")
    return hits


def test_there_is_shipped_code_to_scan():
    assert any(p.suffix == ".py" for p in shipped_files(ROOT))


def test_shipped_code_has_no_forbidden_patterns():
    hits = find_violations(shipped_files(ROOT), ROOT)
    assert not hits, "\n".join(hits)


def test_rail_catches_a_planted_violation(tmp_path):
    (tmp_path / "ledger").mkdir()
    bad = tmp_path / "ledger" / "bad.py"
    bad.write_text('session.post(url)\nheaders = {"Authorization": "x"}\nGET("/portfolio/orders")\n')
    hits = find_violations(shipped_files(tmp_path), tmp_path)
    assert len(hits) == 4  # .post(, Authorization, /portfolio, /orders
