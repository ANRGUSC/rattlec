"""Rattle-specific syntax pass over Rust token trees.

Rust parses and type-checks all surviving items. AnTT islands are data: only
contracts.instrument's restricted expression language reaches generated Rust.
"""
from __future__ import annotations

from dataclasses import dataclass

from .contracts import instrument
from .lexer import CLAUSES, matching, tokenize


@dataclass
class Site:
    name: str
    params: str
    result: str | None
    context: str
    clauses: list[dict]


class Frontend:
    def __init__(self, source: str, filename: str):
        self.source, self.filename = source, filename
        self.rust_file = filename.endswith(".rs")
        self.tokens = tokenize(source, filename, rattle=not self.rust_file)
        self.pairs = matching(self.tokens, filename)
        self.records: list[dict] = []
        self.sites: dict[int, Site] = {}
        self.edits: dict[int, tuple[int, str]] = {}

    def at(self, i: int) -> str:
        return self.tokens[i].text if 0 <= i < len(self.tokens) else ""

    def error(self, i: int, reason: str):
        line = self.tokens[min(i, len(self.tokens) - 1)].line
        raise ValueError(f"{self.filename}:{line}: {reason}")

    def record(self, i: int, kind: str, text: str, status="metadata", **extra) -> dict:
        row = dict(line=self.tokens[i].line, kind=kind, text=text,
                   status=status, **extra)
        self.records.append(row)
        return row

    def replace(self, start: int, last: int, text=" "):
        # Erasure preserves line numbers, including inside multiline AnTT.
        old = self.source[self.tokens[start].start:self.tokens[last].end]
        self.edits[start] = (last, text + "\n" * old.count("\n"))

    def attribute(self, i: int) -> int:
        left = i + 1 + (self.at(i + 1) == "!")
        if self.at(left) != "[":
            return i + 1
        end = self.pairs[left]
        name = self.at(left + 1)
        rest = [t.text for t in self.tokens[left + 2:end]]
        raw = self.source[self.tokens[i].start:self.tokens[end].end]
        if name == "dialect" and rest in (["(", "Rust", ")"], ["(", "Rattle", ")"]):
            # .rt retains contract syntax even when its library dialect is Rust.
            self.record(i, name, raw)
            self.replace(i, end)
        elif not self.rust_file:
            if name in ("total", "partial", "never_panics", "unconfined") and not rest:
                self.record(i, name, raw)
                self.replace(i, end)
            elif name in ("derive", "derive_where") and rest[:1] == ["("] and rest[-1:] == [")"]:
                # Only rewrite plain derive lists, never qualified user paths.
                entries = rest[1:-1]
                if (all(x == "," for x in entries[1::2])
                        and all(x.isidentifier() for x in entries[::2])):
                    keep = [x for x in entries[::2] if x not in ("Drop", "Model", "Owns")]
                    if len(keep) < len(entries[::2]):
                        self.record(i, name, raw)
                        self.replace(i, end, "#[derive(" + ", ".join(keep) + ")]" if keep else " ")
        return end + 1

    def clause(self, i: int) -> tuple[int, dict] | None:
        kind = self.at(i)
        if kind not in CLAUSES and kind not in ("ghost", "for"):
            return None
        j = i + 1
        name = None
        if kind == "ghost" and self.at(j + 1) in (":", "="):
            name, j = self.at(j), j + 2
        elif kind == "for":
            if j >= len(self.tokens) or self.tokens[j].kind != "lifetime":
                return None
            name, j = self.at(j), j + 1
        elif kind in CLAUSES:
            if self.at(j) == "*":
                kind, j = kind + "*", j + 1
            if j < len(self.tokens) and self.tokens[j].kind == "ident":
                name, j = self.at(j), j + 1
        if j >= len(self.tokens) or self.tokens[j].kind != "antt":
            return None
        text = self.at(j)[1:-1].strip()
        if not text:
            self.error(i, f"empty {kind} clause")
        row = self.record(i, kind, text, "proof-only")
        if name is not None:
            row["name"] = name
        if (kind == "ghost" and self.at(j + 1) == "=" and j + 2 < len(self.tokens)
                and self.tokens[j + 2].kind == "antt"):
            row["default"] = self.at(j + 2)[1:-1].strip()
            j += 2
        return j + 1, row

    def type_text(self, i: int, end: int) -> str:
        """Pass only the surviving signature tokens to the contract parser."""
        parts = []
        while i < end:
            if i in self.edits:
                i = self.edits[i][0] + 1
            else:
                parts.append(self.at(i))
                i += 1
        return " ".join(parts).replace(": :", "::").replace(" :: ", "::").replace("- >", "->")

    def signature(self, first: int, clauses: list[dict]) -> Site:
        """Find the enclosing signature, skipping grouped types and where bounds."""
        pos, end = first - 1, first
        while pos >= 0:
            token = self.at(pos)
            if token == "where":
                end = pos
            if token == "fn" and self.tokens[pos + 1].kind == "ident":
                name = self.at(pos + 1)
                context = "fn"
                k = pos - 1
                while self.at(k) in ("async", "const", "unsafe", "extern") or (
                        k >= 0 and self.tokens[k].kind == "literal"):
                    if self.at(k) in ("const", "async"):
                        context = self.at(k)
                    k -= 1
                left = pos + 2
                # A generic bound can itself be a function: <F: Fn(u8) -> u8>.
                depth = 0
                while left < first:
                    t = self.at(left)
                    if t == "(" and depth == 0:
                        break
                    if t == "<":
                        depth += 1
                    if t == ">" and self.at(left - 1) != "-":
                        depth -= 1
                    left = self.pairs[left] + 1 if t in ("(", "[", "{") else left + 1
                if left >= first:
                    self.error(first, "contract on malformed function signature")
                right = self.pairs[left]
                break
            if token == "|":
                name, context = "<closure>", "closure"
                left, right = pos - 1, pos
                while left >= 0 and self.at(left) not in ("|", "{", ";", "}"):
                    left = self.pairs[left] - 1 if self.at(left) in (")", "]") else left - 1
                if self.at(left) != "|":
                    self.error(first, "expected closure parameter list")
                break
            if token == "async":
                return Site("<async>", "", None, "async", clauses)
            if token in ("{", "(", "[", ";"):
                self.error(first, "contract outside a function or closure signature")
            pos = self.pairs[pos] - 1 if token in (")", "]", "}") else pos - 1
        else:
            self.error(first, "contract has no enclosing signature")
        params = self.type_text(left + 1, right)
        result = None
        if self.at(right + 1) == "-" and self.at(right + 2) == ">":
            result = self.type_text(right + 3, end)
        return Site(name, params, result, context, clauses)

    def erase_group(self, i: int, j: int, row: dict) -> int:
        decl = False
        if row["kind"] == "ghost" and self.at(j) == ";":
            # A declaration may end in a ghost parameter after a return
            # type or where clause. Preserve the fn's semicolon in that case.
            k = i - 1
            while k >= 0 and self.at(k) not in ("{", "}", ";"):
                if self.at(k) == "fn" and self.tokens[k + 1].kind == "ident":
                    decl = True
                    break
                k = self.pairs[k] - 1 if self.at(k) in (")", "]") else k - 1
        if row["kind"] == "ghost" and self.at(j) in (",", ";", ")", "}") and not decl:
            # Imports, fields, arguments and trait members own their separator.
            if self.at(i - 1) == "pub":
                i -= 1
            elif self.at(i - 1) == ")" and self.at(self.pairs[i - 1] - 1) == "pub":
                i = self.pairs[i - 1] - 1
            last = j if self.at(j) in (",", ";") else j - 1
            self.replace(i, last)
            return last + 1
        clauses = [row]
        while other := self.clause(j):
            j, row = other
            clauses.append(row)
        if self.at(j) not in ("{", ";"):
            self.error(i, "expected a body or declaration after contract")
        site = self.signature(i, clauses)
        for item in clauses:
            item["function"] = site.name
            if self.at(j) == ";":
                item["reason"] = "declaration has no body"
        if self.at(j) == "{":
            self.sites[j] = site
        self.replace(i, j - 1)
        return j

    def scan(self):
        i = 0
        while i < len(self.tokens):
            t = self.at(i)
            if t == "#":
                i = self.attribute(i)
                continue
            if self.rust_file:
                i += 1
                continue
            if (t == "prove" and self.at(i + 1) == "!" and i + 2 < len(self.tokens)
                    and self.tokens[i + 2].kind == "antt"):
                self.record(i, "prove", self.at(i + 2)[1:-1].strip(), "proof-only")
                self.replace(i, i + 2, "{}")
                i += 3
                continue
            if t == "!" and i and self.tokens[i-1].kind == "ident":
                # Leave macro token trees to Rust. Their contents are not signatures.
                left = i + 2 if self.at(i - 1) == "macro_rules" else i + 1
                if self.at(left) in ("(", "{", "["):
                    i = self.pairs[left] + 1
                    continue
            if clause := self.clause(i):
                i = self.erase_group(i, *clause)
                continue
            if t in ("loop", "while") or (t == "for" and self.at(i + 2) == "in"):
                self.record(i, "loop", t, label=(self.at(i - 2) if self.at(i - 1) == ":" else None))
            i += 1

    def emit(self) -> str:
        """Apply edits bottom-up so nested closures have their own exit checks."""
        stack: list[tuple[list[str], int]] = []
        pieces: list[str] = []
        cursor = 0
        for i in sorted(self.edits.keys() | self.sites.keys() | {self.pairs[k] for k in self.sites}):
            token = self.tokens[i]
            pieces.append(self.source[cursor:token.start])
            if i in self.edits:
                last, replacement = self.edits[i]
                pieces.append(replacement)
                cursor = self.tokens[last].end
            elif i in self.sites:
                pieces.append("{")
                stack.append((pieces, i))
                pieces, cursor = [], token.end
            else:
                body = "".join(pieces)
                pieces, opening = stack.pop()
                site = self.sites[opening]
                pieces.append(instrument(body, site.params, site.clauses,
                                         site.result, context=site.context))
                pieces.append("}")
                cursor = token.end
        pieces.append(self.source[cursor:])
        return "".join(pieces)


def erase(source: str, filename: str = "<input>") -> tuple[str, list[dict]]:
    frontend = Frontend(source, str(filename))
    frontend.scan()
    return frontend.emit(), frontend.records
