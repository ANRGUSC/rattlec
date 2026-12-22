"""Lower a restricted, sequentially consistent two-worker program to PC machines.

Input is Rattle source before runtime path adaptation. A PC is a zero-based
index into the worker's code, or -1 on return. Each step is one shared action,
including a failed CAS. Empty infinite local loops have a silent self-loop.
The interpreter chooses the finite abstraction of integer values.
"""
from __future__ import annotations

from collections import deque
import re

from .frontend import erase
from .lexer import matching, tokenize

MAX_REPEAT = 1024
MAX_STEPS = 16384


class Parser:
    def __init__(self, source: str, filename: str):
        self.filename = filename
        rust, metadata = erase(source, filename)
        for row in metadata:
            if row["status"] == "runtime":
                self.error("runtime contract checks are outside the atomic model", row["line"])
        self.tokens = tokenize(rust, filename)
        self.pairs = matching(self.tokens, filename)
        self.pos = 0
        self.initial: dict[str, int] = {}
        self.constants: dict[str, int] = {}
        self.functions: dict[str, int] = {}
        self.locals: set[str] = set()

    def line(self):
        if not self.tokens:
            return 1
        return self.tokens[min(self.pos, len(self.tokens)-1)].line

    def error(self, message, line=None):
        raise ValueError(f"{self.filename}:{line or self.line()}: atomic model: {message}")

    def peek(self):
        return self.tokens[self.pos].text if self.pos < len(self.tokens) else "<end>"

    def accept(self, text):
        if self.peek() != text:
            return False
        self.pos += 1
        return True

    def expect(self, *words):
        for word in words:
            if not self.accept(word):
                self.error(f"expected {word!r}, found {self.peek()!r}")

    def ident(self):
        if self.pos >= len(self.tokens) or self.tokens[self.pos].kind != "ident":
            self.error(f"expected identifier, found {self.peek()!r}")
        name = self.peek()
        self.pos += 1
        return name

    def integer(self):
        word = self.peek()
        if word in self.constants:
            self.pos += 1
            return self.constants[word]
        m = re.fullmatch(r"([0-9][0-9_]*)(?:u8|u32|usize)?", word)
        if not m or len(m[1].replace("_", "")) > 10:
            self.error(f"expected unsigned numeric constant, found {word!r}")
        n = int(m[1].replace("_", ""))
        if n >= 2**32:
            self.error("constant exceeds u32")
        self.pos += 1
        return n

    def atom(self):
        if self.peek() in self.locals:
            return self.ident()
        if self.accept("("):
            val = self.value()
            self.expect(")")
            return val
        return self.integer()

    def value(self):
        x = self.atom()
        while self.accept("+"):
            x = {"add": [x, self.atom()]}
        return x

    def ordering(self):
        if self.accept("Ordering"):
            self.expect(":", ":")
        if not self.accept("SeqCst"):
            self.error("only SeqCst atomics are supported")

    def atomic(self, operations):
        line = self.line()
        var = self.ident()
        if var not in self.initial:
            self.error(f"expected static AtomicU32, found {var!r}", line)
        self.expect(".")
        op = self.ident()
        if op not in operations:
            self.error(f"unsupported atomic operation {op!r} in this context", line)
        self.expect("(")
        data = dict(op=op, var=var, line=line)
        if op == "compare_exchange":
            data.update(op="cas", expected=self.value())
            self.expect(",")
        if op != "load":
            data["value"] = self.value()
            self.expect(",")
        self.ordering()
        if op == "compare_exchange":
            self.expect(",")
            self.ordering()
        self.accept(",")
        self.expect(")")
        return data

    def condition(self):
        if self.peek() in self.locals:
            line = self.line()
            left = self.value()
            invert = self.accept("!")
            if not invert:
                self.expect("=")
            self.expect("=")
            return dict(op="eq", expected=left, value=self.value(), line=line), invert
        invert = self.accept("!")
        action = self.atomic({"compare_exchange"})
        self.expect(".")
        if self.accept("is_err"):
            invert = not invert
        else:
            self.expect("is_ok")
        self.expect("(", ")")
        return action, invert

    def block(self, depth=0):
        if depth > 64:
            self.error("blocks nested too deeply")
        self.expect("{")
        outer = self.locals.copy()
        body = []
        while not self.accept("}"):
            line = self.line()
            head = self.peek()
            if self.accept(";"):
                continue
            if self.accept("loop"):
                node = dict(op="loop", line=line, body=self.block(depth + 1))
            elif self.accept("for"):
                self.expect("_", "in")
                start = self.integer()
                self.expect(".", ".")
                inclusive = self.accept("=")
                count = max(0, self.integer() + inclusive - start)
                if count > MAX_REPEAT:
                    self.error(f"for-loop exceeds {MAX_REPEAT} iterations", line)
                node = dict(op="repeat", count=count, line=line, body=self.block(depth + 1))
            elif head in ("if", "while"):
                self.pos += 1
                action, invert = self.condition()
                node = dict(op=head, line=line, action=action, invert=invert,
                            body=self.block(depth + 1), otherwise=[])
                if head == "if" and self.accept("else"):
                    node["otherwise"] = self.block(depth + 1)
            else:
                node = self.statement()
                if not self.accept(";") and self.peek() != "}":
                    self.error("expected ';' or end of block")
            body.append(node)
        self.locals = outer
        return body

    def statement(self):
        line = self.line()
        if self.peek() in ("break", "continue", "return"):
            op = self.ident()
            if op == "return" and self.peek() not in (";", "}"):
                self.integer()
            return dict(op=op, line=line)
        if self.accept("let"):
            name = self.ident()
            if self.accept(":"):
                self.expect("u32")
            self.expect("=")
            if name == "_":
                return self.atomic({"fetch_add", "store", "swap"})
            if name in self.locals or name in self.constants or name in self.initial:
                self.error(f"shadowed binding {name!r}", line)
            action = self.atomic({"load", "swap", "fetch_add"})
            self.locals.add(name)
            return dict(action, dest=name)
        if self.peek() in self.functions and self.peek() != "main":
            name = self.ident()
            self.expect("(", ")")
            return dict(op="call", name=name, line=line)
        if self.peek() in self.initial:
            return self.atomic({"store", "fetch_add", "swap"})
        if self.pos < len(self.tokens) and self.tokens[self.pos].kind == "number":
            self.integer()
            if self.peek() != "}":
                self.error("only a constant tail result is supported")
            return dict(op="return", line=line)
        self.error(f"unsupported worker statement starting at {self.peek()!r}")

    def worker(self, default):
        self.locals = set()
        self.accept("move")
        if self.accept("|"):
            self.expect("|")
            body = self.block() if self.peek() == "{" else [self.statement()]
        else:
            line, name = self.line(), self.ident()
            if name not in self.functions or name == "main":
                self.error(f"unknown worker {name!r}", line)
            body = [dict(op="call", name=name, line=line)]
        name = body[0]["name"] if len(body) == 1 and body[0]["op"] == "call" else default
        return name, body

    def main(self):
        self.pos = self.functions["main"]
        self.expect("{")
        if self.accept("std"):
            self.expect(":", ":")
        self.expect("thread", ":", ":", "join", "(")
        left = self.worker("left")
        self.expect(",")
        right = self.worker("right")
        self.accept(",")
        self.expect(")", ";")
        if self.peek() != "}":
            self.accept("return")
            self.integer()
            self.accept(";")
        self.expect("}")
        return left, right

    def imports(self):
        self.expect("std", ":", ":")
        if self.accept("thread"):
            self.expect(";")
            return
        self.expect("sync", ":", ":", "atomic", ":", ":")
        grouped = self.accept("{")
        while True:
            if self.accept("Ordering"):
                if self.accept(":"):
                    self.expect(":", "SeqCst")
            elif not (self.accept("AtomicU32") or self.accept("*")):
                self.error("only standard atomic and thread imports are supported")
            if not grouped or not self.accept(",") or self.peek() == "}":
                break
        if grouped:
            self.expect("}")
        self.expect(";")

    def parse(self):
        # Index bodies first. A helper may come after either caller in source.
        while self.pos < len(self.tokens):
            if self.accept("use"):
                self.imports()
                continue
            self.accept("pub")
            kind, name = self.ident(), self.ident()
            if name in self.functions or name in self.initial or name in self.constants:
                self.error(f"duplicate item {name!r}")
            if kind == "static":
                self.expect(":", "AtomicU32", "=", "AtomicU32", ":", ":", "new", "(")
                self.initial[name] = self.integer()
                self.expect(")", ";")
            elif kind == "const":
                self.expect(":")
                if self.ident() not in ("u32", "usize", "u8"):
                    self.error("expected integer constant")
                self.expect("=")
                self.constants[name] = self.integer()
                self.expect(";")
            elif kind == "fn":
                self.expect("(", ")")
                if self.accept("-"):
                    self.expect(">")
                    if self.accept("("):
                        self.expect(")")
                    elif self.ident() not in ("u8", "u32"):
                        self.error("only unit or unsigned worker results are supported")
                if self.peek() != "{":
                    self.error("expected function body")
                self.functions[name] = self.pos
                self.pos = self.pairs[self.pos] + 1
            else:
                self.error(f"unsupported top-level item {kind!r}")
        if "main" not in self.functions:
            self.error("missing main")
        helpers = {}
        for name, pos in self.functions.items():
            if name != "main":
                self.pos = pos
                self.locals = set()
                helpers[name] = self.block()
        threads = []
        for name, body in self.main():
            if threads and threads[0]["name"] == name:
                name += "_2"
            threads.append(Machine(helpers, self.error).build(name, body))
        return dict(initial=self.initial, threads=threads)


class Machine:
    """Compile a sequence backwards with explicit fall-through and loop targets."""

    def __init__(self, helpers, error):
        self.helpers = helpers
        self.error = error
        self.code = []
        self.budget = MAX_STEPS

    def add(self, op):
        self.code.append(op)
        return len(self.code) - 1

    @staticmethod
    def scoped(action, stack):
        """Inlining a helper must not overwrite a same-named caller local."""
        if len(stack) == 1:
            return action.copy()

        def rename(value):
            if isinstance(value, str):
                return f"{stack[-1]}::{value}"
            if isinstance(value, dict):
                return {"add": [rename(x) for x in value["add"]]}
            return value

        return {k: rename(v) if k in ("dest", "expected", "value") else v
                for k, v in action.items()}

    def sequence(self, body, after, ret, stack, targets=None):
        self.budget -= 1 + len(body)
        if self.budget < 0 or len(stack) > 64:
            self.error("model expansion limit exceeded")
        pc = after
        for stmt in reversed(body):
            op, line = stmt["op"], stmt["line"]
            if op == "return":
                pc = ret
            elif op in ("break", "continue"):
                if targets is None:
                    self.error(f"{op} outside a loop", line)
                pc = targets[op]
            elif op == "call":
                name = stmt["name"]
                if name in stack:
                    self.error(f"recursive call to {name!r}", line)
                pc = self.sequence(self.helpers[name], pc, pc, (*stack, name))
            elif op == "repeat":
                end = pc
                for _ in range(stmt["count"]):
                    pc = self.sequence(stmt["body"], pc, ret, stack,
                                       {"break": end, "continue": pc})
            elif op == "loop":
                # The back edge is a forward reference. Resolve the temporary
                # jump during compact(), retaining a real silent divergence.
                back = self.add(dict(op="skip", line=line))
                pc = self.sequence(stmt["body"], back, ret, stack,
                                   {"break": pc, "continue": back})
                self.code[back]["next"] = pc
            elif op in ("if", "while"):
                branch = self.add(self.scoped(stmt["action"], stack))
                falls = branch if op == "while" else pc
                inner = {"break": pc, "continue": branch} if op == "while" else targets
                yes = self.sequence(stmt["body"], falls, ret, stack, inner)
                no = self.sequence(stmt["otherwise"], pc, ret, stack, targets)
                if stmt["invert"]:
                    yes, no = no, yes
                self.code[branch].update(ok=yes, fail=no)
                pc = branch
            else:
                pc = self.add(dict(self.scoped(stmt, stack), next=pc))
        return pc

    def compact(self, entry):
        """Resolve jumps and assign PCs in reachability order, starting at zero."""
        renumber = {-1: -1}
        queue = deque()
        code = []

        def reach(pc):
            seen = set()
            while pc >= 0 and self.code[pc]["op"] == "skip":
                if pc in seen:
                    self.code[pc]["next"] = pc
                    break
                seen.add(pc)
                pc = self.code[pc]["next"]
            if pc not in renumber:
                renumber[pc] = len(renumber) - 1
                queue.append(pc)
            return renumber[pc]

        entry = reach(entry)
        while queue:
            action = self.code[queue.popleft()].copy()
            for key in ("next", "ok", "fail"):
                if key in action:
                    action[key] = reach(action[key])
            code.append(action)
        return entry, code

    def build(self, name, body):
        root = None
        if len(body) == 1 and body[0]["op"] == "call":
            root = body[0]["name"]
            body = self.helpers[root]
        entry, code = self.compact(self.sequence(body, -1, -1, (root,)))
        return dict(name=name, entry=entry, code=code)


def lower(source: str, filename: str = "<input>") -> dict:
    """Build two JSON-compatible machines. Unsupported constructs reject the model."""
    try:
        return Parser(source, str(filename)).parse()
    except RecursionError:
        raise ValueError(f"{filename}: atomic model: nesting limit exceeded") from None
