from __future__ import annotations

import argparse
import ast
from collections import deque
import fnmatch
import importlib.util
import json
import os
import platform
import shutil
import struct
import sys
import time
from importlib import metadata as md
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


SKIP_NAMES = {
    "__pycache__",
    ".git",
    ".idea",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "tests",
}
SKIP_GLOBS = (
    "*.pyc",
    "*.pyo",
    "*.pyd.pdb",
    "*.pdb",
    "*.lib",
    "*.exp",
)
ROOT_FILE_GLOBS = (
    "python*.dll",
    "python*.exe",
    "vcruntime*.dll",
    "msvcp*.dll",
    "api-ms-win-*.dll",
    "ucrtbase.dll",
    "concrt*.dll",
    "zlib.dll",
    "qt*.conf",
)
STANDARD_LIB_DIRS = ("DLLs", "Lib", "libs")
LIBRARY_DIRS = ("bin",)
LIBRARY_BIN_EXCLUDE_GLOBS = (
    "Qt6*.dll",
    "libclang*.dll",
    "opengl32sw.dll",
    "qmake*.exe",
    "assistant.exe",
    "designer.exe",
    "linguist.exe",
    "lrelease*.exe",
    "lupdate*.exe",
    "qml*.exe",
    "qt*.exe",
)
# ``Library/bin`` in a Conda environment is shared by every package that was
# ever installed there.  Copying it wholesale is by far the largest source of
# dead weight in the desktop runtime (ICU, FFmpeg, Qt/GLSL tooling).  Only the
# DLLs reachable from the Python binaries that actually ship are copied.
LIBRARY_BIN_DYNAMIC_KEEP = (
    # Loaded through ctypes / by name at runtime rather than through the PE
    # import table, so the static dependency scan cannot see them.
    "sqlite3.dll",
    "zlib1.dll",
    "libssl*.dll",
    "libcrypto*.dll",
    "ffi-*.dll",
    "libexpat*.dll",
)
# ``onnxruntime`` declares ``sympy`` (and ``sympy`` pulls ``mpmath``) only for
# its offline shape-inference tools; importing the runtime and running an
# InferenceSession works without them.  Keep them out of the desktop image.
DESKTOP_EXCLUDED_DISTRIBUTIONS = {
    "sympy",
    "mpmath",
}
# ``pywin32`` installs the PythonWin IDE alongside the COM bindings.  The
# desktop runtime only imports ``win32com``/``pythoncom`` (Office conversion),
# so the IDE and the package's own test tree are dead weight.
DISTRIBUTION_PRUNE_DIRS = (
    "Lib/site-packages/pythonwin",
    "Lib/site-packages/Pythonwin",
    "Lib/site-packages/win32/test",
)
# Conda's SciPy metadata omits generated configuration and compiled extension
# files. Preserve the installed module tree for the local embedding runtime.
DISTRIBUTION_RUNTIME_DIRECTORY_FALLBACKS: dict[str, tuple[str, ...]] = {
    "scipy": ("scipy", "scipy.libs"),
}
REQUIRED_IMPORT_ROOTS = {
    # Windows Python does not ship the IANA timezone database. The scheduler
    # and reports use ZoneInfo("Asia/Shanghai") during normal application
    # startup, so tzdata is part of the small default runtime.
    "tzdata",
}
OPTIONAL_IMPORT_ROOTS: set[str] = set()
# The desktop UI and Workbench do not expose the legacy browser-use route/tool.
# Keep its source available for development, but do not ship its large provider
# dependency graph in the default desktop runtime.
DESKTOP_EXCLUDED_IMPORT_ROOTS = {
    "browser_use",
    # EasyOCR is a large optional dependency graph (OpenCV, torchvision, and
    # image processing libraries). The file reader installs it into the
    # user's Python site directory only when OCR is first requested.
    "easyocr",
    # Local semantic retrieval uses the ONNX Runtime adapter.  Keep the
    # development-only PyTorch inference stack out of the packaged runtime.
    "torch",
    "sentence_transformers",
    "transformers",
    "safetensors",
}
IMPORT_DISTRIBUTION_HINTS: dict[str, tuple[str, ...]] = {
    "apscheduler": ("APScheduler",),
    "winpty": ("pywinpty",),
    "PyQt6": ("PyQt6",),
    "PySide6": ("PySide6",),
    "ms_enclave": ("ms-enclave", "ms_enclave"),
}
ENTRY_SCAN_TARGETS = (
    Path("server/desktop_entry.py"),
)
DYNAMIC_SCAN_GLOBS = (
    "server/app/extend_util/source_hub/plugins/*/plugin.py",
)


def _handle_rmtree_error(func, path, exc_info):
    last_error: Exception | None = None
    for attempt in range(8):
        try:
            if os.path.exists(path):
                os.chmod(path, 0o700)
                if os.path.isdir(path) and func is os.rmdir:
                    for child in Path(path).iterdir():
                        if child.is_dir():
                            shutil.rmtree(child, onerror=_handle_rmtree_error)
                        else:
                            os.chmod(child, 0o700)
                            child.unlink()
            func(path)
            return
        except FileNotFoundError:
            return
        except Exception as exc:
            last_error = exc
            time.sleep(0.2 * (attempt + 1))
    if last_error is not None:
        raise last_error
    raise exc_info[1]


def remove_tree_with_retries(target: Path, retries: int = 8, delay_seconds: float = 0.5) -> None:
    last_error: Exception | None = None
    for attempt in range(retries):
        if not target.exists():
            return
        try:
            shutil.rmtree(target, onerror=_handle_rmtree_error)
            return
        except FileNotFoundError:
            return
        except Exception as exc:
            last_error = exc
            if attempt == retries - 1:
                break
            time.sleep(delay_seconds * (attempt + 1))
    if last_error is not None:
        raise last_error


def build_local_name_index(project_root: Path) -> set[str]:
    names: set[str] = {"server"}
    server_root = project_root / "server"
    if not server_root.exists():
        return names

    for file_path in server_root.rglob("*.py"):
        if "scripts" in file_path.parts:
            continue
        if file_path.name == "__init__.py":
            names.add(file_path.parent.name)
            continue
        names.add(file_path.stem)
    return names


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare a trimmed desktop Python runtime.")
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--target-dir", required=True)
    parser.add_argument("--source-python", default=sys.executable)
    parser.add_argument(
        "--analyze-only",
        action="store_true",
        help="Report the reachable dependency closure and estimated unpacked size without copying files.",
    )
    return parser.parse_args()


def should_skip_path(path: Path) -> bool:
    name = path.name.lower()
    if name in SKIP_NAMES:
        return True
    return any(fnmatch.fnmatch(path.name, pattern) for pattern in SKIP_GLOBS)


def copy_file(src: Path, dest: Path) -> None:
    if should_skip_path(src):
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def copy_tree(
    src: Path,
    dest: Path,
    *,
    exclude_names: set[str] | None = None,
    exclude_globs: tuple[str, ...] = (),
) -> None:
    exclude_names = {name.lower() for name in (exclude_names or set())}
    for root, dirs, files in os.walk(src):
        root_path = Path(root)
        dirs[:] = [
            name
            for name in dirs
            if name.lower() not in exclude_names and not should_skip_path(root_path / name)
        ]
        rel_root = root_path.relative_to(src)
        dest_root = dest / rel_root
        dest_root.mkdir(parents=True, exist_ok=True)
        for name in files:
            src_file = root_path / name
            if should_skip_path(src_file):
                continue
            if any(fnmatch.fnmatch(name.lower(), pattern.lower()) for pattern in exclude_globs):
                continue
            copy_file(src_file, dest_root / name)


def _module_name_for_path(project_root: Path, path: Path) -> str:
    relative = path.resolve().relative_to(project_root.resolve())
    parts = list(relative.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _local_module_paths(project_root: Path, module_name: str) -> list[Path]:
    if not module_name or not module_name.startswith("server"):
        return []
    relative = Path(*module_name.split("."))
    candidates = [
        project_root / relative.with_suffix(".py"),
        project_root / relative / "__init__.py",
    ]
    return [path.resolve() for path in candidates if path.is_file()]


def _parent_package_inits(project_root: Path, path: Path) -> list[Path]:
    result: list[Path] = []
    current = path.resolve().parent
    server_root = (project_root / "server").resolve()
    while current == server_root or server_root in current.parents:
        init_path = current / "__init__.py"
        if init_path.is_file():
            result.append(init_path.resolve())
        if current == server_root:
            break
        current = current.parent
    return result


def _absolute_import_from(current_module: str, path: Path, node: ast.ImportFrom) -> str:
    if node.level <= 0:
        return str(node.module or "")
    package = current_module if path.name == "__init__.py" else current_module.rpartition(".")[0]
    parts = [part for part in package.split(".") if part]
    keep = max(0, len(parts) - (node.level - 1))
    base = ".".join(parts[:keep])
    if node.module:
        return f"{base}.{node.module}" if base else str(node.module)
    return base


def _scan_seeds(project_root: Path) -> list[Path]:
    seeds: list[Path] = []
    for relative in ENTRY_SCAN_TARGETS:
        path = (project_root / relative).resolve()
        if path.is_file():
            seeds.append(path)
    for pattern in DYNAMIC_SCAN_GLOBS:
        seeds.extend(path.resolve() for path in project_root.glob(pattern) if path.is_file())
    return sorted(set(seeds))


def collect_scan_files(project_root: Path) -> list[Path]:
    """Return Python files reachable from desktop entries and builtin plugin entries."""
    queue: deque[Path] = deque()
    visited: set[Path] = set()

    def enqueue(path: Path) -> None:
        resolved = path.resolve()
        if resolved not in visited:
            queue.append(resolved)
        for init_path in _parent_package_inits(project_root, resolved):
            if init_path not in visited:
                queue.append(init_path)

    for seed in _scan_seeds(project_root):
        enqueue(seed)

    while queue:
        file_path = queue.popleft()
        if file_path in visited or not file_path.is_file():
            continue
        visited.add(file_path)
        try:
            tree = ast.parse(file_path.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        current_module = _module_name_for_path(project_root, file_path)
        for node in ast.walk(tree):
            module_names: list[str] = []
            if isinstance(node, ast.Import):
                module_names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = _absolute_import_from(current_module, file_path, node)
                if base:
                    module_names.append(base)
                    module_names.extend(
                        f"{base}.{alias.name}"
                        for alias in node.names
                        if alias.name != "*"
                    )
            for module_name in module_names:
                for imported_path in _local_module_paths(project_root, module_name):
                    enqueue(imported_path)
    return sorted(visited)


def collect_import_roots(project_root: Path) -> set[str]:
    imports: set[str] = set()
    for file_path in collect_scan_files(project_root):
        try:
            tree = ast.parse(file_path.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        current_module = _module_name_for_path(project_root, file_path)
        for node in ast.walk(tree):
            module_names: list[str] = []
            if isinstance(node, ast.Import):
                module_names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = _absolute_import_from(current_module, file_path, node)
                if base:
                    module_names.append(base)
            for module_name in module_names:
                root = module_name.split(".")[0]
                if root and root != "server":
                    imports.add(root)
    imports.update(REQUIRED_IMPORT_ROOTS)
    imports.difference_update(DESKTOP_EXCLUDED_IMPORT_ROOTS)
    return imports


def is_local_module(name: str, project_root: Path, local_names: set[str]) -> bool:
    if name in local_names:
        return True
    try:
        spec = importlib.util.find_spec(name)
    except Exception:
        return False
    if spec is None:
        return False

    search_locations = list(spec.submodule_search_locations or [])
    if spec.origin and spec.origin not in {"built-in", "frozen"}:
        search_locations.append(spec.origin)

    for location in search_locations:
        try:
            resolved = Path(location).resolve()
        except Exception:
            continue
        if resolved == project_root or project_root in resolved.parents:
            return True
    return False


def resolve_distribution_match(dist_name: str, module_paths: list[Path]) -> bool:
    try:
        dist = md.distribution(dist_name)
    except Exception:
        return False

    files = dist.files or []
    if not files:
        return False

    candidate_roots: list[Path] = []
    for file in files:
        try:
            candidate = Path(dist.locate_file(file)).resolve()
        except Exception:
            continue
        candidate_roots.append(candidate)

    for module_path in module_paths:
        for candidate in candidate_roots:
            if candidate == module_path or module_path in candidate.parents or candidate in module_path.parents:
                return True
    return False


def resolve_distribution_candidates(
    import_root: str,
    packages_to_distributions: dict[str, list[str]],
) -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()

    for value in (
        *(packages_to_distributions.get(import_root) or []),
        *(packages_to_distributions.get(import_root.lower()) or []),
        *IMPORT_DISTRIBUTION_HINTS.get(import_root, ()),
    ):
        canonical = canonicalize_name(value)
        if canonical in seen:
            continue
        seen.add(canonical)
        candidates.append(value)

    return candidates


def filter_installed_distributions(candidates: list[str]) -> list[str]:
    installed: list[str] = []
    for distribution_name in candidates:
        try:
            md.distribution(distribution_name)
        except Exception:
            continue
        installed.append(distribution_name)
    return installed


def resolve_root_distributions(import_roots: set[str], project_root: Path, local_names: set[str]) -> tuple[set[str], list[str]]:
    packages_to_distributions = md.packages_distributions()
    roots: set[str] = set()
    unresolved: list[str] = []

    for name in sorted(import_roots):
        if name in sys.stdlib_module_names:
            continue
        if is_local_module(name, project_root, local_names):
            continue

        candidates = filter_installed_distributions(
            resolve_distribution_candidates(name, packages_to_distributions)
        )
        if not candidates:
            unresolved.append(name)
            continue

        module_paths: list[Path] = []
        try:
            spec = importlib.util.find_spec(name)
        except Exception:
            spec = None
        if spec is not None:
            if spec.origin and spec.origin not in {"built-in", "frozen"}:
                try:
                    module_paths.append(Path(spec.origin).resolve())
                except Exception:
                    pass
            for location in spec.submodule_search_locations or []:
                try:
                    module_paths.append(Path(location).resolve())
                except Exception:
                    pass

        matched = [dist_name for dist_name in candidates if module_paths and resolve_distribution_match(dist_name, module_paths)]
        roots.update(matched or candidates)

    return roots, unresolved


def evaluate_marker(requirement: Requirement) -> bool:
    if requirement.marker is None:
        return True
    environment = {
        "implementation_name": sys.implementation.name,
        "implementation_version": sys.version.split()[0],
        "os_name": os.name,
        "platform_machine": os.environ.get("PROCESSOR_ARCHITECTURE", "") or platform.machine(),
        "platform_python_implementation": platform.python_implementation(),
        "platform_system": "Windows" if os.name == "nt" else os.name,
        "python_full_version": sys.version.split()[0],
        "python_version": ".".join(map(str, sys.version_info[:2])),
        "sys_platform": sys.platform,
        "extra": "",
    }
    return requirement.marker.evaluate(environment)


def dependency_closure(root_distributions: set[str]) -> set[str]:
    queue = list(root_distributions)
    seen: set[str] = set()

    while queue:
        current = queue.pop()
        canonical = canonicalize_name(current)
        if canonical in seen:
            continue
        seen.add(canonical)
        try:
            distribution = md.distribution(current)
        except Exception:
            continue
        for raw_requirement in distribution.requires or []:
            try:
                requirement = Requirement(raw_requirement)
            except Exception:
                continue
            if not evaluate_marker(requirement):
                continue
            dependency = canonicalize_name(requirement.name)
            if dependency not in seen:
                queue.append(requirement.name)
    return seen


def _pe_import_names(path: Path) -> set[str]:
    """Return the DLL basenames a Windows PE file imports statically."""
    try:
        data = path.read_bytes()
        if data[:2] != b"MZ":
            return set()
        e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]
        if data[e_lfanew : e_lfanew + 4] != b"PE\0\0":
            return set()
        coff = e_lfanew + 4
        num_sections = struct.unpack_from("<H", data, coff + 2)[0]
        opt_size = struct.unpack_from("<H", data, coff + 16)[0]
        opt = coff + 20
        plus = struct.unpack_from("<H", data, opt)[0] == 0x20B
        data_dirs = opt + (112 if plus else 96)
        import_rva, import_size = struct.unpack_from("<II", data, data_dirs + 8)
        if not import_rva:
            return set()
        sections: list[tuple[int, int, int]] = []
        table = opt + opt_size
        for index in range(num_sections):
            base = table + index * 40
            vsize, vaddr, rawsize, rawptr = struct.unpack_from("<IIII", data, base + 8)
            sections.append((vaddr, max(vsize, rawsize), rawptr))

        def translate(rva: int) -> int | None:
            for vaddr, size, rawptr in sections:
                if vaddr <= rva < vaddr + size:
                    return rawptr + (rva - vaddr)
            return None

        offset = translate(import_rva)
        if offset is None:
            return set()
        names: set[str] = set()
        for step in range(0, min(import_size or 4096, 4096), 20):
            entry = offset + step
            if entry + 20 > len(data):
                break
            name_rva = struct.unpack_from("<I", data, entry + 12)[0]
            if not name_rva:
                break
            name_offset = translate(name_rva)
            if name_offset is None:
                continue
            end = data.find(b"\0", name_offset)
            if end > name_offset:
                names.add(data[name_offset:end].decode("ascii", "ignore").lower())
        return names
    except (OSError, struct.error, ValueError):
        return set()


def _binary_files(root: Path) -> list[Path]:
    result: list[Path] = []
    for pattern in ("python*.exe", "python*.dll"):
        result.extend(path for path in root.glob(pattern) if path.is_file())
    for directory in (root / "DLLs", root / "Lib" / "site-packages"):
        if directory.is_dir():
            result.extend(
                path
                for path in directory.rglob("*")
                if path.is_file() and path.suffix.lower() in {".pyd", ".dll"}
            )
    return result


def _distribution_binary_files(source_root: Path, distributions: set[str]) -> list[Path]:
    result: list[Path] = []
    for pattern in ("python*.exe", "python*.dll"):
        result.extend(path for path in source_root.glob(pattern) if path.is_file())
    dll_root = source_root / "DLLs"
    if dll_root.is_dir():
        result.extend(
            path
            for path in dll_root.rglob("*")
            if path.is_file() and path.suffix.lower() in {".pyd", ".dll"}
        )
    for name in distributions:
        try:
            distribution = md.distribution(name)
        except Exception:
            continue
        for file in distribution.files or []:
            try:
                path = Path(distribution.locate_file(file)).resolve()
            except Exception:
                continue
            if path.is_file() and path.suffix.lower() in {".pyd", ".dll"}:
                result.append(path)
    return result


def plan_library_bin(source_root: Path, binaries: list[Path]) -> tuple[dict[str, Path], int]:
    """Resolve the subset of ``Library/bin`` reachable from ``binaries``."""
    bin_dir = source_root / "Library" / "bin"
    if not bin_dir.is_dir():
        return {}, 0
    index: dict[str, Path] = {}
    total_bytes = 0
    for item in bin_dir.iterdir():
        if item.is_file():
            index.setdefault(item.name.lower(), item)
            total_bytes += item.stat().st_size

    kept: dict[str, Path] = {}
    queue = list(binaries)
    seen: set[str] = set()
    while queue:
        path = queue.pop()
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        for name in _pe_import_names(path):
            found = index.get(name)
            if found is None:
                continue
            if name not in kept:
                kept[name] = found
                queue.append(found)

    for pattern in LIBRARY_BIN_DYNAMIC_KEEP:
        for item in bin_dir.glob(pattern):
            if item.is_file():
                kept.setdefault(item.name.lower(), item)

    return kept, total_bytes


def copy_library_bin_dependencies(source_root: Path, target_root: Path) -> dict[str, int | str]:
    """Copy only the ``Library/bin`` DLLs the packaged runtime can load."""
    source_bin = source_root / "Library" / "bin"
    target_bin = target_root / "Library" / "bin"
    if not source_bin.is_dir():
        return {"mode": "absent", "files": 0, "bytes": 0, "skipped_bytes": 0}
    binaries = _binary_files(target_root)
    kept, total_bytes = plan_library_bin(source_root, binaries) if binaries else ({}, 0)
    if not binaries or not kept:
        # Unknown layout: preserve the old, safe behaviour rather than shipping
        # a runtime with a missing DLL.
        copy_tree(
            source_bin,
            target_bin,
            exclude_names=SKIP_NAMES,
            exclude_globs=LIBRARY_BIN_EXCLUDE_GLOBS,
        )
        return {"mode": "fallback", "files": 0, "bytes": 0, "skipped_bytes": 0}

    copied_bytes = 0
    for item in kept.values():
        copy_file(item, target_bin / item.name)
        copied_bytes += item.stat().st_size
    return {
        "mode": "dependency-closure",
        "files": len(kept),
        "bytes": copied_bytes,
        "skipped_bytes": max(0, total_bytes - copied_bytes),
    }


def prune_runtime_tree(target_root: Path) -> dict[str, int]:
    """Drop development-only directories that a distribution's RECORD ships."""
    removed_files = 0
    removed_bytes = 0
    for relative in DISTRIBUTION_PRUNE_DIRS:
        path = target_root / relative
        if not path.is_dir():
            continue
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    removed_bytes += (Path(root) / name).stat().st_size
                    removed_files += 1
                except OSError:
                    pass
        remove_tree_with_retries(path)
    return {"files": removed_files, "bytes": removed_bytes}


def copy_root_runtime(source_root: Path, target_root: Path) -> None:
    target_root.mkdir(parents=True, exist_ok=True)
    for child in source_root.iterdir():
        if child.is_dir():
            continue
        if any(fnmatch.fnmatch(child.name.lower(), pattern.lower()) for pattern in ROOT_FILE_GLOBS):
            copy_file(child, target_root / child.name)

    for directory in STANDARD_LIB_DIRS:
        source_dir = source_root / directory
        if not source_dir.exists():
            continue
        target_dir = target_root / directory
        if directory == "Lib":
            copy_tree(source_dir, target_dir, exclude_names={"site-packages", *SKIP_NAMES})
        else:
            copy_tree(source_dir, target_dir, exclude_names=SKIP_NAMES)

    # ``Library/bin`` is populated later from the dependency closure in
    # ``copy_library_bin_dependencies``; copying it here would ship every
    # Conda-installed native package (ICU, FFmpeg, Qt tooling, ...).


def copy_distribution_files(source_root: Path, target_root: Path, distributions: set[str]) -> list[str]:
    copied: set[Path] = set()
    copied_distributions: list[str] = []

    for distribution_name in sorted(distributions):
        try:
            distribution = md.distribution(distribution_name)
        except Exception:
            continue
        files = distribution.files or []
        if not files:
            continue

        copied_distributions.append(distribution.metadata["Name"] if distribution.metadata.get("Name") else distribution_name)
        for file in files:
            try:
                source_path = Path(distribution.locate_file(file)).resolve()
            except Exception:
                continue
            if source_root not in source_path.parents and source_path != source_root:
                continue
            if source_path in copied or should_skip_path(source_path):
                continue
            relative_path = source_path.relative_to(source_root)
            if any(part.lower() in SKIP_NAMES for part in relative_path.parts):
                continue
            if source_path.is_dir():
                copy_tree(source_path, target_root / relative_path, exclude_names=SKIP_NAMES)
            elif source_path.is_file():
                copy_file(source_path, target_root / relative_path)
            copied.add(source_path)

    return copied_distributions


def copy_distribution_runtime_fallbacks(
    source_root: Path,
    target_root: Path,
    distributions: set[str],
) -> None:
    site_packages = source_root / "Lib" / "site-packages"
    for distribution_name, relative_paths in DISTRIBUTION_RUNTIME_DIRECTORY_FALLBACKS.items():
        if canonicalize_name(distribution_name) not in distributions:
            continue
        for relative_path in relative_paths:
            source_path = site_packages / relative_path
            if source_path.is_dir():
                copy_tree(source_path, target_root / "Lib" / "site-packages" / relative_path, exclude_names=SKIP_NAMES)


def estimate_distribution_bytes(source_root: Path, distributions: set[str]) -> int:
    copied: set[Path] = set()
    total = 0
    for distribution_name in sorted(distributions):
        try:
            distribution = md.distribution(distribution_name)
        except Exception:
            continue
        for file in distribution.files or []:
            try:
                source_path = Path(distribution.locate_file(file)).resolve()
            except Exception:
                continue
            if source_root not in source_path.parents or source_path in copied:
                continue
            if not source_path.is_file() or should_skip_path(source_path):
                continue
            relative_path = source_path.relative_to(source_root)
            if any(part.lower() in SKIP_NAMES for part in relative_path.parts):
                continue
            copied.add(source_path)
            try:
                total += source_path.stat().st_size
            except OSError:
                pass
    return total


def estimate_base_runtime_bytes(source_root: Path, distributions: set[str]) -> int:
    files: set[Path] = set()

    def add_file(path: Path) -> None:
        if path.is_file() and not should_skip_path(path):
            files.add(path.resolve())

    for child in source_root.iterdir():
        if child.is_file() and any(
            fnmatch.fnmatch(child.name.lower(), pattern.lower()) for pattern in ROOT_FILE_GLOBS
        ):
            add_file(child)
    for directory in STANDARD_LIB_DIRS:
        source_dir = source_root / directory
        if not source_dir.is_dir():
            continue
        for path in source_dir.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(source_dir)
            if directory == "Lib" and relative.parts and relative.parts[0].lower() == "site-packages":
                continue
            if any(part.lower() in SKIP_NAMES for part in relative.parts):
                continue
            add_file(path)
    if (source_root / "Library" / "bin").is_dir():
        planned, _ = plan_library_bin(
            source_root,
            _distribution_binary_files(source_root, distributions),
        )
        for path in planned.values():
            add_file(path)
    total = 0
    for path in files:
        try:
            total += path.stat().st_size
        except OSError:
            pass
    return total


def copy_import_fallbacks(
    import_roots: set[str],
    project_root: Path,
    source_root: Path,
    target_root: Path,
    local_names: set[str],
) -> list[str]:
    copied_modules: list[str] = []
    for name in sorted(import_roots):
        if name in sys.stdlib_module_names or is_local_module(name, project_root, local_names):
            continue
        try:
            spec = importlib.util.find_spec(name)
        except Exception:
            continue
        if spec is None:
            continue

        candidates: list[Path] = []
        if spec.origin and spec.origin not in {"built-in", "frozen"}:
            try:
                candidates.append(Path(spec.origin).resolve())
            except Exception:
                pass
        for location in spec.submodule_search_locations or []:
            try:
                candidates.append(Path(location).resolve())
            except Exception:
                pass

        copied_any = False
        for source_path in candidates:
            if source_root not in source_path.parents and source_path != source_root:
                continue
            relative_path = source_path.relative_to(source_root)
            if source_path.is_dir():
                copy_tree(source_path, target_root / relative_path, exclude_names=SKIP_NAMES)
                copied_any = True
            elif source_path.is_file():
                copy_file(source_path, target_root / relative_path)
                copied_any = True
        if copied_any:
            copied_modules.append(name)
    return copied_modules


def write_manifest(
    target_root: Path,
    *,
    source_python: str,
    source_root: Path,
    unresolved_imports: list[str],
    direct_distributions: set[str],
    distributions: set[str],
    copied_distributions: list[str],
    fallback_modules: list[str],
) -> None:
    missing_required_imports = sorted(name for name in unresolved_imports if name in REQUIRED_IMPORT_ROOTS)
    missing_optional_imports = sorted(name for name in unresolved_imports if name in OPTIONAL_IMPORT_ROOTS)
    manifest = {
        "source_python": source_python,
        "source_root": str(source_root),
        "python_version": sys.version.split()[0],
        "required_import_roots": sorted(REQUIRED_IMPORT_ROOTS),
        "optional_import_roots": sorted(OPTIONAL_IMPORT_ROOTS),
        "direct_distributions": sorted(direct_distributions),
        "distributions": sorted(distributions),
        "copied_distributions": copied_distributions,
        "fallback_modules": fallback_modules,
        "unresolved_imports": sorted(unresolved_imports),
        "missing_required_imports": missing_required_imports,
        "missing_optional_imports": missing_optional_imports,
    }
    manifest_path = target_root / ".chaco-python-env.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    args = parse_args()
    project_root = Path(args.project_root).resolve()
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    target_root = Path(args.target_dir).resolve()
    source_python = Path(args.source_python).resolve()
    source_root = source_python.parent.resolve()

    scan_files = collect_scan_files(project_root)
    import_roots = collect_import_roots(project_root)
    local_names = build_local_name_index(project_root)
    root_distributions, unresolved_imports = resolve_root_distributions(import_roots, project_root, local_names)
    distribution_closure = dependency_closure(root_distributions)
    direct_distribution_names = {canonicalize_name(name) for name in root_distributions}
    distribution_closure = {
        name
        for name in distribution_closure
        if canonicalize_name(name) not in DESKTOP_EXCLUDED_DISTRIBUTIONS
        or canonicalize_name(name) in direct_distribution_names
    }

    if args.analyze_only:
        base_bytes = estimate_base_runtime_bytes(source_root, distribution_closure)
        distribution_bytes = estimate_distribution_bytes(source_root, distribution_closure)
        print(
            json.dumps(
                {
                    "scan_file_count": len(scan_files),
                    "import_root_count": len(import_roots),
                    "direct_distribution_count": len(root_distributions),
                    "distribution_count": len(distribution_closure),
                    "unresolved_imports": sorted(unresolved_imports),
                    "excluded_import_roots": sorted(DESKTOP_EXCLUDED_IMPORT_ROOTS),
                    "base_runtime_bytes": base_bytes,
                    "distribution_bytes": distribution_bytes,
                    "estimated_runtime_bytes": base_bytes + distribution_bytes,
                    "estimated_runtime_mib": round((base_bytes + distribution_bytes) / (1024 * 1024), 2),
                    "direct_distributions": sorted(root_distributions),
                    "distributions": sorted(distribution_closure),
                },
                ensure_ascii=False,
            )
        )
        return 0

    if target_root.exists():
        remove_tree_with_retries(target_root)
    target_root.mkdir(parents=True, exist_ok=True)

    copy_root_runtime(source_root, target_root)
    copied_distributions = copy_distribution_files(source_root, target_root, distribution_closure)
    library_bin_stats = copy_library_bin_dependencies(source_root, target_root)
    prune_stats = prune_runtime_tree(target_root)
    copy_distribution_runtime_fallbacks(source_root, target_root, distribution_closure)
    fallback_modules = copy_import_fallbacks(import_roots, project_root, source_root, target_root, local_names)
    write_manifest(
        target_root,
        source_python=str(source_python),
        source_root=source_root,
        unresolved_imports=unresolved_imports,
        direct_distributions=root_distributions,
        distributions=distribution_closure,
        copied_distributions=copied_distributions,
        fallback_modules=fallback_modules,
    )

    print(
        json.dumps(
            {
                "target_dir": str(target_root),
                "source_python": str(source_python),
                "distribution_count": len(distribution_closure),
                "copied_distribution_count": len(copied_distributions),
                "fallback_module_count": len(fallback_modules),
                "unresolved_import_count": len(unresolved_imports),
                "missing_required_import_count": len([name for name in unresolved_imports if name in REQUIRED_IMPORT_ROOTS]),
                "missing_optional_import_count": len([name for name in unresolved_imports if name in OPTIONAL_IMPORT_ROOTS]),
                "excluded_distributions": sorted(DESKTOP_EXCLUDED_DISTRIBUTIONS),
                "library_bin": library_bin_stats,
                "pruned": prune_stats,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
