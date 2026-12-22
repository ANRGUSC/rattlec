"""Read Rattle's checksummed bodies container and packed MIR. Trusted inputs only."""
import re
import struct

from .mir_schema import ENUMS, STRUCTS


# compiler/cli/source-hash from the pinned x86_64-linux bootstrap.
COMPILER = "178810e5606b0129"


class MirError(ValueError):
    """A damaged or unsupported bodies file."""


def checksum(payload):
    """Rattle compiler/encoding/src/checksum.rt, including the last padded block."""
    multiplier = 0x8F3AD52C69E41B7D
    mask = (1 << 64) - 1

    def mix(state, word):
        bits = state ^ (word * 0xD6B14C937E25A8F7 & mask)
        return ((bits << 29 | bits >> 35) * multiplier) & mask

    lanes = [multiplier] * 4
    padded = payload + bytes(32 - len(payload) % 32)
    for block in struct.iter_unpack("<4Q", padded):
        lanes = list(map(mix, lanes, block))
    value = len(payload)
    for lane in lanes:
        value = mix(value, lane)
    return value


class Reader:
    def __init__(self, data, start=0, end=None):
        self.data = data
        self.pos = start
        self.end = len(data) if end is None else end

    def require(self, ok, message):
        if not ok:
            raise MirError(f"MIR byte {self.pos}: {message}")

    def take(self, size):
        start = self.pos
        self.require(0 <= size <= self.end - start, "invalid length or truncated file")
        self.pos += size
        return self.data[start:self.pos]

    def number(self, width=4):
        return int.from_bytes(self.take(width), "little")

    def flag(self):
        value = self.number(1)
        self.require(value <= 1, "invalid option or boolean")
        return bool(value)

    def compact(self):
        first = self.number(1)
        if first < 255:
            return first
        value = self.number()
        self.require(value >= 255, "noncanonical length or integer")
        return value

    def text(self):
        return self.take(self.compact()).decode("utf8")

    def done(self):
        self.require(self.pos == self.end, "trailing bytes")

    def sub(self, size, *, checked=False):
        start = self.pos
        data = self.take(size)
        if checked:
            self.require(size >= 8 and checksum(data[:-8]) == int.from_bytes(data[-8:], "little"),
                         "checksum mismatch")
        return Reader(self.data, start, self.pos - (8 if checked else 0))

    def packed(self, ty):
        """Pack and Encode use different list and integer encodings."""
        if ty.startswith("*"):
            count = self.compact()
            if not count:
                return []
            parts = self.sub(self.number())
            parts.require(1 < count <= 1 + parts.end - parts.pos, "invalid packed count")
            items = [parts.packed(ty[1:]) for _ in range(count - 1)]
            parts.done()
            return items
        if ty.startswith("?"):
            return self.packed(ty[1:]) if self.flag() else None
        if ty == "Repeated":
            values = self.packed("*Constant")
            self.require(len(values) == 1, "expected one repeated constant")
            return values[0]
        if ty == "SystemCall":
            return self.take(self.number()).hex()
        if ty == "ItemId":
            return f"{self.number(8):016x}"
        if ty == "bool":
            return self.flag()
        if ty == "u32":
            return self.compact()
        if ty == "u64":
            return self.number(8)
        if ty == "pair":
            return [self.number(8), self.number(8)]
        if ty == "i64":
            negative, distance = self.flag(), self.number(8)
            self.require(distance < 1 << 63, "invalid i64")
            return ~distance if negative else distance
        if ty == "u128":
            tag = self.number(1)
            self.require(tag < 3, "invalid wide integer")
            return self.number(tag * 8) if tag else self.compact()
        if ty in STRUCTS:
            fields = (row.split(":") for row in STRUCTS[ty])
            return {key: self.packed(field) for key, field in fields}
        offset = self.pos
        tag = self.number(1)
        self.require(tag < len(ENUMS[ty]), f"unknown {ty} tag {tag}")
        kind, *types = ENUMS[ty][tag].split()
        value = dict(kind=kind, args=[self.packed(field) for field in types])
        if ty == "Statement":
            value["offset"] = offset
        return value

    def item(self, ty):
        part = self.sub(self.number())
        value = part.packed(ty)
        part.done()
        return value

    def defined(self):
        item, name = self.packed("ItemId"), self.text()
        header = self.item("Function") if self.flag() else None
        has_body = self.flag()
        if has_body:
            function = self.item("Function")
            # Optimization hints and a second packed function summarizing references.
            # Its statements are metadata and must never contribute extra calls.
            for _ in range(3):
                self.flag()
            if self.flag():
                self.number()
            self.number()
            self.item("Function")
        else:
            self.require(header is not None, "missing function header and body")
            function = header
        return dict(id=item, name=name, has_body=has_body, **function)

    def declared(self):
        return dict(id=self.packed("ItemId"), name=self.text(), declaration=self.item("Declaration"))

    def many(self, parse):
        return [parse() for _ in range(self.compact())]


def decode(data):
    """Decode all five Bodies lists without treating an export directory as MIR."""
    file = Reader(data)
    match = re.match(rb"rattle ([0-9a-f]{16}) bodies\n", data)
    file.require(match, "expected Rattle bodies header")
    version = match[1].decode("ascii")
    file.require(version == COMPILER, "compiler source hash mismatch")
    file.pos = match.end()
    versions = file.sub(file.number(8), checked=True)

    def version_row():
        return dict(crate=versions.text(), hash=versions.packed("ItemId"))

    own, used = versions.many(version_row), versions.many(version_row)
    versions.done()
    limits = file.sub(12, checked=True)
    depth = limits.number()
    footer = Reader(data, len(data) - 24)
    directory = footer.sub(12, checked=True).number()
    total = footer.sub(12, checked=True).number()
    file.require(directory <= total and bool(directory) == bool(total), "bad directory lengths")
    body = file.sub(file.end - file.pos - total - 24, checked=True)
    file.take(total - directory)  # optional export lookup pages, unused
    if directory:
        file.sub(directory, checked=True)
    functions = body.many(body.defined)
    declarations = body.many(body.declared)
    roots = body.many(lambda: body.packed("ItemId"))
    foreign = body.many(body.text)
    linked = body.many(body.defined)
    body.done()
    return dict(compiler=version, own=own, used=used, max_type_depth=depth,
                functions=functions, declarations=declarations, roots=roots,
                foreign=foreign, linked=linked)
