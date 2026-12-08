"""Script kiểm tra toàn bộ mã nguồn không dùng thư viện/giao thức web (Task 1.5)."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SELF_FILE = Path(__file__).resolve()

FORBIDDEN_MODULES = {
    "http",
    "http.server",
    "http.client",
    "urllib",
    "urllib3",
    "requests",
    "httpx",
    "aiohttp",
    "flask",
    "django",
    "fastapi",
    "bottle",
    "tornado",
    "socketio",
    "websockets",
    "graphql",
    "grpc",
    "xmlrpc",
    "jsonrpc",
    "starlette",
    "uvicorn",
}

FORBIDDEN_URL_RE = re.compile(r"\bhttps?://|\bws://|\bwss://", re.IGNORECASE)


def check_ast_imports(py_path: Path) -> list[str]:
    """Kiểm tra câu lệnh import bằng AST."""
    violations: list[str] = []
    source = py_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if alias.name in FORBIDDEN_MODULES or root in FORBIDDEN_MODULES:
                    violations.append(f"{py_path.relative_to(BASE_DIR)}:{node.lineno} import '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".")[0]
            if mod in FORBIDDEN_MODULES or root in FORBIDDEN_MODULES:
                violations.append(f"{py_path.relative_to(BASE_DIR)}:{node.lineno} from '{mod}' import ...")
    return violations


def check_text_patterns(file_path: Path) -> list[str]:
    """Kiểm tra URL HTTP/WS hoặc gói cấm trong file."""
    violations: list[str] = []
    lines = file_path.read_text(encoding="utf-8").splitlines()
    for idx, line in enumerate(lines, start=1):
        if FORBIDDEN_URL_RE.search(line):
            violations.append(f"{file_path.relative_to(BASE_DIR)}:{idx} phát hiện scheme web: {line.strip()}")
    return violations


def check_requirements(req_path: Path) -> list[str]:
    """Kiểm tra requirements.txt không chứa gói web cấm."""
    violations: list[str] = []
    if not req_path.exists():
        return violations
    for idx, raw in enumerate(req_path.read_text(encoding="utf-8").splitlines(), start=1):
        pkg = re.split(r"[<>=!~;\s#]+", raw.strip().lower())[0]
        if pkg in FORBIDDEN_MODULES:
            violations.append(f"requirements.txt:{idx} gói cấm '{pkg}'")
    return violations


def run_check() -> list[str]:
    """Quét toàn bộ .py và requirements.txt trong dự án."""
    violations: list[str] = []
    for py_path in sorted(BASE_DIR.rglob("*.py")):
        resolved = py_path.resolve()
        if resolved == SELF_FILE:
            continue
        if any(part in {".venv", "venv", "__pycache__", ".git"} for part in py_path.parts):
            continue
        violations.extend(check_ast_imports(py_path))
        violations.extend(check_text_patterns(py_path))

    violations.extend(check_requirements(BASE_DIR / "requirements.txt"))
    return violations


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    violations = run_check()
    if violations:
        print("FAIL: Phát hiện thư viện/giao thức web bị cấm:")
        for v in violations:
            print(" -", v)
        return 1
    print("PASS: không có thư viện/giao thức web")
    return 0


if __name__ == "__main__":
    sys.exit(main())
