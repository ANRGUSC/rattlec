"""Translate selected, argument-free Rattle MIR functions to SeqCst PC machines.

A worker starts with no locals. Propagate symbolic words through pure CFG
instructions until the next shared event, retaining the pre-step word for
used reads. A CAS has two distinct continuations. No source is consulted.
"""
from __future__ import annotations

from .atomic_ir import MAX_STEPS, Machine
from .mir_codec import COMPILER


def item(path):
    """Pinned compiler/base/src/item.rt, ItemId::root and child."""
    h = 0xcbf29ce484222325
    for part in path.split("::"):
        for byte in part.encode() + b"\xff":
            h = ((h ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return f"{h:016x}"


ATOMIC = "core::sync::atomic::"
PLAIN = ATOMIC + "plain::impl-Atomic-u32"
RESULT = "core::result::impl-Result-T-E::"
OPERATIONS = {
    item(PLAIN + "::load"): "load",
    item(PLAIN + "::store"): "store",
    item(PLAIN + "::swap"): "swap",
    item(PLAIN + "-2::fetch_add"): "fetch_add",
    item(ATOMIC + "updates::impl-Atomic-u32-2::compare_exchange"): "cas",
    item(RESULT + "is_ok"): "is_ok",
    item(RESULT + "is_err"): "is_err",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unpack(value, kind):
    require(value["kind"] == kind, f"expected {kind}, found {value['kind']}")
    return value["args"]


def named(ty, terms):
    index, = unpack(ty, "Term")
    return unpack(terms[index], "Named")


def u32(ty):
    subtype, = unpack(ty, "Int")
    unpack(subtype, "U32")


def statics(analysis):
    words = {}
    for decl in analysis["declarations"]:
        if decl["declaration"]["kind"] != "Static":
            continue
        static, = unpack(decl["declaration"], "Static")
        # Compiler-generated constants for other functions do not participate.
        # StaticPointer below rejects references outside the word map.
        if not static["writable"]:
            continue
        terms = static["terms"]
        kind, params = named(static["ty"], terms)
        require(kind == item(ATOMIC + "plain::Atomic"), "expected a static atomic")
        param, = params
        ty, = unpack(terms[param], "Type")
        u32(ty)
        initial = static["initial"]
        # Atomic(UnsafeCell(value))
        for _ in range(2):
            _, tag, fields = unpack(initial, "Aggregate")
            require(tag == 0, "unexpected atomic initializer")
            initial, = fields
        scalar, bits = unpack(initial, "Scalar")
        u32(scalar)
        require(0 <= bits < 2**32, "invalid u32 initializer")
        name = decl["name"].split("::")[-1]
        require(name not in {n for n, _ in words.values()}, "ambiguous static name")
        words[static["id"]] = (name, bits)
    return words


def copies(tree):
    if isinstance(tree, dict):
        if tree.get("kind") == "Copy":
            yield tree["args"][0]
        else:
            yield from copies(list(tree.values()))
    elif isinstance(tree, list):
        for field in tree:
            yield from copies(field)


def mentions(value, register):
    if isinstance(value, tuple):
        return any(mentions(part, register) for part in value)
    return value == register


def word(value):
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        return value
    if isinstance(value, tuple) and value[0] == "add":
        return {"add": [word(x) for x in value[1:]]}
    raise ValueError(f"expected u32 value, got {value}")


class Worker:
    def __init__(self, fn, words):
        self.fn = fn
        self.words = words
        self.nodes = {n["id"]: n for n in fn["nodes"]}
        self.used = set(copies([n["args"] for n in fn["nodes"]]))
        self.machine = Machine({}, None)
        # Live-out data is part of the memo key. Dead temporaries from a
        # previous iteration must not split a loop header into two states.
        self.live = {pc: set() for pc in self.nodes}
        changed = True
        while changed:
            changed = False
            for pc, n in reversed(self.nodes.items()):
                live = set().union(*(self.live[t] for t in n["successors"]))
                if n["kind"] in ("Assign", "Call", "WithStorage"):
                    live.discard(n["args"][0])
                live.update(copies(n["args"]))
                if live != self.live[pc]:
                    self.live[pc] = live
                    changed = True
        self.memo = {}
        self.steps = 0

    def run(self, name):
        require(self.fn["has_body"] and not self.fn["generics"]["parameter_count"],
                "expected a concrete MIR worker body")
        require(not self.fn["parameters"], "worker parameters are unsupported")
        pc = self.fn["entry"]
        try:
            entry, code = self.machine.compact(self.walk(pc, {}))
            return dict(name=name, entry=entry, code=code)
        except (ValueError, KeyError, IndexError, TypeError, RecursionError) as e:
            raise ValueError(f"{name} MIR offset {getattr(self, 'offset', '?')}: {e}") from e

    def operand(self, op, env):
        if op["kind"] == "Copy":
            slot, = op["args"]
            require(slot in env, f"uninitialized local {slot}")
            return env[slot]
        ty, bits = unpack(op, "Constant")
        if ty["kind"] == "Unit":
            return ()
        if ty["kind"] == "Bool":
            require(bits in (0, 1), "invalid boolean")
            return bool(bits)
        if ty["kind"] == "Int" and ty["args"][0]["kind"] == "I32":
            require(0 <= bits < 2**31, "expected nonnegative loop counter")
            return ("counter", bits)
        u32(ty)
        return bits

    def assign(self, rhs, env):
        kind, args = rhs["kind"], rhs["args"]
        if kind == "StaticPointer":
            require(args[0] in self.words, f"unsupported static reference {args[0]}")
            return ("static", self.words[args[0]][0])
        if kind == "AddressOf":
            place, = args
            require(not place["projections"], "projected address")
            return self.operand(place["pointer"], env)
        if kind == "Operand":
            return self.operand(args[0], env)
        if kind == "Construct":
            ty, tag, fields = args
            name, _ = named(ty, self.fn["generics"]["terms"])
            require(name == item(ATOMIC + "Ordering") and tag == 4 and not fields,
                    "only SeqCst ordering is supported")
            return ("SeqCst",)
        if kind == "Binary":
            op, ty, x, y = args
            a, b = self.operand(x, env), self.operand(y, env)
            if ty["kind"] == "Int" and ty["args"][0]["kind"] == "I32":
                require(a[0] == b[0] == "counter", "nonconstant loop bound")
                if op["kind"] == "Lt":
                    return a[1] < b[1]
                if op["kind"] == "Add" and a[1] + b[1] < 2**31:
                    return ("counter", a[1] + b[1])
                raise ValueError("unsupported counter arithmetic")
            u32(ty)
            if op["kind"] == "Add":
                mode, = op["args"]
                require(mode["kind"] in ("Strict", "Wrapping"), "unsupported addition")
                return ("add", a, b)
            if op["kind"] in ("Eq", "Ne"):
                return (op["kind"], a, b)
        raise ValueError(f"unsupported MIR rvalue {rhs}")

    def walk(self, pc, env):
        while True:
            self.steps += 1
            require(self.steps <= MAX_STEPS, "MIR worker expansion limit")
            n = self.nodes[pc]
            self.offset = n["offset"]
            kind, args, targets = n["kind"], n["args"], n["successors"]
            origin = dict(function=self.fn["id"], offset=self.offset)
            if kind == "Return":
                return -1
            if kind == "Cond":
                cond = self.operand(args[0], env)
                yes, no = targets
                if isinstance(cond, bool):
                    pc = yes if cond else no
                    continue
                op, a, b = cond
                require(op in ("Eq", "Ne"), "unsupported comparison")
                if op == "Ne":
                    yes, no = no, yes
                cmd = dict(op="eq", expected=word(a), value=word(b), **origin)
                return self.branch(pc, env, cmd, yes, no)
            after, = targets
            if kind == "Assign":
                slot, rhs = args
                env[slot] = self.assign(rhs, env)
            elif kind == "WithStorage":
                slot, ty = args
                ty_id, _ = named(ty, self.fn["generics"]["terms"])
                require(ty_id == item("core::result::Result"), "unsupported stack allocation")
                env[slot] = ("stack", slot)
                env.pop(("cell", slot), None)
            elif kind == "Store":
                place, source = args
                pointer = self.operand(place["pointer"], env)
                require(not place["projections"] and pointer[0] == "stack", "unsupported store")
                result = self.operand(source, env)
                require(result[0] == "result", "expected CAS result")
                env[("cell", pointer[1])] = result
            elif kind == "Call":
                slot, target, operands = args
                callee, _ = unpack(target, "Function")
                require(callee in OPERATIONS, f"unsupported MIR call {callee}")
                op = OPERATIONS[callee]
                values = [self.operand(x, env) for x in operands]
                if op in ("is_ok", "is_err"):
                    address, = values
                    require(address[0] == "stack", "expected result address")
                    result = env[("cell", address[1])]
                    require(result[0] == "result", "expected CAS result")
                    env[slot] = result[1] == (op == "is_ok")
                else:
                    pointer, *params = values
                    require(pointer[0] == "static", "expected atomic pointer")
                    cmd = dict(op=op, var=pointer[1], **origin)
                    count = 2 if op == "cas" else 1
                    require(params[-count:] == [("SeqCst",)] * count, "expected SeqCst")
                    data = params[:-count]
                    if op == "cas":
                        expected, value = data
                        cmd.update(expected=word(expected), value=word(value))
                        return self.branch(pc, env, cmd, after, after, slot)
                    if op != "load":
                        value, = data
                        cmd.update(value=word(value))
                    else:
                        require(not data, "unexpected load argument")
                    if op != "store" and slot in self.used:
                        cmd["dest"] = f"r{pc}"
                        for other in self.live[after] - {slot}:
                            require(not mentions(env.get(other), cmd["dest"]),
                                    "loop-carried read alias")
                        env[slot] = cmd["dest"]
                    else:
                        env[slot] = ()
                    return self.branch(pc, env, cmd, after)
            elif kind not in ("Block", "Loop", "Exit"):
                raise ValueError(f"unsupported MIR statement {kind}")
            pc = after

    def branch(self, pc, env, cmd, yes, no=None, slot=None):
        # Memoize the symbolic inputs to each instruction. Never equate
        # paths that carry different data into a later store.
        live = self.live[yes].copy()
        if no is not None:
            live.update(self.live[no])
        live.discard(slot)
        keep = {i: env[i] for i in live if i in env}
        for v in list(keep.values()):
            if isinstance(v, tuple) and v and v[0] == "stack":
                cell = ("cell", v[1])
                keep[cell] = env.get(cell)
        key = (pc, frozenset(keep.items()), repr(cmd))
        if key in self.memo:
            return self.memo[key]
        index = self.memo[key] = self.machine.add(cmd)
        if no is None:
            cmd["next"] = self.walk(yes, env)
        else:
            left, right = env.copy(), env.copy()
            if slot is not None:
                left[slot], right[slot] = ("result", True), ("result", False)
            cmd["ok"] = self.walk(yes, left)
            cmd["fail"] = self.walk(no, right)
        return index


def straight_line(fn):
    nodes = fn["nodes"]
    require(fn["has_body"] and nodes and fn["entry"] == 0, "expected a body")
    for i, n in enumerate(nodes):
        last = i == len(nodes) - 1
        require(n["successors"] == ([] if last else [i + 1]) and
                (n["kind"] == "Return") == last, "expected straight-line MIR")
    return nodes


def joined(analysis):
    """Follow the join operands through FnOnce witnesses to worker bodies."""
    functions = {f["id"]: f for f in analysis["functions"]}
    declarations = {d["id"]: d["declaration"] for d in analysis["declarations"]}
    crate, = {row["crate"] for row in analysis["own"]}
    main = functions[item(crate + "::main")]
    require(main["name"] == crate + "::main", "expected root main")
    terms = main["generics"]["terms"]
    closures = {}
    workers = []
    for n in straight_line(main):
        if n["kind"] == "Assign":
            slot, rhs = n["args"]
            if rhs["kind"] == "Operand":
                unpack(rhs["args"][0], "Constant")
                closures.pop(slot, None)
            else:
                ty, tag, fields = unpack(rhs, "Construct")
                require(not tag and not fields, "captured closure")
                closures[slot], = unpack(ty, "Term")
        elif n["kind"] == "Call":
            _, target, operands = n["args"]
            callee, params = unpack(target, "Function")
            require(not workers and callee == item("std::thread::join"),
                    "expected exactly one std::thread::join")
            require(len(params) == 6 and len(operands) == 2, "unexpected join signature")
            for i, operand in enumerate(operands):
                local, = unpack(operand, "Copy")
                ty, = unpack(params[2+i], "Known")
                require(closures[local] == ty, "join closure type mismatch")
                witness, = unpack(params[4+i], "Known")
                impl_id, _ = unpack(terms[witness], "Impl")
                impl, = unpack(declarations[impl_id], "Impl")
                method, = impl["methods"]
                closure = functions[method["function"]]
                closure_type, _ = unpack(terms[ty], "Named")
                owner, _ = unpack(impl["generics"]["terms"][impl["parts"][0]], "Named")
                require(owner == closure_type, "closure witness mismatch")
                call, ret = straight_line(closure)
                require(call["kind"] == "Call" and ret["kind"] == "Return"
                        and not call["args"][2], "expected a zero-argument worker call")
                workers.append(functions[call["callee"]]["name"].split("::")[-1])
        elif n["kind"] != "Return":
            raise ValueError(f"unsupported main statement {n['kind']}")
    return workers


def lower_mir(analysis, workers=None):
    require(analysis["compiler"] == COMPILER, "unsupported Rattle MIR compiler")
    for table in ("functions", "declarations"):
        ids = [x["id"] for x in analysis[table]]
        require(len(ids) == len(set(ids)), f"duplicate MIR IDs in {table}")
    try:
        return _lower(analysis, joined(analysis) if workers is None else workers)
    except (KeyError, IndexError, TypeError, RecursionError) as exc:
        raise ValueError(f"unsupported MIR shape: {exc}") from exc


def _lower(analysis, workers):
    require(workers, "select one or more MIR worker functions")
    words = statics(analysis)
    machines = []
    for name in workers:
        candidates = [f for f in analysis["functions"] if f["name"].split("::")[-1] == name]
        require(len(candidates) == 1, f"missing or ambiguous MIR worker {name!r}")
        label = name
        while label in {m["name"] for m in machines}:
            label += "_2"
        machines.append(Worker(candidates[0], words).run(label))
    return dict(initial=dict(sorted(words.values())), threads=machines)
