"""Constitution rule 1, enforced: shipped code can only read public data.

Scans ledger/, scripts/, repo root, .github/workflows/, and .github/actions/
(not tests/, which must name the patterns).
"""
import ast
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = [
    (r"\.(post|put|patch|delete)\s*\(", "non-GET HTTP method"),
    (r"\.request\s*\(", "generic request call on any receiver"),
    (r"[\"'](POST|PUT|PATCH|DELETE)[\"']", "non-GET method literal"),
    (r"requests\.request\s*\(", "requests.request generic call"),
    (r"(?i)authorization", "auth header"),
    (r"(?i)kalshi[_-]access", "Kalshi API-key header"),
    (r"(?i)api[_-]?key", "API key"),
    (r"(?i)private[_-]?key", "private key"),
    (r"(?i)bearer", "bearer token"),
    (r"secrets\.", "secret reference"),
    (r"/portfolio", "portfolio endpoint"),
    (r"/orders?\b", "order endpoint"),
]

# Network modules that require ledger/kalshi.py exception
NETWORK_MODULES = {"requests", "urllib", "urllib3", "http", "httpx", "aiohttp", "socket"}


def shipped_files(root: Path) -> list[Path]:
    """Collect all shipped code: ledger/*.py, scripts/*.py, root *.py, .github/workflows, .github/actions.

    Returns only files (not directories).
    """
    files = []
    # ledger/ recursive
    files.extend(sorted(p for p in (root / "ledger").rglob("*.py") if p.is_file()))
    # scripts/ recursive
    if (root / "scripts").exists():
        files.extend(sorted(p for p in (root / "scripts").rglob("*.py") if p.is_file()))
    # root-level *.py
    files.extend(sorted(p for p in root.glob("*.py") if p.is_file()))
    # .github/workflows/ (*.yml and *.yaml)
    if (root / ".github" / "workflows").exists():
        files.extend(sorted(p for p in (root / ".github" / "workflows").glob("*.yml") if p.is_file()))
        files.extend(sorted(p for p in (root / ".github" / "workflows").glob("*.yaml") if p.is_file()))
    # .github/actions/ recursive (all files, not just specific extensions)
    if (root / ".github" / "actions").exists():
        files.extend(sorted(p for p in (root / ".github" / "actions").rglob("*") if p.is_file()))
    return sorted(set(files))  # Deduplicate and sort


def find_violations(paths: list[Path], root: Path) -> list[str]:
    hits = []
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern, why in FORBIDDEN:
            for m in re.finditer(pattern, text):
                hits.append(f"{path.relative_to(root)}: {why}: {m.group(0)!r}")
    return hits


def find_network_imports(paths: list[Path], root: Path) -> list[str]:
    """Find imports of network modules, except in ledger/kalshi.py."""
    hits = []
    for path in paths:
        if path.suffix != ".py":
            continue
        if path.name == "kalshi.py" and path.parent.name == "ledger":
            continue  # ledger/kalshi.py is allowed to import network modules
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    module_name = alias.name.split(".")[0]
                    if module_name in NETWORK_MODULES:
                        hits.append(f"{path.relative_to(root)}: network module import: {module_name!r}")
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    module_name = node.module.split(".")[0]
                    if module_name in NETWORK_MODULES:
                        hits.append(f"{path.relative_to(root)}: network module import: {module_name!r}")
    return hits


def check_session_only_get(source: str) -> list[str]:
    """Check that self._session calls are only .get() or .headers.*."""
    hits = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return hits
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                # Check if func.value is exactly self._session
                if (isinstance(node.func.value, ast.Attribute) and
                    isinstance(node.func.value.value, ast.Name) and
                    node.func.value.value.id == "self" and
                    node.func.value.attr == "_session"):
                    # func is self._session.X
                    if node.func.attr not in {"get"}:
                        hits.append(f"self._session.{node.func.attr}() is not .get()")
    return hits


def test_there_is_shipped_code_to_scan():
    assert any(p.suffix == ".py" for p in shipped_files(ROOT))


def test_shipped_code_has_no_forbidden_patterns():
    hits = find_violations(shipped_files(ROOT), ROOT)
    assert not hits, "\n".join(hits)


def test_shipped_code_has_no_network_imports():
    hits = find_network_imports(shipped_files(ROOT), ROOT)
    assert not hits, "\n".join(hits)


def test_ledger_kalshi_only_calls_session_get():
    kalshi_path = ROOT / "ledger" / "kalshi.py"
    if not kalshi_path.exists():
        return  # File arrives in Task 2; test passes if not present yet
    source = kalshi_path.read_text(encoding="utf-8")
    hits = check_session_only_get(source)
    assert not hits, "\n".join(hits)


def test_runtime_dependencies_are_only_requests():
    """Global constraint: requests is the only runtime dependency, so nothing else can open a
    connection or sign a request. A new runtime dependency needs a deliberate change here."""
    with open(ROOT / "pyproject.toml", "rb") as f:
        project = tomllib.load(f)["project"]
    assert project["dependencies"] == ["requests>=2.31"]


def test_rail_catches_pattern_violations(tmp_path):
    """Plant one violation per FORBIDDEN pattern and verify detection across all scanned locations."""
    (tmp_path / "ledger").mkdir()
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "actions" / "foo").mkdir(parents=True)
    (tmp_path / "scripts").mkdir()

    # Plant violations across multiple file locations
    ledger_file = tmp_path / "ledger" / "bad.py"
    ledger_file.write_text('\n'.join([
        'session.post(url)',
        'x.request("GET", url)',
        '"POST"',
        'requests.request("GET", url)',
        'headers = {"Authorization": "x"}',
        'KALSHI_ACCESS_KEY = "x"',
    ]))

    scripts_file = tmp_path / "scripts" / "bad.py"
    scripts_file.write_text('\n'.join([
        'api_key = "secret"',
        'private_key_value',
        'Bearer token here',
        'secrets.SECRET',
    ]))

    # .github/workflows/*.yml (existing case)
    workflow_yml = tmp_path / ".github" / "workflows" / "bad.yml"
    workflow_yml.write_text('GET("/portfolio/orders")\nurl = "/orders/123"')

    # .github/workflows/*.yaml (new case - YAML variant)
    workflow_yaml = tmp_path / ".github" / "workflows" / "x.yaml"
    workflow_yaml.write_text('api_key = secret')

    # .github/actions/foo/action.yml (new case - nested in subdirectory)
    action_file = tmp_path / ".github" / "actions" / "foo" / "action.yml"
    action_file.write_text('private_key: secret\nBearer token')

    # repo-root *.py (new case - top-level Python file)
    root_file = tmp_path / "bad.py"
    root_file.write_text('requests.request("POST", url)')

    hits = find_violations(shipped_files(tmp_path), tmp_path)
    hit_whys = {line.split(": ")[1] for line in hits}
    hit_paths = {line.split(": ")[0] for line in hits}

    # Verify all FORBIDDEN reasons are found
    expected_whys = {why for _, why in FORBIDDEN}
    assert hit_whys == expected_whys, f"Missing: {expected_whys - hit_whys}, Extra: {hit_whys - expected_whys}"

    # Verify that violations are caught in all required locations
    assert any("workflows" in p and "x.yaml" in p for p in hit_paths), \
        ".github/workflows/x.yaml not found in violations"
    assert any("actions" in p and "action.yml" in p for p in hit_paths), \
        ".github/actions/foo/action.yml not found in violations"
    assert "bad.py" in hit_paths, "root-level bad.py not found in violations"


def test_rail_catches_network_import_violations(tmp_path):
    """Plant network imports and verify detection."""
    (tmp_path / "ledger").mkdir()

    # This should be caught
    bad_file = tmp_path / "ledger" / "other.py"
    bad_file.write_text("from requests import post\n")

    hits = find_network_imports(shipped_files(tmp_path), tmp_path)
    assert len(hits) > 0, "Should catch network import in ledger/other.py"

    # But same import in kalshi.py should NOT be caught
    (tmp_path / "ledger" / "kalshi.py").write_text("from requests import post\n")

    hits = find_network_imports(shipped_files(tmp_path), tmp_path)
    assert not any("kalshi.py" in h for h in hits), "Should NOT catch network import in ledger/kalshi.py"


def test_rail_catches_session_method_violations(tmp_path):
    """Plant session.post() and session.request() and verify detection."""
    source_post = "self._session.post(url)"
    hits_post = check_session_only_get(source_post)
    assert len(hits_post) > 0, "Should catch self._session.post()"

    source_request = 'self._session.request("POST", url)'
    hits_request = check_session_only_get(source_request)
    assert len(hits_request) > 0, "Should catch self._session.request()"

    # These should NOT be caught
    source_get = "self._session.get(url)"
    hits_get = check_session_only_get(source_get)
    assert not hits_get, "Should NOT catch self._session.get()"

    source_headers = "self._session.headers.update({})"
    hits_headers = check_session_only_get(source_headers)
    assert not hits_headers, "Should NOT catch self._session.headers.update()"
