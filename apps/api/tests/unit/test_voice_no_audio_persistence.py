"""M8 data minimization: the runtime voice pipeline never writes audio to disk.

Static check of every module under ``devasya_api/voice`` except the offline benchmark CLI:
no ``open()`` in a write mode, no ``write_bytes``/``write_text``, no ``tempfile``, no
``soundfile``/``wave`` writes to a path. ``wave.open`` is allowed only on an in-memory
buffer (``io.BytesIO``) to frame PCM for an HTTP request. The database side
(``voice_sessions`` has no audio columns) is covered by
``tests/integration/test_safety_db.py``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import devasya_api.voice

VOICE = Path(devasya_api.voice.__file__).parent
EXCLUDED = {"benchmark.py"}  # offline CLI reading synthetic fixtures, never in the API path
FORBIDDEN_ATTRS = {"write_bytes", "write_text", "NamedTemporaryFile", "mkstemp", "TemporaryFile"}
FORBIDDEN_MODULES = {"tempfile", "soundfile", "shutil"}


def _modules() -> list[Path]:
    return [p for p in VOICE.rglob("*.py") if p.name not in EXCLUDED]


def _write_mode(call: ast.Call) -> bool:
    modes = [a for a in call.args[1:2]] + [k.value for k in call.keywords if k.arg == "mode"]
    return any(
        isinstance(m, ast.Constant) and isinstance(m.value, str) and set(m.value) & set("wax+")
        for m in modes
    )


def test_voice_runtime_modules_do_not_write_files() -> None:
    problems: list[str] = []
    assert _modules()
    for path in _modules():
        tree = ast.parse(path.read_text())
        buffers: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                func = node.value.func
                if isinstance(func, ast.Attribute) and func.attr == "BytesIO":
                    buffers |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import | ast.ImportFrom):
                names = [a.name for a in node.names]
                module = getattr(node, "module", None) or ""
                if {module, *names} & FORBIDDEN_MODULES:
                    problems.append(f"{path.name}: imports {module or names}")
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "open" and _write_mode(node):
                problems.append(f"{path.name}:{node.lineno} open() for writing")
            if isinstance(func, ast.Attribute):
                if func.attr in FORBIDDEN_ATTRS:
                    problems.append(f"{path.name}:{node.lineno} {func.attr}")
                if func.attr == "open" and _write_mode(node):
                    target = node.args[0] if node.args else None
                    if not (isinstance(target, ast.Name) and target.id in buffers):
                        problems.append(f"{path.name}:{node.lineno} .open() for writing")
    assert problems == []
