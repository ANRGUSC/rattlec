"""Opt-in native pinned local for a read-only by-value pin parameter."""
from .lexer import matching, tokenize


def lower_pin_values(source, filename, notes):
    tokens = tokenize(source, filename, rattle=filename.endswith(".rt"))
    words = [t.text for t in tokens]
    pairs = matching(tokens, filename)
    edits = []
    macro_trees = [(k+2,pairs[k+2]) for k in range(len(words)-2)
                   if tokens[k].kind == "ident" and words[k+1] == "!"
                   and words[k+2] in ("(","[","{")]
    for i,w in enumerate(words):
        if any(a <= i <= b for a,b in macro_trees):
            continue
        if w != "fn" or i+2 >= len(words) or tokens[i+1].kind != "ident" or words[i+2] != "(":
            continue
        left, right = i+2, pairs[i+2]
        body = right+1
        while body < len(words) and words[body] not in ("{", ";"):
            if words[body] in ("(", "["):
                body = pairs[body]
            body += 1
        if body >= len(words) or words[body] != "{":
            continue
        end = pairs[body]
        # Nested items or macros could bind or interpret the identifier in
        # another way. Do not attempt lexical substitution in those cases.
        if "fn" in words[body+1:end] or any(
                words[k] == "!" and tokens[k-1].kind == "ident" and words[k+1] in ("(","[","{")
                for k in range(body+1,end-1)):
            continue
        starts = [left+1]
        j = left+1
        angle = 0
        while j < right:
            if words[j] in ("(", "["):
                j = pairs[j]
            elif words[j] == "<":
                angle += 1
            elif words[j] == ">" and words[j-1] != "-":
                angle -= 1
            elif not angle and words[j] == ",":
                starts.append(j+1)
            j += 1
        declarations = []
        for start in starts:
            if start+2 > right or words[start] != "pin" or tokens[start+1].kind != "ident":
                continue
            name = words[start+1]
            if name == "self":
                if words[start+2] not in (",",")"):
                    continue
            elif words[start+2] != ":":
                continue
            uses = [k for k in range(body+1,end) if words[k] == name]
            # A pinned value may not move. Read through field projection from
            # Pin<&mut T>, so Rust validates the borrow and Copy requirements.
            if not uses or any(k+2 >= end or words[k+1] != "."
                               or tokens[k+2].kind not in ("ident","number")
                               or (k+3 < end and words[k+3] in ("(", "="))
                               for k in uses):
                continue
            pin = "__rattlec_pinned_self" if name == "self" else name
            declarations.append(f" let {pin} = ::core::pin::pin!({name});")
            edits.append((tokens[start].start,tokens[start].end," "))
            if name == "self":
                for k in uses:
                    edits.append((tokens[k].start,tokens[k].end,pin))
            notes.append(dict(line=tokens[start].line, kind="pinned-value", text=name, status="unchecked",
                              reason="pin owned parameter in native stack storage; only read projections supported"))
        if declarations:
            edits.append((tokens[body].end,tokens[body].end,"".join(declarations)))
    for a,b,value in sorted(edits,reverse=True):
        source = source[:a] + value + source[b:]
    return source
