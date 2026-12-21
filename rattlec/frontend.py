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
        self.rust_dialect = self.rust_file or any(
            [t.text for t in self.tokens[k:k+8]] == ["#", "!", "[", "dialect", "(", "Rust", ")", "]"]
            for k, token in enumerate(self.tokens) if token.text == "#")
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
        elif len(rest) >= 3 and rest[:3] == [":", ":", "skip"]:
            self.record(i, "tool-skip", raw)
            self.replace(i, end)
        elif name == "cfg_attr" and rest[:1] == ["("]:
            comma = left + 3
            while comma < end and self.at(comma) != ",":
                comma = self.pairs[comma] + 1 if self.at(comma) in ("(", "[", "{") else comma + 1
            # Keep all other cfg_attr targets untouched.
            target = [t.text for t in self.tokens[comma + 1:end-1]]
            if len(target) == 4 and target[1:] == [":", ":", "skip"]:
                self.record(i, "tool-skip", raw)
                self.replace(i, end)
        elif not self.rust_file:
            if name in ("total", "partial", "never_panics", "unconfined") and not rest:
                self.record(i, name, raw)
                self.replace(i, end)
            elif name == "keyed_by" and rest[:1] == ["("] and rest[-1:] == [")"]:
                self.record(i, name, raw, "proof-only",
                            reason="Rust uses its ordinary coherent trait implementation for the key")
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
            if j >= len(self.tokens) or self.tokens[j].kind not in ("lifetime", "literal"):
                return None
            if self.tokens[j].kind == "literal":
                kind = "assembly"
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
            if token == "where" and pos not in self.edits:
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

    def erase_level_signature(self, i: int):
        """Erase a function's leading universe parameters and pure level-only where bounds.

        Only a contiguous leading list of level declarations is handled here.
        Generic types mentioning levels need a separate type-level erasure pass.
        """
        left = i + 2
        if self.at(left) != "<" or self.at(left + 1) != "level":
            return
        levels = []
        j = left + 1
        while self.at(j) == "level" and self.at(j + 1).isidentifier():
            levels.append(self.at(j + 1))
            j += 2
            if self.at(j) != ",":
                break
            j += 1
        if self.at(j) != ">" or self.at(j + 1) != "(":
            return
        k = self.pairs[j + 1] + 1
        # Only erase simple universe constraints. Anything else remains for
        # Rust to diagnose; never eat native bounds or contract operands.
        while k < len(self.tokens) and self.at(k) not in (
                "where", "logic", "{", ";", *CLAUSES):
            if self.at(k) in ("(", "["):
                k = self.pairs[k] + 1
            elif self.at(k) in levels:
                return
            else:
                k += 1
        begin = k
        if self.at(k) == "where":
            k += 1
            while self.at(k) in levels and self.at(k+1) == ">" and self.at(k+2) == "=":
                k += 3
                if self.at(k) not in levels and (
                        k >= len(self.tokens) or self.tokens[k].kind != "number"):
                    return
                k += 1
                if self.at(k) != ",":
                    return
                k += 1
        if self.at(k) == "logic" and self.at(k + 1) in levels:
            k += 2
        elif begin != k:
            return
        if self.at(k) not in ("{", ";", *CLAUSES):
            return
        self.record(left, "level", ", ".join(levels), "proof-only",
                    reason="preview erases universe binders")
        self.replace(left, j)
        if begin != k:
            self.replace(begin, k - 1)

    def erase_generated_drop(self, i: int) -> int | None:
        """A Rattle declaration-only Drop impl requests structural drop.

        Rust already drops fields structurally. Erase only the exact generated
        declaration, not a user's custom destructor or any other impl member.
        """
        j = i + 1
        depth = 0
        trait = None
        while j < len(self.tokens):
            t = self.at(j)
            if t == "{" and depth == 0:
                break
            if t == "<":
                depth += 1
            elif t == ">" and self.at(j - 1) != "-":
                depth -= 1
            elif t == "for" and depth == 0:
                trait = self.at(j - 1)
            if t in ("(", "[", "{"):
                j = self.pairs[j] + 1
            elif t == ";":
                return None
            else:
                j += 1
        if trait != "Drop" or self.at(j) != "{":
            return None
        end = self.pairs[j]
        first = j + 1
        while self.at(first) == "#" and self.at(first + 1) == "[":
            right = self.pairs[first + 1]
            if right != first + 3 or self.at(first + 2) not in ("total", "partial", "never_panics"):
                return None
            first = right + 1
        if [self.at(k) for k in range(first, end)] != ["fn", "drop", "(", "&", "mut", "self", ")", ";"]:
            return None
        # Do not erase a qualified/custom trait or an unsafe/negative impl.
        k = j - 1
        while k > i and self.at(k) != "for":
            k -= 1
        if self.at(k - 2) in (":", "!") or self.at(i - 1) == "unsafe":
            return None
        self.record(i, "drop", "structural destructor", "proof-only",
                    reason="preview uses Rust's implicit structural drop")
        self.replace(i, end)
        return end + 1

    def erase_dyn_drop(self, i: int):
        """Rust always drops a trait object's erased concrete value.

        Rattle's extra affine Drop bound is not a second dispatch interface.
        """
        depth = 0
        j = i + 1
        while j < len(self.tokens):
            t = self.at(j)
            if depth == 0 and t in (">", ",", ")", "]", "}", ";", "=", "{"):
                break
            if t == "<":
                depth += 1
            elif t == ">" and self.at(j - 1) != "-":
                depth -= 1
            elif t in ("(", "["):
                j = self.pairs[j] + 1
                continue
            if depth == 0 and t == "+" and self.at(j + 1) == "Drop" and self.at(j + 2) != ":":
                self.record(j + 1, "drop", "dyn Drop", "proof-only",
                            reason="Rust trait objects have implicit structural drop")
                self.replace(j, j + 1)
            j += 1

    def erase_binder_docs(self, i: int):
        """Binder attributes are not part of Rattle's derived item token tree."""
        j = i + 2
        while j < len(self.tokens):
            if self.at(j) == "#" and self.at(j + 1) == "[":
                end = self.pairs[j + 1]
                if self.at(j + 2) == "doc":
                    self.record(j, "binder-doc", self.source[self.tokens[j].start:self.tokens[end].end])
                    self.replace(j, end)
                j = end + 1
                continue
            if self.tokens[j].kind != "lifetime":
                break
            j += 1
            if self.at(j) != ",":
                break
            j += 1

    def lower_slice_deref(self):
        """Translate directly imported DerefSlice to Rust's Deref<Target=[Elem]>.

        This pass handles a single standard trait, not custom deref coercions.
        It leaves unsupported forms to native type checking.
        """
        imported = False
        for i in range(len(self.tokens) - 5):
            if self.at(i) != "use" or self.at(i+1) not in ("std", "core"):
                continue
            if [self.at(k) for k in range(i+2, i+7)] != [":", ":", "ops", ":", ":"]:
                continue
            j = i + 7
            if self.at(j) == "DerefSlice" and self.at(j+1) == ";":
                imported = True
            elif self.at(j) == "{":
                rest = [self.at(k) for k in range(j+1, self.pairs[j])]
                if "DerefSlice" in rest and "Deref" not in rest and "as" not in rest:
                    imported = True
        if not imported or any(self.at(i) in ("struct", "trait", "type") and self.at(i+1) == "DerefSlice"
                               for i in range(len(self.tokens))):
            return
        for i, token in enumerate(self.tokens):
            if token.text != "DerefSlice":
                continue
            if self.at(i+1) == "<" and self.at(i+2) == "Elem" and self.at(i+3) == "=":
                j = i + 4
                depth = 0
                while j < len(self.tokens):
                    if depth == 0 and self.at(j) in (">", ","):
                        break
                    if self.at(j) == "<":
                        depth += 1
                    elif self.at(j) == ">" and self.at(j-1) != "-":
                        depth -= 1
                    elif self.at(j) in ("(", "[", "{"):
                        j = self.pairs[j]
                    j += 1
                if self.at(j) != ">" or j <= i+4:
                    continue
                value = self.source[self.tokens[i+4].start:self.tokens[j-1].end]
                self.replace(i, j, "Deref<Target = [" + value + "]>")
                self.record(i, "deref-slice", "Deref<Target=[Elem]>")
                continue
            if self.at(i+1) == "for":
                j = i + 2
                while j < len(self.tokens) and self.at(j) not in ("{", ";"):
                    if self.at(j) in ("(", "["):
                        j = self.pairs[j]
                    j += 1
                if self.at(j) != "{":
                    continue
                end = self.pairs[j]
                k = j + 1
                while k < end:
                    if [self.at(k+n) for n in range(3)] == ["type", "Elem", "="]:
                        a = k + 3
                        b = a
                        while b < end and self.at(b) != ";":
                            if self.at(b) in ("(", "[", "{"):
                                b = self.pairs[b]
                            b += 1
                        if b < end and b > a:
                            value = self.source[self.tokens[a].start:self.tokens[b-1].end]
                            self.replace(k, b, "type Target = [" + value + "];")
                        break
                    if self.at(k) in ("{", "(", "["):
                        k = self.pairs[k]
                    k += 1
            self.replace(i, i, "Deref")
            self.record(i, "deref-slice", "Deref")

    def disambiguate_function_pointer_types(self):
        # Rattle recognizes a unit-return function pointer type before a
        # macro's => separator. Rust parses the = as a mistyped return arrow.
        # Only touch local macro invocations that declare such a type fragment,
        # never literal token-tree matchers or invocations of unknown macros.
        macros = set()
        definitions = []
        for i in range(len(self.tokens)):
            if self.at(i) != "macro_rules" or self.at(i+1) != "!" or self.at(i+3) not in ("{", "(", "["):
                continue
            end = self.pairs[i+3]
            definitions.append((i, end))
            matcher = i + 4
            if self.at(matcher) not in ("(", "[", "{"):
                continue
            matcher_end = self.pairs[matcher]
            body = matcher_end + 3
            if [self.at(matcher_end+1), self.at(matcher_end+2)] != ["=", ">"] or self.at(body) not in ("(", "[", "{"):
                continue
            tail = self.pairs[body] + 1
            if self.at(tail) == ";":
                tail += 1
            if tail != end:
                continue
            if any([self.at(j+k) for k in range(5)] == [":", "ty", "=", ">", "$"]
                   for j in range(matcher+1, matcher_end-4)):
                macros.add(self.at(i+2))
        for i in range(len(self.tokens)):
            if (self.at(i) not in macros or self.at(i+1) != "!"
                    or self.at(i+2) not in ("{", "[", "(")
                    or any(a <= i <= b for a,b in definitions)):
                continue
            for j in range(i+3, self.pairs[i+2]):
                if self.at(j) != "fn" or self.at(j+1) != "(":
                    continue
                end = self.pairs[j+1]
                if [self.at(end+1), self.at(end+2)] == ["=", ">"]:
                    self.replace(end, end, ") -> ()")

    def scan(self):
        self.lower_slice_deref()
        self.disambiguate_function_pointer_types()
        i = 0
        while i < len(self.tokens):
            t = self.at(i)
            if t == "for" and self.at(i + 1) == "<":
                self.erase_binder_docs(i)
            if i in self.edits:
                i = self.edits[i][0] + 1
                continue
            if t == "#":
                i = self.attribute(i)
                continue
            if self.rust_file:
                i += 1
                continue
            if t == "dyn" and not self.rust_dialect:
                self.erase_dyn_drop(i)
            if t == "fn":
                self.erase_level_signature(i)
            if t == "impl" and (end := self.erase_generated_drop(i)) is not None:
                i = end
                continue
            if t == "asm" and self.at(i + 1) == "fn":
                self.record(i, "assembly", "asm fn", "proof-only",
                            reason="preview executes its reference Rust body, not machine code")
                self.replace(i, i)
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
                    end = self.pairs[left]
                    for k in range(left + 1, end):
                        if self.at(k) != "#":
                            continue
                        attr = k + 1 + (self.at(k + 1) == "!")
                        if self.at(attr) == "[" and [self.at(attr + n) for n in (2,3,4)] == [":", ":", "skip"]:
                            self.attribute(k)
                    i = end + 1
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
