"""web/js/bundle.js — the whole module graph in one request.

The site ships as thirty-three ES modules under web/js/.  Every one of them
is a separate request.  On HTTP/1.1 a browser keeps only six connections
open per host, so the modules queue up behind one another and the map cannot
start until the last of them has landed; even over HTTP/2 the thirty-three
requests share one connection with the data files and crowd each other out.
Measured on the live site, thirty-three module requests plus six data files
took 4.5 s together while the same bytes in seven requests took 1.1 s.

So this builder concatenates main.js's static import graph into a single
module.  It is a deliberately small ES-module transform: every file becomes
a function, an import becomes a call to a tiny runtime, and an export
becomes an assignment on that module's exports object.  Anything the
transform does not recognise stops the build, so a bundle is never quietly
half-converted.

The dynamically imported parts (the extension screens, the snapshot
renderer) are left alone: they are fetched on demand and must not compete
with the first frame.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ..core.paths import WEB

ENTRY = "js/main.js"
BUNDLE = "js/bundle.js"
PRODUCES = [BUNDLE]


# --------------------------------------------------------------- the runtime

RUNTIME = """\
// The bundle's module runtime: one factory per file, one exports object per
// file.  __br(id) evaluates a module the first time it is asked for and
// returns its exports.
const __bd = Object.create(null);
const __bm = Object.create(null);
function __br(id) {
  const cached = __bm[id];
  if (cached) return cached;
  const exports = __bm[id] = {};
  __bd[id](exports);
  return exports;
}
"""


# ------------------------------------------------------------- the transform

IMPORT_RE = re.compile(
    r'^\s*import\s+(?:\{(?P<names>[^}]*)\}'
    r"|(?P<ns>\*\s+as\s+[A-Za-z_$][\w$]*)"
    r'|(?P<bare>"[^"]*"|\'[^\']*\'))'
    r'\s*(?:from\s*(?P<spec>"[^"]*"|\'[^\']*\'))?\s*;?\s*(?://.*)?$'
)
EXPORT_LIST_RE = re.compile(
    r'^\s*export\s*\{(?P<items>[^}]*)\}\s*'
    r'(?:from\s*(?P<spec>"[^"]*"|\'[^\']*\'))?\s*;?\s*(?://.*)?$'
)
EXPORT_DECL_RE = re.compile(
    r"^\s*export\s+(?P<kw>async\s+function|function|class|const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)"
)
# `import(` — a dynamic import.  Not preceded by a word character (so
# `myimport(` is left alone) and not by a dot (so `obj.import(` is left alone).
DYNAMIC_RE = re.compile(r"(?<![\w$.])import\s*\(")
# Any import or export the transform did not claim.  There are none in the
# current sources; a new one must fail the build rather than be dropped.
STRAY_RE = re.compile(r"\b(?:import|export)\b")


class Unsupported(SystemExit):
    """A source file uses a form this transform does not handle."""


def module_id(path: Path) -> str:
    """The module's name inside the bundle: its path under web/, with slashes."""
    return path.resolve().relative_to(WEB.resolve()).as_posix()


def resolve(spec: str, source: Path) -> str:
    """The module id a relative specifier points at."""
    target = (source.parent / spec).resolve()
    try:
        return target.relative_to(WEB.resolve()).as_posix()
    except ValueError:
        raise Unsupported(f"{source.name}: '{spec}' points outside web/") from None


def unquote(spec: str) -> str:
    """The specifier without its quotes."""
    if len(spec) >= 2 and spec[0] == spec[-1] and spec[0] in "\"'":
        return spec[1:-1]
    return spec


def specifiers(text: str) -> list[str]:
    """The module specifiers a file imports statically (dynamic imports excluded)."""
    text = DYNAMIC_RE.sub("__dyn(", text)
    found = re.findall(r'\bfrom\s+["\']([^"\']+)["\']', text)
    found += re.findall(r'(?:^|[;\s])import\s+["\']([^"\']+)["\']', text)
    return [s for s in found if s.startswith(".")]  # bare specifiers would be packages; there are none


def module_graph(entry: Path) -> list[Path]:
    """Every module reachable from the entry point through static imports."""
    seen: set[Path] = set()
    out: list[Path] = []
    queue = [entry]
    while queue:
        path = queue.pop()
        if path in seen or not path.exists():
            continue
        seen.add(path)
        out.append(path)
        for spec in specifiers(path.read_text(encoding="utf-8")):
            queue.append((path.parent / spec).resolve())
    return out


def ordered_modules(entry: Path) -> list[Path]:
    """The module graph, dependencies before dependents."""
    graph: dict[Path, list[Path]] = {}
    for path in module_graph(entry):
        deps = []
        for spec in specifiers(path.read_text(encoding="utf-8")):
            target = (path.parent / spec).resolve()
            if target.exists():
                deps.append(target)
        graph[path] = deps
    out: list[Path] = []
    done: set[Path] = set()

    def visit(path: Path, stack: list[Path]) -> None:
        if path in done:
            return
        if path in stack:
            cycle = " -> ".join(p.name for p in stack[stack.index(path):] + [path])
            raise Unsupported(f"the module graph has a cycle: {cycle}")
        stack.append(path)
        for dep in graph.get(path, []):
            visit(dep, stack)
        stack.pop()
        done.add(path)
        out.append(path)

    visit(entry, [])
    return out


def import_statement(match: re.Match, source: Path) -> str:
    """The runtime call that replaces one import statement."""
    spec = unquote(match.group("spec") or match.group("bare") or "")
    if spec is None:
        raise Unsupported(f"{source.name}: cannot read this import")
    target = json.dumps(resolve(spec, source))
    names = match.group("names")
    if names is not None:
        if match.group("spec") is None:
            raise Unsupported(f"{source.name}: cannot read this import")
        pairs = []
        for item in names.split(","):
            item = item.strip()
            if not item:
                continue
            if " as " in item:
                imported, local = item.split(" as ", 1)
                pairs.append(f"{imported.strip()}: {local.strip()}")
            else:
                pairs.append(item)
        return f"const {{ {', '.join(pairs)} }} = __br({target});"
    if match.group("ns") is not None:
        alias = match.group("ns").split(" as ", 1)[1].strip()
        return f"const {alias} = __br({target});"
    return f"__br({target});"


def export_list(match: re.Match, source: Path, requires: list[str], counter: list[int]) -> list[str]:
    """The assignments that replace one `export { ... }` statement."""
    items = [i.strip() for i in match.group("items").split(",") if i.strip()]
    spec = unquote(match.group("spec") or "")
    out: list[str] = []
    if spec:
        alias = f"__rx{counter[0]}"
        counter[0] += 1
        requires.append(f"const {alias} = __br({json.dumps(resolve(spec, source))});")
        for item in items:
            source_name, exported = _split_alias(item)
            out.append(f"__e.{exported} = {alias}.{source_name};")
    else:
        for item in items:
            source_name, exported = _split_alias(item)
            out.append(f"__e.{exported} = {source_name};")
    return out


def _split_alias(item: str) -> tuple[str, str]:
    """`a` -> (a, a);  `a as b` -> (a, b)."""
    if " as " in item:
        source_name, exported = item.split(" as ", 1)
        return source_name.strip(), exported.strip()
    return item, item


def rewrite_dynamic(line: str) -> tuple[str, str]:
    """Rewrite `import(x)` into `import(__dyn(x))`; also return the line with those calls masked.

    The dynamic import has to keep its own module semantics: the specifier is
    resolved against the file it was written in, not against the bundle.  So
    the specifier is turned into a URL built from that file's directory.
    """
    out: list[str] = []
    masked: list[str] = []
    index = 0
    while True:
        match = DYNAMIC_RE.search(line, index)
        if not match:
            out.append(line[index:])
            masked.append(line[index:])
            break
        out.append(line[index:match.start()])
        masked.append(line[index:match.start()])
        open_at = match.end() - 1
        close_at = _matching_paren(line, open_at)
        if close_at is None:
            raise Unsupported(f"a dynamic import spans several lines: {line.strip()}")
        argument = line[open_at + 1:close_at]
        out.append(f"import(__dyn({argument}))")
        masked.append(" " * (close_at + 1 - match.start()))
        index = close_at + 1
    return "".join(out), "".join(masked)


def _matching_paren(line: str, open_at: int) -> int | None:
    """The index of the bracket that closes the one at `open_at`."""
    depth = 0
    quote = ""
    index = open_at
    while index < len(line):
        char = line[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = ""
        elif char in "\"'`":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def strip_code(line: str, in_block: bool) -> tuple[str, bool]:
    """The code of a line without its comments; also the new block-comment state."""
    out: list[str] = []
    quote = ""
    index = 0
    while index < len(line):
        char = line[index]
        if in_block:
            if char == "*" and index + 1 < len(line) and line[index + 1] == "/":
                in_block = False
                index += 2
                continue
            index += 1
            continue
        if quote:
            out.append(char)
            if char == "\\" and index + 1 < len(line):
                out.append(line[index + 1])
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "\"'`":
            quote = char
            out.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < len(line) and line[index + 1] == "/":
            break
        if char == "/" and index + 1 < len(line) and line[index + 1] == "*":
            in_block = True
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out), in_block


def split_top_level(text: str) -> list[str]:
    """Split on commas that are not inside brackets, braces, parentheses or strings."""
    parts: list[str] = []
    depth = 0
    quote = ""
    start = 0
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = ""
        elif char in "\"'`":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(text[start:index])
            start = index + 1
        index += 1
    parts.append(text[start:])
    return parts


def _declares_several(rest: str) -> bool:
    """True when a declaration lists more than one name (`const a = 1, b = 2`)."""
    depth = 0
    index = 0
    quote = ""
    while index < len(rest):
        char = rest[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = ""
        elif char in "\"'`":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == "," and depth == 0:
            return True
        index += 1
    return False


def transform(source: Path) -> tuple[list[str], list[str], list[str], bool]:
    """Turn one module into (hoisted requires, exports, body, uses dynamic imports)."""
    requires: list[str] = []
    exports: list[str] = []
    body: list[str] = []
    counter = [0]
    text = source.read_text(encoding="utf-8")
    in_block = False
    dynamic = False
    for number, raw in enumerate(text.split("\n"), 1):
        stripped, in_block = strip_code(raw, in_block)
        code, masked = rewrite_dynamic(stripped)
        body_line, _ = rewrite_dynamic(raw)
        dynamic = dynamic or bool(DYNAMIC_RE.search(code))
        match = IMPORT_RE.match(code)
        if match:
            requires.append(import_statement(match, source))
            continue
        match = EXPORT_LIST_RE.match(code)
        if match:
            exports.extend(export_list(match, source, requires, counter))
            continue
        match = EXPORT_DECL_RE.match(code)
        if match:
            names = [match.group("name")]
            rest = code[match.end():]
            if match.group("kw") in ("const", "let", "var") and _declares_several(rest):
                for part in split_top_level(rest)[1:]:
                    declared = re.match(r"\s*([A-Za-z_$][\w$]*)", part)
                    if not declared:
                        raise Unsupported(f"{source.name}:{number}: cannot read this export")
                    names.append(declared.group(1))
            for name in names:
                exports.append(f"__e.{name} = {name};")
            body.append(re.sub(r"^(\s*)export\s+", r"\1", raw, count=1))
            continue
        if STRAY_RE.search(masked):
            raise Unsupported(f"{source.name}:{number}: cannot transform this line:\n    {raw.strip()}")
        body.append(body_line)
    return requires, exports, body, dynamic


def module_def(source: Path) -> str:
    """One module as a factory function in the bundle."""
    requires, exports, body, dynamic = transform(source)
    mid = module_id(source)
    lines = [f"__bd[{json.dumps(mid)}] = function (__e) {{", '  "use strict";']
    if dynamic:
        rel = source.resolve().parent.relative_to((WEB / "js").resolve()).as_posix()
        base = "./" + (rel + "/" if rel else "")
        lines.append(f"  const __base = new URL({json.dumps(base)}, import.meta.url);")
        lines.append("  const __dyn = (spec) => new URL(spec, __base).href;")
    lines.extend("  " + line for line in requires)
    lines.extend(body)
    lines.extend("  " + line for line in exports)
    lines.append("};")
    return "\n".join(lines)


def source_hash(modules: list[Path]) -> str:
    """A fingerprint of the sources the bundle was built from."""
    digest = hashlib.sha1()
    for path in sorted(modules, key=lambda p: module_id(p)):
        digest.update(module_id(path).encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def INPUTS() -> list[Path]:
    """The sources the bundle is built from (the staleness check watches them)."""
    entry = (WEB / ENTRY).resolve()
    if not entry.exists():
        return []
    return sorted(module_graph(entry), key=lambda p: module_id(p))


def preload_modules() -> list[Path]:
    """What the browser should preload: the bundle if it exists, else the raw graph."""
    bundle = WEB / BUNDLE
    if bundle.exists():
        return [bundle]
    entry = (WEB / ENTRY).resolve()
    return module_graph(entry) if entry.exists() else []


def build() -> None:
    entry = (WEB / ENTRY).resolve()
    if not entry.exists():
        raise SystemExit(f"no {ENTRY} to bundle")
    modules = ordered_modules(entry)
    parts = [
        "// Generated by pipeline/build/webbundle.py — do not edit by hand.",
        f"// sources: {source_hash(modules)}",
        "",
        RUNTIME,
    ]
    for path in modules:
        parts.append(module_def(path))
        parts.append("")
    parts.append(f"__br({json.dumps(ENTRY)});")
    (WEB / BUNDLE).write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"    → web/{BUNDLE} ({len(modules)} modules, {(WEB / BUNDLE).stat().st_size // 1024} KB)")


def _site_dir(web_dir: Path) -> Path | None:
    """The web/ directory, whether the caller passed web/ or web/data/."""
    for candidate in (web_dir, web_dir.parent):
        if (candidate / "index.html").exists() and (candidate / ENTRY).exists():
            return candidate
    return None


def check(web_dir: Path) -> list[tuple[str, str]]:
    """The bundle must match the sources it was built from."""
    site = _site_dir(web_dir)
    if site is None:
        return [("NOTE", "no index.html to check")]
    bundle = site / BUNDLE
    if not bundle.exists():
        return [("NOTE", f"no {BUNDLE} (the site falls back to plain ES modules)")]
    text = bundle.read_text(encoding="utf-8")
    match = re.search(r"^// sources: ([0-9a-f]{40})$", text, re.M)
    if not match:
        return [("WARN", f"{BUNDLE} has no sources hash")]
    modules = module_graph((site / ENTRY).resolve())
    want = source_hash(modules)
    if match.group(1) != want:
        return [("WARN", f"{BUNDLE} is out of date; run `python -m pipeline build webbundle --force`")]
    return [("PASS", f"{BUNDLE} holds all {len(modules)} modules of the static import graph")]
