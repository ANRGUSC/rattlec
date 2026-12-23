"""Read the runtime module graph, check the preview boundary and lower it to Rust."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re

from .frontend import erase
from .lexer import matching, tokenize
from .runtime import adapt, needs_runtime
from .tls import lower_tls
from .named import erase_unused_named_impls
from .pinvalue import lower_pin_values

PROOF_DIRS = {"proofs", "lemmas", "specs"}
INT = re.compile(r"[ui](?:8|16|32|64|128|size)\Z")


@dataclass
class Crate:
    entry: Path
    units: dict[Path, str]
    hashes: dict[str, str]
    notes: list[dict]


def entrypoint(source: Path) -> Path:
    if source.is_dir():
        for base in (source / "src", source):
            for name in ("main", "lib"):
                found = [base / (name + ext) for ext in (".rt", ".rs")
                         if (base / (name + ext)).is_file()]
                if len(found) > 1:
                    raise ValueError(f"ambiguous crate root in {base}")
                if found:
                    source = found[0]
                    break
            if source.is_file():
                break
    if not source.is_file() or source.suffix not in (".rt", ".rs"):
        raise ValueError(f"expected .rt, .rs or crate directory, got {source}")
    # A crate may itself be named proofs/specs. A conventional src/ tree
    # starts its runtime source namespace; reject proof directories inside it.
    parts = source.resolve().parts
    runtime = max((i for i, part in enumerate(parts) if part == "src"), default=-1)
    if PROOF_DIRS.intersection(parts[runtime + 1:]):
        raise ValueError("proof and spec directories cannot be compiled as runtime source")
    return source.resolve()


def _prefix_start(tokens, start):
    """Keep prefix operators inside a cast and lower-precedence infix operators outside."""
    while start and tokens[start - 1].text in ("-", "*", "&", "!"):
        op = tokens[start - 1].text
        before = tokens[start - 2] if start >= 2 else None
        if before and (before.kind in ("number", "literal") or
                       before.text in (")", "]") or
                       before.kind == "ident" and before.text not in
                       ("if", "else", "return", "break", "match", "while", "in", "yield")):
            if op == "!":
                # A macro invocation needs its entire token tree, including the path.
                raise ValueError("parenthesize the macro before a checked cast")
            return start
        if op == "&":
            if before and before.text == "&" and before.end == tokens[start - 1].start:
                lhs = tokens[start - 3] if start >= 3 else None
                if lhs and (lhs.text in (")", "]") or lhs.kind in ("number", "literal")
                            or lhs.kind == "ident" and lhs.text not in
                            ("return", "break", "if", "while", "match", "in")):
                    return start
            raise ValueError("parenthesize the reference before a checked cast")
        if before and before.text in ("}", "?", ">"):
            raise ValueError("parenthesize the operand before the checked cast")
        start -= 1
    return start


def _operand(tokens, pairs, i):
    """Start of a postfix expression before 'as'. Parenthesize complex operands."""
    j = i - 1
    while j >= 0:
        if tokens[j].text in (")", "]", "}"):
            end = tokens[j].text
            j = pairs[j]
            if end == "}":
                raise ValueError("parenthesize the block before the checked cast")
            if j and (tokens[j-1].kind == "ident" and tokens[j-1].text not in
                      ("return", "break", "if", "match", "else", "while") or
                      tokens[j-1].text in (")", "]")):
                j -= 1
                continue
        elif tokens[j].kind not in ("ident", "number", "literal"):
            raise ValueError("parenthesize the operand before the checked cast")
        if j >= 2 and tokens[j-1].text == "." and tokens[j-2].text != ".":
            j -= 2
        elif j >= 3 and tokens[j-1].text == tokens[j-2].text == ":":
            j -= 3
        else:
            return _prefix_start(tokens, j)
    raise ValueError("missing operand before checked cast")


def _prepare(src, filename, allowed, notes, *, compatibility=False):
    tokens = tokenize(src, filename, rattle=filename.endswith(".rt"))
    pairs = matching(tokens, filename)
    words = [t.text.removeprefix("r#") for t in tokens]
    rust = filename.endswith(".rs") or any(
        words[i:i+8] == ["#", "!", "[", "dialect", "(", "Rust", ")", "]"]
        for i,x in enumerate(words) if x == "#")
    mods, edits = [], []
    float_lines = set()
    for i, token in enumerate(tokens):
        w = words[i]
        loc = f"{filename}:{token.line}"
        nxt = words[i+1] if i+1 < len(words) else ""
        if w.startswith("__rattlec_"):
            raise ValueError(f"{loc}: reserved name {w}")
        if w == "unsafe":
            if not allowed:
                raise ValueError(f"{loc}: unsafe operation or impl needs a proof. "
                                 "Use --allow-unsafe only for trusted, unchecked previews")
            notes.append(dict(line=token.line, kind="unsafe", text=w, status="unchecked"))
        if w in {"include", "include_bytes", "include_str"} and nxt == "!":
            raise ValueError(f"{loc}: external includes and path overrides are unsupported")
        if w == "path" and nxt == "=" and i and words[i-1] in ("[", ","):
            # Only literal relative paths, and only in explicit compatibility.
            # Rust resolves these against the staged source tree, never the
            # upstream workspace. Do not permit parent traversal or escapes.
            raw = words[i+2] if i+2 < len(words) else ""
            target = raw[1:-1]
            if (not compatibility or not re.fullmatch(r'"[a-zA-Z0-9_./ -]+"', raw)
                    or target.startswith("/") or ".." in Path(target).parts
                    or PROOF_DIRS.intersection(Path(target).parts)):
                raise ValueError(f"{loc}: external includes and path overrides are unsupported")
            notes.append(dict(line=token.line, kind="module-path", text=target, status="unchecked",
                              reason="compatibility stages relative local module files for rustc"))
        if w == "mod" and i+2 < len(words) and words[i+2] == ";":
            if nxt in PROOF_DIRS:
                raise ValueError(f"{loc}: disallowed runtime module {nxt}")
            if not nxt.isidentifier():
                raise ValueError(f"{loc}: disallowed runtime module {nxt}")
            mods.append(nxt)
        if rust:
            continue
        if w in ("f32", "f64") or (token.kind == "number" and not w.startswith("0x") and
                (re.search(r"f(?:32|64)$|^[0-9_]+[eE]", w) or
                 nxt == "." and i+2 < len(tokens) and tokens[i+2].kind == "number"
                 and not (i and words[i-1] == "."))):
            if not compatibility:
                raise ValueError(f"{loc}: floating point requires a non-NaN proof or Rust dialect")
            if token.line not in float_lines:
                notes.append(dict(line=token.line, kind="float", text=w, status="unchecked",
                                  reason="compatibility uses native floating point without a non-NaN proof"))
                float_lines.add(token.line)
        if w == "as" and INT.fullmatch(nxt):
            if compatibility:
                notes.append(dict(line=token.line, kind="cast", text=nxt, status="unchecked",
                                  reason="compatibility uses native casts instead of checked casts"))
                continue
            try:
                start = tokens[_operand(tokens, pairs, i)].start
            except ValueError as err:
                raise ValueError(f"{loc}: {err}") from None
            # Nested casts are evaluated once, inside-out. A cast chain's
            # immediate operand is the preceding cast, not its type name.
            if edits and i and edits[-1][1] == tokens[i-1].end and start >= edits[-1][0]:
                start = edits[-1][0]
            expr = src[start:token.start]
            enclosed = []
            while edits and start < edits[-1][1]:
                a, b, replacement = edits.pop()
                if a < start or b > token.start:
                    raise ValueError(f"{loc}: parenthesize overlapping checked casts")
                enclosed.append((a, b, replacement))
            for a, b, replacement in enclosed:
                expr = expr[:a - start] + replacement + expr[b - start:]
            code = (f'(<::core::primitive::{nxt} as ::core::convert::TryFrom<_>>::try_from('
                    f'{expr}).expect("rattlec: cast to {nxt} failed at line {token.line}"))')
            edits.append((start, tokens[i+1].end, code))
            notes.append(dict(line=token.line, kind="cast", text=nxt, status="runtime"))
        if w in ("struct", "enum", "union"):
            # Rust checks memory safety. Its ordinary affine types do not enforce
            # Rattle's extra use-exactly-once resource obligations.
            notes.append(dict(line=token.line, kind="linearity", text=nxt, status="proof-only",
                              reason="preview uses Rust drop semantics"))
    for start, end, code in reversed(edits):
        src = src[:start] + code + src[end:]
    return src, rust, mods


def lower(source: Path, *, allow_unsafe=False, strict=False, compatibility=False) -> Crate:
    root = entrypoint(source)
    files, hashes, notes = {}, {}, []
    pending = [(root, Path("main.rs"), root.parent)]
    # Rust module macros and path attributes are resolved after expansion. In
    # explicit compatibility, allow rustc to do that within a staged local tree.
    # Do not follow links, traverse proof directories, or stage non-source data
    # (except literal #[path] source files under an alternate extension).
    root_text = root.read_text(encoding="utf8")
    stage_local = compatibility and root.suffix == ".rs" and (
        re.search(r"\bpath\s*=", root_text) or
        ("macro_rules!" in root_text and re.search(r"\bmod\s+", root_text)))
    if stage_local:
        for p in root.parent.rglob("*"):
            if p == root or not p.is_file() or p.is_symlink():
                continue
            rel = p.relative_to(root.parent)
            if PROOF_DIRS.intersection(rel.parts) or not p.resolve().is_relative_to(root.parent):
                continue
            if any(parent.is_symlink() for parent in p.parents if parent.is_relative_to(root.parent)):
                continue
            if p.suffix in (".rt", ".rs", ".in"):
                dest = rel.with_suffix(".rs") if p.suffix == ".rt" else rel
                if dest == Path("main.rs") or any(item[1] == dest for item in pending):
                    raise ValueError(f"ambiguous staged module {dest}")
                pending.append((p, dest, p.parent))
        notes.append(dict(line=1, kind="module-graph", text="local source tree", status="unchecked",
                          reason="compatibility lets rustc resolve expanded local modules", file=str(root)))
        if strict:
            raise ValueError(f"{root}:1: module-graph needs a proof")
    while pending:
        path, dest, base = pending.pop()
        if path.is_symlink() or not path.resolve().is_relative_to(root.parent):
            raise ValueError(f"external source module {path}")
        if dest in files:
            continue
        data = path.read_bytes()
        filename = str(path)
        hashes[filename] = sha256(data).hexdigest()
        unit_notes = []
        syntax_filename = filename + ".rs" if path.suffix == ".in" else filename
        prepared, rust, mods = _prepare(data.decode("utf8"), syntax_filename, allow_unsafe, unit_notes,
                                         compatibility=compatibility)
        if compatibility:
            if path == root and not stage_local and not mods:
                prepared = erase_unused_named_impls(prepared, syntax_filename, unit_notes)
            prepared = lower_tls(prepared, syntax_filename, unit_notes)
            prepared = lower_pin_values(prepared, syntax_filename, unit_notes)
        erased, rows = erase(prepared, syntax_filename)
        for item in rows + unit_notes:
            if strict and item["status"] in ("proof-only", "unchecked"):
                detail = ": " + item["reason"] if item.get("reason") else ""
                raise ValueError(f"{filename}:{item['line']}: {item['kind']} needs a proof{detail}")
            notes.append(dict(item, file=filename))
        files[dest] = erased, rust
        for name in (() if stage_local else mods):
            candidates = [p.with_suffix(ext) for p in (base/name, base/name/"mod")
                          for ext in (".rt", ".rs") if p.with_suffix(ext).is_file()]
            if len(candidates) != 1:
                raise ValueError(f"{filename}: missing or ambiguous module {name}")
            child = candidates[0]
            pending.append((child, child.relative_to(root.parent).with_suffix(".rs"), base/name))
    runtime = any(needs_runtime(text) for text, _ in files.values())
    units = {dest: adapt(text, dest == Path("main.rs"), rust_dialect=rust, include_runtime=runtime)
             for dest, (text, rust) in files.items()}
    return Crate(root, units, hashes, notes)
