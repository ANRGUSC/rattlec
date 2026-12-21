"""Adapt erased Rattle library paths without touching strings or method calls."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from .lexer import Token, tokenize

_MODULES = frozenset(('sync', 'thread', 'marker', 'lang', 'slot', 'process', 'io', 'env', 'fs', 'vec', 'alloc', 'num', '{', '*'))


@lru_cache(maxsize=1)
def _runtime() -> str:
    return Path(__file__).with_suffix(".rs").read_text(encoding="utf-8")


def needs_runtime(source: str) -> bool:
    """Conservative, cheap crate-wide test. Accepts original or erased text."""
    if any(name in source for name in ("Drop", "abort", "destroy_empty", "as_bytes", "zeroed")):
        return True
    if "std" not in source and "core" not in source:
        return False
    tokens = tokenize(source, rattle=True)
    return any(t.text in ("std", "core") and tokens[i + 1].text == ":"
               and tokens[i + 2].text == ":" and tokens[i + 3].text in _MODULES
               for i, t in enumerate(tokens[:-3]))


def _path_start(tokens: list[Token], i: int) -> int | None:
    """Return the first token of an external path, or None for a nested name."""
    if i < 2 or tokens[i - 2].text != ":" or tokens[i - 1].text != ":":
        return i
    if i >= 3:
        prev = tokens[i - 3]
        if (prev.text == ">" and not (i >= 4 and tokens[i - 4].text == "-")) or (
            prev.kind == "ident" and prev.text not in ("use", "return", "as", "impl", "for", "in", "dyn")
        ):
            return None
    return i - 2


def adapt(source: str, is_root: bool = True, *, rust_dialect: bool = False,
          include_runtime: bool = True) -> str:
    """Adapt one erased module. Only the root emits the shared runtime.

    The Rust dialect uses Rust's ordinary Result-returning lock and thread APIs.
    Its explicit std::lang::rust::native paths opt back into Rattle semantics.
    """
    tokens = tokenize(source)
    words = [t.text for t in tokens]
    cursor = depth = 0
    chunks: list[str] = []
    trailer = ""
    # Rattle's MaybeNan is represented by the Rust float rather than a
    # wrapper so ordinary literals/operators work. Rust cannot add a const
    # constructor to a float alias. Replace that constructor with identity.
    nan_import = any(words[i:i+4] in (
        ["num", ":", ":", "MaybeNan"], ["num", ":", ":", "{"])
        for i in range(len(words) - 3)) and "MaybeNan" in words
    for i, t in enumerate(tokens):
        if t.start < cursor:
            continue
        if t.text in ("(", "{", "["):
            depth += 1
        elif t.text in (")", "}", "]"):
            depth -= 1
        if (is_root and not depth and t.text == "main" and i and words[i - 1] == "fn"
                and words[i + 1:i + 6] == ["(", ")", "-", ">", "u8"]):
            # Keep the whole function, its early returns and all inserted assertions.
            chunks.extend((source[cursor:t.start], "__rattlec_main"))
            cursor = t.end
            trailer = ("\nfn main() -> ::std::process::ExitCode {\n"
                       "    ::std::process::ExitCode::from(__rattlec_main())\n}\n")
        elif (not rust_dialect and t.text == "Drop" and i and words[i - 1] in (":", "+")
              and (i < 2 or words[i - 2] != ":")):
            # A Rattle T: Drop may simply go out of scope. Rust's Drop bound
            # instead demands a user-written destructor, excluding e.g. u8.
            chunks.extend((source[cursor:t.start], "crate::__rattlec_std::marker::Affine"))
            cursor = t.end
        elif nan_import and t.text == "MaybeNan" and words[i+1:i+3] == [":", ":"]:
            after = i + 3
            ty = ""
            if words[after:after+1] == ["<"] and words[after+2:after+5] == [">", ":", ":"]:
                ty = words[after+1]
                after += 5
            if words[after:after+2] == ["new", "("]:
                # An otherwise unconstrained Rattle float literal defaults
                # to f64. Preserve explicitly suffixed f32/f64 literals.
                if not ty:
                    literal = after+2
                    if words[literal:literal+1] in (["-"], ["+"]):
                        literal += 1
                    if literal < len(tokens) and tokens[literal].kind == "number":
                        ty = "f32" if words[literal].endswith("f32") else "f64"
                constructor = "crate::__rattlec_std::num::maybe_nan"
                if ty:
                    constructor += "::<" + ty + ">"
                chunks.extend((source[cursor:t.start], constructor))
                cursor = tokens[after].end
        elif t.text in ("std", "core") and words[i + 1:i + 3] == [":", ":"]:
            first = _path_start(tokens, i)
            if first is None or i + 3 >= len(words):
                continue
            name = words[i + 3]
            if rust_dialect and name not in ("lang", "io", "fs", "vec", "alloc", "num"):
                continue
            if name not in _MODULES:
                continue
            start = tokens[first].start
            chunks.extend((source[cursor:start], "crate::__rattlec_std"))
            cursor = t.end
    chunks.extend((source[cursor:], trailer))
    # Glob imports let an explicit declaration or import shadow prelude names.
    # Append after the user's items so inner docs and attributes stay first.
    if ((not rust_dialect and {"abort", "destroy_empty", "as_bytes"}.intersection(words))
            or {"zeroed", "extend_zeroed"}.intersection(words)):
        chunks.append("\n#[allow(unused_imports)] use crate::__rattlec_std::preview_prelude::*;\n")
    if is_root and include_runtime:
        chunks.extend(("\n", _runtime()))
    return "".join(chunks)
