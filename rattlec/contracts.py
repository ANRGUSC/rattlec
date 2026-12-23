"""Compile a pure, bounded subset of AnTT contracts to checked Rust assertions.

No clause text is spliced into a program. Only parameter names resolved against
the erased signature, tuple indices and parsed decimal constants survive. Values
needed at function entry are copied before the body runs, even in postconditions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


class ProofOnly(Exception):
    """An obligation outside the executable fragment."""


def _parts(text: str) -> list[str]:
    """Split parameters and tuple types without splitting simple nested types."""
    parts = []
    depth = braces = start = 0
    for i, c in enumerate(text):
        # Ignore commas and comparison operators in ghost parameter types.
        if c == "{":
            braces += 1
        elif c == "}":
            braces -= 1
        elif braces:
            continue
        elif c in "([<":
            depth += 1
        elif c in ")]>" and not (c == ">" and i and text[i - 1] == "-"):
            depth -= 1
        elif c == "," and not depth:
            parts.append(text[start:i].strip())
            start = i + 1
    if text[start:].strip():
        parts.append(text[start:].strip())
    return parts


@dataclass(frozen=True)
class Binding:
    ty: str
    rebind: bool = False


def _scope(params: str) -> dict[str, Binding]:
    bindings = {}
    for param in _parts(params):
        arg = re.fullmatch(r"(mut\s+)?([a-zA-Z_]\w*)\s*:\s*(.+)", param, re.S)
        if arg:
            bindings[arg[2]] = Binding(arg[3], bool(arg[1]))
    return bindings


# Increasing priority. In AnTT × is conjunction, not multiplication.
_LEVELS = [
    ("→", "=>"), ("⊎", "||", "∨"), ("×", "&&", "∧"),
    ("≡", "==", "≠", "!=", "<", ">", "≤", "≥", "<=", ">="),
    ("+", "-"), ("*", "/", "%"), ("^",),
]
_PREC = {op: i for i, level in enumerate(_LEVELS, 1) for op in level}
_TOKEN = re.compile(
    r"\s+|«[A-Za-z_]\w*»|[A-Za-z_]\w*|0x[0-9A-Fa-f]+(?:_[0-9A-Fa-f]+)*|[0-9]+|\^|==|=>|!=|<=|>=|&&|\|\||"
    r"[≡≠≤≥<>+*/%\-]ℤ?|[().!¬⊤⊥×∧⊎∨→:ℕ∀∃,\[\]]"
)
_REF = re.compile(r"&\s*(?:'\w+\s+)?(mut\s+)?(.*)", re.S)
_INT = re.compile(r"([ui])(?:8|16|32|64|128|size)")
_CAST = {"nat": "u128", "int": "i128"}


@dataclass(frozen=True)
class Value:
    kind: str
    rust: str

    def typed(self, kind: str) -> str:
        if self.kind == "literal" and kind in _CAST:
            if int(self.rust) >= (1 << (128 if kind == "nat" else 127)):
                raise ProofOnly("integer constant exceeds the runtime domain")
            return self.rust + _CAST[kind]
        if self.kind != kind:
            raise ProofOnly("incompatible operand types")
        return self.rust


def _binary(op: str, a: Value, b: Value) -> Value:
    if _PREC[op.rstrip("ℤ")] <= 3:
        left, right = a.typed("bool"), b.typed("bool")
        if op in _LEVELS[0]:
            return Value("bool", f"(!({left}) || {right})")
        logic = "||" if op in _LEVELS[1] else "&&"
        return Value("bool", f"({left} {logic} {right})")

    kind = a.kind if a.kind != "literal" else b.kind
    if op.endswith("ℤ"):
        kind = "int"
        op = op[:-1]
    elif kind == "literal":
        kind = "nat"
    left, right = a.typed(kind), b.typed(kind)
    if op in _LEVELS[3]:
        cmp = {"≡": "==", "≠": "!=", "≤": "<=", "≥": ">="}.get(op, op)
        return Value("bool", f"({left} {cmp} {right})")
    if kind not in _CAST:
        raise ProofOnly("arithmetic needs integer arguments")
    if op == "^":
        if kind != "nat":
            raise ProofOnly("power requires natural operands")
        exponent = (f'<::core::primitive::u32 as ::core::convert::TryFrom<u128>>::try_from({right})'
                    f'.expect("rattlec: contract exponent out of range")')
        return Value(kind, f'({left}).checked_pow({exponent})'
                     f'.expect("rattlec: contract arithmetic out of range")')
    if op == "-" and kind == "nat":
        return Value(kind, f"({left}).saturating_sub({right})")
    method = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "rem"}[op]
    return Value(kind, f'({left}).checked_{method}({right}).expect("rattlec: contract arithmetic out of range")')


def _length(ty: str, code: str) -> str:
    # Bypass method lookup on user-defined types.
    if ty.startswith("[") and ty.endswith("]"):
        target = "<[_]>"
    elif ty == "str":
        target = "::core::primitive::str"
    elif ty in {"String", "std::string::String"}:
        target = "::std::string::String"
    elif re.fullmatch(r"(?:std::vec::)?Vec\s*<.+>", ty, re.S):
        target = "::std::vec::Vec"
    else:
        raise ProofOnly("length needs a slice, array, str, String or Vec")
    return f"({target}::len(&({code})) as u128)"


class Parser:
    def __init__(self, text: str, scope: dict[str, Binding], post: bool, clause: int,
                 *, invariant: bool = False, line: int = 0):
        self.invariant = invariant
        self.line = line
        self.bound: dict[str, Value] = {}
        self.quantifiers = 0
        self.scope = scope
        self.post = post
        self.clause = clause
        self.snapshots: dict[str, str] = {}
        self.words: list[str] = []
        self.index = 0
        if "--" in text or "//" in text:
            raise ProofOnly("comments in contract")
        pos = 0
        while pos < len(text):
            match = _TOKEN.match(text, pos)
            if not match:
                raise ProofOnly("unsupported AnTT syntax")
            pos = match.end()
            if not match[0].isspace():
                self.words.append(match[0])
                if len(self.words) > 256:
                    raise ProofOnly("runtime expression exceeds 256 tokens")
        self.words.append("")

    def peek(self) -> str:
        return self.words[self.index]

    def take(self) -> str:
        word = self.peek()
        if not word:
            raise ProofOnly("incomplete expression")
        self.index += 1
        return word

    def expect(self, word: str) -> None:
        if self.take() != word:
            raise ProofOnly(f"expected {word}")

    def expression(self, minimum: int = 1) -> Value:
        left = self.atom()
        while (prec := _PREC.get(self.peek().rstrip("ℤ"), 0)) >= minimum:
            op = self.take()
            right = self.expression(prec if prec == 1 or op == "^" else prec + 1)
            left = _binary(op, left, right)
        return left

    def quantified(self, name: str, exists: bool, *, typed=False) -> Value:
        # Require a syntactic finite domain. Do not guess bounds from a predicate.
        if (not name.isidentifier() or name in self.scope or name in self.bound or
                name in {"_", "result", "true", "false", "length", "old", "pos", "get_or"}):
            raise ProofOnly("invalid or shadowing quantifier binder")
        if self.bound:
            raise ProofOnly("nested quantifier exceeds runtime budget")
        if typed and self.peek() == "result":
            return self.payload(name)
        if typed:
            self.expect(name)
        self.expect("<")
        limit = self.expression(5).typed("nat")
        self.expect("," if exists else "→")
        self.quantifiers += 1
        var = f"__rattlec_i_{self.clause}_{self.quantifiers}"
        self.bound[name] = Value("nat", var)
        predicate = self.expression().typed("bool")
        del self.bound[name]
        method = "any" if exists else "all"
        return Value("bool", f'{{ let __rattlec_limit = {limit}; '
                     f'::core::assert!(__rattlec_limit <= 65536u128, '
                     f'"rattlec: quantifier limit exceeded at line {self.line}"); '
                     f'::core::iter::Iterator::{method}(&mut (0u128..__rattlec_limit), '
                     f'|{var}| {predicate}) }}')

    def payload(self, name: str) -> Value:
        """Discharge a constructor implication by matching one natural witness."""
        if not self.post or "result" not in self.scope:
            raise ProofOnly("constructor implication requires a return value")
        self.expect("result")
        self.expect("≡")
        constructor = self.take()
        self.expect(name)
        self.expect("→")
        match = re.fullmatch(r"(?:(?:std|core)::(?:option|result)::)?(Option|Result)\s*<(.+)>",
                             self.scope["result"].ty, re.S)
        if not match:
            raise ProofOnly("expected an Option or Result return type")
        variants = ("Some",) if match[1] == "Option" else ("Ok", "Err")
        fields = _parts(match[2])
        if constructor not in variants or len(fields) != len(variants):
            raise ProofOnly("constructor does not match return type")
        integer = _INT.fullmatch(fields[variants.index(constructor)])
        if not integer or integer[1] != "u":
            raise ProofOnly("natural witness requires an unsigned integer payload")
        self.quantifiers += 1
        self.bound[name] = Value("nat", "(*__rattlec_witness as u128)")
        predicate = self.expression().typed("bool")
        del self.bound[name]
        path = f"::core::{match[1].lower()}::{match[1]}::{constructor}"
        return Value("bool", f'(match &__rattlec_result {{ {path}(__rattlec_witness) => '
                     f'{predicate}, _ => true }})')

    def atom(self) -> Value:
        word = self.take()
        if word in {"∀", "∃"}:
            return self.quantified(self.take(), word == "∃")
        if word == "(":
            if self.words[self.index+1:self.index+4] == [":", "ℕ", ")"]:
                name = self.take()
                self.index += 3
                self.expect("→")
                return self.quantified(name, False, typed=True)
            value = self.expression()
            self.expect(")")
            return value
        if word in {"true", "⊤", "false", "⊥"}:
            return Value("bool", "true" if word in {"true", "⊤"} else "false")
        if word in {"!", "¬"}:
            value = self.expression(4) if word == "¬" else self.atom()
            return Value("bool", f'!({value.typed("bool")})')
        if word == "-" and self.peek().isdecimal():
            n = self.take()
            if len(n) > 39 or int(n) > 1 << 127:
                raise ProofOnly("negative constant exceeds the runtime domain")
            return Value("int", f"(-{int(n)}i128)")
        if word == "pos":
            n = self.take()
            if not n.isdecimal() or len(n) > 39 or int(n) >= 1 << 127:
                raise ProofOnly("pos needs a nonnegative i128 constant")
            return Value("int", f"{int(n)}i128")
        if word.startswith("0x"):
            digits = word[2:].replace("_", "")
            if len(digits) > 32:
                raise ProofOnly("hexadecimal constant exceeds 128 bits")
            return Value("literal", str(int(digits, 16)))
        if word.isdecimal():
            if len(word) > 39:
                raise ProofOnly("integer constant exceeds 128 bits")
            return Value("literal", str(int(word)))
        if word in self.bound:
            return self.bound[word]
        if word == "usize_bits" and word not in self.scope:
            return Value("nat", "(::core::primitive::usize::BITS as u128)")
        if word == "old" and self.peek() == "(":
            self.take()
            value = self.variable(self.take(), old=True)
            self.expect(")")
            return value
        if word == "length":
            parens = self.peek() == "("
            if parens:
                self.take()
            value = self.variable(self.take(), length=True)
            if parens:
                self.expect(")")
            return value
        return self.variable(word)

    def variable(self, name: str, length: bool = False, old: bool = False) -> Value:
        name = name.strip("«»")
        if name not in self.scope:
            raise ProofOnly(f"unresolved or ghost name {name}")
        binding = self.scope[name]
        ty = binding.ty
        result = name == "result" and self.post
        code = "__rattlec_result" if result else name
        if old and (result or not self.post or self.invariant):
            raise ProofOnly("old requires a parameter in a postcondition")
        if self.invariant and binding.rebind:
            raise ProofOnly("invariant needs a stable parameter")
        at_exit = result or (self.invariant and self.post)
        ref = _REF.fullmatch(ty)
        if ref:
            ty = ref[2].strip()
            code = f"(*{code})"
        while self.peek() == ".":
            self.take()
            part = self.take()
            if part == "len":
                if length:
                    raise ProofOnly("duplicate length projection")
                self.expect("(")
                self.expect(")")
                length = True
                break
            if part in {"now", "new", "old"} and ref:
                if old or (self.invariant and part != "now"):
                    raise ProofOnly("conflicting temporal projections")
                if part == "new":
                    if not (ref[1] and self.post and not binding.rebind and not result):
                        raise ProofOnly("new requires a stable mutable reference at exit")
                    at_exit = True
                elif (part == "now" and ref[1]) or (part == "old" and (not ref[1] or result)):
                    raise ProofOnly("invalid temporal projection")
                ref = None
            elif part.isdecimal() and len(part) <= 6 and ty.startswith("(") and ty.endswith(")"):
                fields = _parts(ty[1:-1])
                idx = int(part)
                if idx >= len(fields):
                    raise ProofOnly("tuple index out of bounds")
                ty = fields[idx]
                code = f"({code}).{idx}"
            else:
                raise ProofOnly(f"unsupported projection .{part}")
        if self.peek() == "[":
            if old:
                raise ProofOnly("use a sequence projection such as x.old[i]")
            if length:
                raise ProofOnly("length of indexed value is unsupported")
            self.take()
            index = self.expression().typed("nat")
            self.expect("]")
            ty, code = self.element(ty, code, at_exit, index)
            at_exit = True
        if length:
            kind, code = "nat", _length(ty, code)
        elif (integer := _INT.fullmatch(ty)):
            kind = "nat" if integer[1] == "u" else "int"
            code = f"({code} as {_CAST[kind]})"
        elif ty == "bool":
            kind = "bool"
        else:
            raise ProofOnly("unsupported value type")
        if self.post and not at_exit:
            code = self.snapshots.setdefault(code, f"__rattlec_old_{self.clause}_{len(self.snapshots)}")
        return Value(kind, code)

    def element(self, ty: str, code: str, at_exit: bool, index: str) -> tuple[str, str]:
        match = re.fullmatch(r"\[\s*(\w+)\s*(?:;[^;]+)?\]|(?:std::vec::)?Vec\s*<\s*(\w+)\s*>", ty)
        item = (match[1] or match[2]) if match else ""
        if not (_INT.fullmatch(item) or item == "bool"):
            raise ProofOnly("indexing needs a primitive slice, array or Vec")
        if self.post and not at_exit:
            # Snapshot the sequence, never a possibly out-of-scope index.
            raw = (f'{{ let __rattlec_slice: &[::core::primitive::{item}] = &({code}); '
                   f'::core::assert!(__rattlec_slice.len() <= 65536, '
                   f'"rattlec: snapshot limit exceeded at line {self.line}"); '
                   f'__rattlec_slice.to_vec() }}')
            code = self.snapshots.setdefault(raw, f"__rattlec_old_{self.clause}_{len(self.snapshots)}")
        idx = (f'<::core::primitive::usize as ::core::convert::TryFrom<u128>>::try_from({index})'
               f'.expect("rattlec: index too large at line {self.line}")')
        return item, (f'(*<[_]>::get(&({code}), {idx})'
                      f'.expect("rattlec: index out of bounds at line {self.line}"))')

    def assertion(self) -> str:
        value = self.expression()
        if self.peek():
            raise ProofOnly("unsupported AnTT application or trailing tokens")
        return value.typed("bool")


def instrument(body: str, params: str, clauses: list[dict], return_type: str | None = None,
               *, context: str = "fn") -> str:
    """Insert entry and normal-return checks, reporting all erasures in-place."""
    scope = _scope(params)
    before, after = [], []
    for index, clause in enumerate(clauses):
        kind = clause["kind"]
        if kind not in {"requires", "ensures", "invariant"}:
            if kind in {"total_if", "panics_only_if", "canceled", "spec", "requires*", "ensures*", "always"}:
                clause.update(status="proof-only", reason="not an entry or return predicate")
            continue
        invariant = kind == "invariant"
        line = int(clause.get("line", 0))
        clause.pop("guard", None)
        try:
            if clause.get("name") == "io":
                raise ProofOnly("IO history requires proof")
            if context == "const":
                raise ProofOnly("const evaluation is not a runtime assertion site")
            if any(name.startswith("__rattlec_") for name in scope):
                raise ProofOnly("reserved instrumentation binding")
            if kind != "requires" and "result" in scope:
                raise ProofOnly("ambiguous result binding")
            # Commit only after BOTH halves of a boundary invariant parse.
            plans = []
            for post in ([False, True] if invariant else [kind == "ensures"]):
                env = dict(scope)
                if post and return_type and not invariant:
                    env["result"] = Binding(return_type.strip())
                parser = Parser(clause["text"], env, post, index, invariant=invariant, line=line)
                expr = parser.assertion()
                phase = (" on return" if post else " on entry") if invariant else ""
                check = f'::core::assert!({expr}, "rattlec: {kind} failed at line {line}{phase}");'
                plans.append((post, check, parser))
        except ProofOnly as e:
            clause.update(status="proof-only", reason=str(e))
            continue
        for post, check, parser in plans:
            for raw, name in parser.snapshots.items():
                before.append(f"let {name} = {raw};")
            (after if post else before).append(check)
        site = {"requires": "entry", "ensures": "normal-return",
                "invariant": "entry-and-normal-return"}[kind]
        clause.pop("reason", None)
        clause.update(status="runtime", guard=dict(site=site, snapshots=len(parser.snapshots),
                                                  quantifiers=parser.quantifiers))
    if after:
        # A closure ensures that both explicit return and ? visit the epilogue.
        value = f"(async {{{body}}}).await" if context == "async" else f"(|| {{{body}}})()"
        body = f"let __rattlec_result = {value}; {' '.join(after)} __rattlec_result"
    return " ".join(before + [body])
