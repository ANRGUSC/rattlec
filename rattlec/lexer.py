"""Lossless source offsets for Rust tokens and opaque AnTT islands."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Token:
    text: str
    start: int
    end: int
    line: int
    kind: str


CLAUSES = frozenset(("requires", "ensures", "total_if", "panics_only_if",
                     "canceled", "spec", "always", "invariant"))
_PAIRS = {"(": ")", "[": "]", "{": "}"}
_RAW = re.compile(r'(?:b|c)?r(#{0,255})"')
_STRING = re.compile(r'(?:b|c)?"')
_CHAR = re.compile(r"b?'(?:[^\\'\n]|\\(?:u\{[0-9a-fA-F_]+\}|x[0-9a-fA-F]{2}|.))'")
_IDENT = re.compile(r"(?:r#)?[^\W\d]\w*")
_NUMBER = re.compile(r"\d\w*")
_SPACE = re.compile(r"\s+")


def _nested(s: str, i: int, opening: str, closing: str) -> int:
    depth = 1
    i += 2
    while i < len(s):
        if s.startswith(opening, i):
            depth += 1
            i += 2
        elif s.startswith(closing, i):
            depth -= 1
            i += 2
            if depth == 0:
                return i
        else:
            i += 1
    raise ValueError("unterminated block comment")


def _quoted(s: str, i: int) -> int:
    i += 1
    while i < len(s):
        if s[i] == '"':
            return i + 1
        i += 2 if s[i] == "\\" else 1
    raise ValueError("unterminated string literal")


def _line_end(s: str, i: int) -> int:
    n = s.find("\n", i)
    return len(s) if n == -1 else n


def _antt(s: str, i: int) -> int:
    # AnTT has its own comments, escaped identifiers and byte literals.
    depth = 1
    i += 1
    while i < len(s):
        if s.startswith("{-", i):
            i = _nested(s, i, "{-", "-}")
        elif s.startswith("--", i) and s[i - 1] in " \n\t\r(){}.;,@":
            i = _line_end(s, i)
        elif s[i] == '"':
            i = _quoted(s, i)
        elif s[i] == "«":
            end = s.find("»", i + 1)
            if end < 0:
                raise ValueError("unterminated AnTT escaped name")
            i = end + 1
        elif s.startswith("b'", i) and (m := _CHAR.match(s, i)):
            i = m.end()
        else:
            if s[i] == "{":
                depth += 1
            elif s[i] == "}":
                depth -= 1
                if not depth:
                    return i + 1
            i += 1
    raise ValueError("unterminated AnTT clause")


def _is_antt(tokens: list[Token]) -> bool:
    if not tokens:
        return False
    prev = tokens[-1]
    if len(tokens) > 1 and tokens[-2].text in ("if", "while", "match", "return", "."):
        return False
    if prev.text in CLAUSES or prev.text == "ghost":
        return True
    if len(tokens) > 1:
        keyword = tokens[-2].text
        if prev.text == "!" and keyword == "prove":
            return True
        if prev.kind in ("lifetime", "literal") and keyword == "for":
            return True
        if prev.kind == "ident" or prev.text == "*":
            return keyword in CLAUSES or (
                keyword == "*" and len(tokens) > 2 and tokens[-3].text in CLAUSES)
        if (prev.text == "=" and tokens[-2].kind == "antt" and len(tokens) >= 5
                and tokens[-5].text == "ghost"):
            return True
    return (len(tokens) >= 3 and prev.text in (":", "=")
            and tokens[-3].text == "ghost")


def tokenize(source: str, filename: str = "<input>", *, rattle: bool = False) -> list[Token]:
    """Skip comments/trivia. Offsets are Python string indices, lines start at one."""
    tokens: list[Token] = []
    i, line = (1 if source.startswith("\ufeff") else 0), 1
    # Rust permits a shebang before the first item, after an optional BOM.
    if source.startswith("#!", i) and not source[i+2:].lstrip().startswith("["):
        i = _line_end(source, i)
    try:
        while i < len(source):
            start = i
            kind = None
            if m := _SPACE.match(source, i):
                i = m.end()
            elif source.startswith("//", i):
                i = _line_end(source, i)
            elif source.startswith("/*", i):
                i = _nested(source, i, "/*", "*/")
            elif rattle and source[i] == "{" and _is_antt(tokens):
                kind, i = "antt", _antt(source, i)
            elif m := _RAW.match(source, i):
                end = '"' + m[1]
                pos = source.find(end, m.end())
                if pos == -1:
                    raise ValueError("unterminated raw string")
                kind, i = "literal", pos + len(end)
            elif m := _STRING.match(source, i):
                kind, i = "literal", _quoted(source, m.end() - 1)
            elif m := _CHAR.match(source, i):
                kind, i = "literal", m.end()
            elif source[i] == "'" and (m := _IDENT.match(source, i + 1)):
                kind, i = "lifetime", m.end()
            elif m := _IDENT.match(source, i):
                kind, i = "ident", m.end()
            elif m := _NUMBER.match(source, i):
                kind, i = "number", m.end()
            else:
                kind, i = "punct", i + 1
            if kind:
                tokens.append(Token(source[start:i], start, i, line, kind))
            line += source.count("\n", start, i)
    except ValueError as error:
        raise ValueError(f"{filename}:{line}: {error}") from None
    return tokens


def matching(tokens: list[Token], filename: str = "<input>") -> dict[int, int]:
    """Pair Rust delimiters bidirectionally, rejecting unmatched ends."""
    stack: list[int] = []
    result: dict[int, int] = {}
    for i, token in enumerate(tokens):
        if token.text in _PAIRS:
            stack.append(i)
        elif token.text in (")", "]", "}"):
            if not stack or _PAIRS[tokens[stack[-1]].text] != token.text:
                raise ValueError(f"{filename}:{token.line}: unmatched {token.text!r}")
            j = stack.pop()
            result[i], result[j] = j, i
    if stack:
        token = tokens[stack[-1]]
        raise ValueError(f"{filename}:{token.line}: unclosed {token.text!r}")
    return result
