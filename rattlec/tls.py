"""Conservative opt-in lowering of zero-initialized Rattle TLS declarations."""
from .lexer import matching, tokenize


def lower_tls(source, filename, notes):
    tokens = tokenize(source, filename, rattle=filename.endswith(".rt"))
    pairs = matching(tokens, filename)
    words = [t.text for t in tokens]
    edits = []

    def raw(a, b):
        return source[tokens[a].start:tokens[b-1].end]

    def replacement(a, b, value):
        old = raw(a, b)
        edits.append((tokens[a].start, tokens[b-1].end,
                      value + "\n" * max(0, old.count("\n") - value.count("\n"))))

    statics = []
    for i in range(len(words)-7):
        if words[i:i+5] != ["#", "[", "thread_local", "]", "static"]:
            continue
        if words[i+6] != ":":
            continue
        end = i+7
        while end < len(words) and words[end] not in (";", "=", "{"):
            if words[end] in ("(", "["):
                end = pairs[end]
            end += 1
        if end < len(words) and words[end] == ";":
            statics.append((i, i+5, i+7, end))

    # Native ThreadLocal<T> uses an empty slot and registers destroy::<T> on
    # first replace. For exactly one local with no dependency stages, std's
    # per-thread Option<T> has the same swap/drop behavior. Reject any other
    # use of the raw API instead of pretending to implement it.
    slots = [s for s in statics if words[s[2]:s[2]+2] == ["ThreadLocal", "<"]]
    if len(slots) == 1 and len(statics) == 1:
        i, name_i, ty, end = slots[0]
        name = words[name_i]
        if words[end-1] == ">":
            typ = raw(ty+2, end-1)
            key = words[ty+2:end-1]
            import_tokens = ["use", "std", ":", ":", "thread_local", ":", ":", "{", "self", ",", "ThreadLocal", "}", ";"]
            imports = [k for k in range(len(words)) if words[k:k+len(import_tokens)] == import_tokens]
            consumed = set()
            pending = []
            if len(imports) == 1:
                imp = imports[0]
                consumed.update(range(imp, imp+len(import_tokens)))
                pending.append((imp, imp+len(import_tokens), " "))
            alias = None
            dtor = ["thread_local", ":", ":", "destroy", ":", ":", "<", *key, ">"]
            for k in range(len(words)-3):
                if words[k] == "let" and words[k+2] == "=" and words[k+3:k+3+len(dtor)+1] == [*dtor, ";"]:
                    ident = words[k+1]
                    if words.count(ident) == 2:
                        alias = ident
                        stop = k+4+len(dtor)
                        pending.append((k, stop, " "))
                        consumed.update(range(k, stop))
            calls = 0
            for k in range(len(words)-5):
                if words[k:k+5] != ["thread_local", ":", ":", "replace", "("]:
                    continue
                left = k+4
                right = pairs[left]
                starts = [left+1]
                j = left+1
                while j < right:
                    if words[j] in ("(", "[", "{"):
                        j = pairs[j]+1
                        continue
                    if words[j] == ",":
                        starts.append(j+1)
                    j += 1
                if len(starts) == 5 and starts[-1] == right:
                    starts.pop()
                if len(starts) != 4:
                    continue
                a,b,c,d = starts
                tail = right-1 if words[right-1] == "," else right
                if words[a:b-1] != ["&", "raw", "const", name]:
                    continue
                if words[c:d-1] != dtor and not (alias and words[c:d-1] == [alias]):
                    continue
                if words[d:tail] != ["thread_local", ":", ":", "stage", "(", "&", "raw", "const", name, ")"]:
                    continue
                if b >= c-1:
                    continue
                value = raw(b, c-1)
                pending.append((k, right+1, f"{{ let __rattlec_tls_value = {value}; {name}.with(move |slot| slot.replace(__rattlec_tls_value)) }}"))
                consumed.update(range(k, right+1))
                calls += 1
            consumed.update(range(i,end+1))
            mains = [k for k in range(len(words)-3) if words[k:k+4] == ["fn", "main", "(", ")"]]
            body = None
            if filename.rsplit("/",1)[-1] in ("main.rt", "main.rs") and len(mains) == 1:
                k = mains[0]+4
                while k < len(words) and words[k] not in ("{", ";"):
                    k += 1
                if k < len(words) and words[k] == "{":
                    body = k
            if (imports and calls and body is not None
                    and all(k in consumed for k,w in enumerate(words)
                            if w in ("thread_local", "ThreadLocal", name))):
                # Rattle skips the main thread's destructor. Capture its ID
                # at entry, then capture the slot's ID at construction rather
                # than relying on TLS access during destruction.
                wrapper = (
                    "static __rattlec_tls_main_id: ::std::sync::OnceLock<::std::thread::ThreadId> = "
                    "::std::sync::OnceLock::new(); "
                    "struct __rattlec_tls_slot<T> { value: ::std::cell::RefCell<Option<T>>, main: bool } "
                    "impl<T> Drop for __rattlec_tls_slot<T> { fn drop(&mut self) { if self.main { "
                    "::std::mem::forget(self.value.get_mut().take()); } } } "
                    f"::std::thread_local! {{ static {name}: __rattlec_tls_slot<{typ}> = "
                    "__rattlec_tls_slot { value: ::std::cell::RefCell::new(None), "
                    "main: __rattlec_tls_main_id.get() == Some(&::std::thread::current().id()) }; }"
                )
                replacement(i, end+1, wrapper)
                replacement(body,body+1,"{ let _ = __rattlec_tls_main_id.set(::std::thread::current().id());")
                for a,b,value in pending:
                    replacement(a,b,value.replace("slot.replace(", "slot.value.replace("))
                notes.append(dict(line=tokens[i].line, kind="thread-local", text=name, status="unchecked",
                                  reason="native one-slot TLS swaps values and drops at worker exit; no dependency stages"))
                statics = []
    # Raw TLS without an explicit value is zero initialized by Rattle. For
    # simple scalars, atomics and named aggregates thereof, construct that
    # exact value without unsafe zeroed()/assume_init() on arbitrary types.
    primitive = {"bool":"false", **{n:"0" for n in
                 ("u8","u16","u32","u64","u128","usize","i8","i16","i32","i64","i128","isize")}}
    atomic = {"AtomicBool":"false", **{f"Atomic{n}":"0" for n in
             ("U8","U16","U32","U64","Usize","I8","I16","I32","I64","Isize")}}
    atomic_imports = set()
    for i in range(len(words)-6):
        if words[i] != "use" or words[i+1] not in ("std","core"):
            continue
        if words[i+2:i+10] != [":",":","sync",":",":","atomic",":",":"]:
            continue
        k = i+10
        if words[k] == "{":
            atomic_imports.update(words[k+1:pairs[k]])
        else:
            atomic_imports.add(words[k])
    structs = {}
    for i in range(len(words)-3):
        if words[i] != "struct" or words[i+2] != "{":
            continue
        end = pairs[i+2]
        fields = []
        j = i+3
        while j < end:
            if j+2 >= end or words[j+1] != ":" or not words[j].isidentifier():
                fields = []
                break
            fields.append((words[j],words[j+2]))
            j += 3
            if j < end:
                if words[j] != ",":
                    fields = []
                    break
                j += 1
        if fields:
            structs[words[i+1]] = fields

    def zero(typ, seen):
        if typ in primitive:
            return primitive[typ]
        if typ in atomic_imports and typ in atomic and typ not in structs:
            return f"{typ}::new({atomic[typ]})"
        if typ in structs and typ not in seen:
            values = [(field,zero(kind, seen|{typ})) for field,kind in structs[typ]]
            if all(v is not None for _,v in values):
                return typ + " { " + ", ".join(f"{k}: {v}" for k,v in values) + " }"
        return None

    for i, name, ty, end in statics:
        if end == ty+1:
            value = zero(words[ty], set())
            if value is not None:
                replacement(end,end+1," = " + value + ";")
                notes.append(dict(line=tokens[i].line, kind="thread-local", text=words[name], status="unchecked",
                                  reason="native TLS explicitly initialized with structural zero"))
    for a,b,value in sorted(edits,reverse=True):
        source = source[:a] + value + source[b:]
    return source
