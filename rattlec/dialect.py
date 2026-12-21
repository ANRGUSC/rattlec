"""Conservative Rust backend compatibility, independent of proof checking."""
from .lexer import matching, tokenize


def rewrite_patterns(source):
    """Rattle switches every pat fragment in a macro to pat_param if a matcher
    allows | immediately after a pattern. Rust instead binds this to edition.
    Only edit actual macro_rules matchers, not tokens in expansions or literals.
    """
    tokens = tokenize(source)
    words = [t.text for t in tokens]
    pairs = matching(tokens)
    edits = []
    for i in range(len(words) - 3):
        if words[i:i+2] != ["macro_rules", "!"] or words[i+3] not in ("{", "(", "["):
            continue
        j, end = i+4, pairs[i+3]
        pats = []
        needs_narrow = False
        while j < end:
            if words[j] not in ("{", "(", "[") or pairs[j] >= end:
                # Not a standard rule (e.g. derive()). Leave it untouched.
                break
            last = pairs[j]
            if last+3 >= end or words[last+1:last+3] != ["=", ">"] or words[last+3] not in ("{", "(", "["):
                break
            for k in range(j+3, last):
                if words[k-3] != "$" or words[k-1:k+1] != [":", "pat"]:
                    continue
                pats.append(k)
                after = k+1
                if words[after] == "|":
                    needs_narrow = True
                # A repetition may be separated by |, closed before |, or
                # immediately followed by a repetition beginning with |.
                if words[after:after+3] in (["$", "(", "|"], ["$", "[", "|"]):
                    needs_narrow = True
                if words[after] in (")", "]", "}") and after < last:
                    if pairs[after] > j and words[pairs[after]-1] == "$":
                        suffix = after+1
                        if words[suffix] == "|" or (
                            words[suffix] in ("+", "*", "?") and words[suffix+1] == "|"
                        ) or (suffix+2 < len(words) and words[suffix+1] in ("+", "*", "?") and words[suffix+2] == "|"):
                            needs_narrow = True
            j = pairs[last+3]+1
            if j < end and words[j] == ";":
                j += 1
        if j == end and needs_narrow:
            edits.extend(pats)
    for k in sorted(set(edits), reverse=True):
        t = tokens[k]
        source = source[:t.start] + "pat_param" + source[t.end:]
    return source


def preferred_edition(units):
    """Use 2024 semantics; Rattle's Rust dialect still permits gen identifiers."""
    return "2021" if any(t.text == "gen" for text in units.values()
                         for t in tokenize(text)) else "2024"


def experimental_features(units):
    """Enable only experimental rustc features requested by surviving syntax."""
    features = set()
    for source in units.values():
        words = [t.text for t in tokenize(source)]
        for i, word in enumerate(words):
            if word == "derive" and words[i+1:i+3] == ["(", ")"] and words[i+3:i+4] in (["("], ["{"], ["["]):
                features.add("macro_derive")
            if word == "simd" and words[max(0, i-2):i] == [":", ":"]:
                features.add("portable_simd")
            if word == "pin" and words[i+1:i+2] in (["mut"], ["const"]):
                features.add("pin_ergonomics")
            if word == "impl" and words[i+1:i+2] == ["!"]:
                features.add("negative_impls")
            if word == "thread_local" and words[max(0, i-2):i] == ["#", "["] and words[i+1:i+2] == ["]"]:
                features.add("thread_local")
    return sorted(features)


def needs_older_patterns(stderr):
    """Rust 2024 tightened match ergonomics; Rattle accepts older explicit
    reference binding patterns. Retry only those diagnostics, never arbitrary
    errors or run failures. The caller still uses rustc with all checks enabled.
    """
    return (b"cannot explicitly borrow within an implicitly-borrowing pattern" in stderr
            or b"cannot explicitly borrow or dereference within an implicitly-borrowing pattern" in stderr
            or b"binding modifiers may only be written when the default binding mode" in stderr
            or b"reference patterns may only be written when the default binding mode" in stderr)


def reborrow_local_pins(source):
    """Pin a mutable owned function parameter once when all its uses are
    direct &pin mut reborrows. Rust's pin! macro keeps the value immovable
    until destruction; no unchecked Pin construction or projection is needed.
    Other cases are left to the backend and may be rejected.
    """
    tokens = tokenize(source)
    words = [t.text for t in tokens]
    pairs = matching(tokens)
    edits = []
    for i, word in enumerate(words):
        if word != "fn" or i+2 >= len(words) or tokens[i+1].kind != "ident":
            continue
        j = i+2
        if words[j] == "<":
            depth = 1
            j += 1
            while j < len(words) and depth:
                if words[j] == "<":
                    depth += 1
                elif words[j] == ">" and (j == 0 or words[j-1] != "-"):
                    depth -= 1
                j += 1
        if j >= len(words) or words[j] != "(":
            continue
        end_params = pairs[j]
        body = end_params+1
        while body < len(words) and words[body] not in ("{", ";", "}"):
            if words[body] in ("(", "["):
                body = pairs[body]+1
            else:
                body += 1
        if body >= len(words) or words[body] != "{" or words[body+1:body+3] == ["#", "!"]:
            continue
        end_body = pairs[body]
        # Skip nested functions/closures and macro bodies: these could change
        # the role of an apparently direct use.
        if "fn" in words[body+1:end_body] or "|" in words[body+1:end_body]:
            continue
        starts = [j+1]
        depth = 0
        k = j+1
        while k < end_params:
            if words[k] in ("(", "[", "{"):
                k = pairs[k]+1
                continue
            if words[k] == "<":
                depth += 1
            elif words[k] == ">" and k and words[k-1] != "-":
                depth -= 1
            elif words[k] == "," and not depth:
                starts.append(k+1)
            k += 1
        for k in starts:
            if k+3 >= end_params or words[k] != "mut" or tokens[k+1].kind != "ident" or words[k+2] != ":":
                continue
            name = words[k+1]
            if name == "self":
                continue
            # Reject borrowed parameter types; this transform moves an owned
            # value into pin! and deliberately does not pin a referenced value.
            if words[k+3] == "&":
                continue
            occurrences = [n for n in range(body+1, end_body) if words[n] == name]
            if not occurrences or not all(
                words[n-3:n] == ["&", "pin", "mut"] and words[n+1] in (",", ")", ";", "}")
                for n in occurrences
            ):
                continue
            edits.append((tokens[body].end, tokens[body].end,
                          f" let mut {name} = ::core::pin::pin!({name}); "))
            for n in occurrences:
                edits.append((tokens[n-3].start, tokens[n].end, f"{name}.as_mut()"))
    for start, end, replacement in sorted(set(edits), reverse=True):
        source = source[:start] + replacement + source[end:]
    return source


def brace_macro_const_args(source):
    """Rust needs braces around an opaque expr fragment used as a const argument.
    Handle the unambiguous single generic argument Type<$expr> in a transcriber
    of a macro_rules rule whose matcher declares $expr:expr.
    """
    tokens = tokenize(source)
    words = [t.text for t in tokens]
    pairs = matching(tokens)
    edits = []
    for i in range(len(words)-3):
        if words[i:i+2] != ["macro_rules", "!"] or words[i+3] not in ("{", "(", "["):
            continue
        j, end = i+4, pairs[i+3]
        while j < end:
            if words[j] not in ("{", "(", "["):
                break
            last = pairs[j]
            if last+3 >= end or words[last+1:last+3] != ["=", ">"] or words[last+3] not in ("{", "(", "["):
                break
            exprs = {words[k+1] for k in range(j+1, last-3)
                     if words[k] == "$" and words[k+2:k+4] == [":", "expr"]}
            template_end = pairs[last+3]
            for k in range(last+6, template_end-1):
                if (words[k-1:k+1] == ["<", "$"] and words[k+1] in exprs
                        and words[k+2:k+3] == [">"] and tokens[k-2].kind == "ident"):
                    edits.append((tokens[k].start, tokens[k+1].end,
                                  "{ " + source[tokens[k].start:tokens[k+1].end] + " }"))
            j = template_end+1
            if j < end and words[j] == ";":
                j += 1
    for start, end, replacement in sorted(set(edits), reverse=True):
        source = source[:start] + replacement + source[end:]
    return source
