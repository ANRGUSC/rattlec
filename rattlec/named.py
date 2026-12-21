"""Opt-in erasure of unreferenced private named-impl declarations."""
from .lexer import matching, tokenize


def erase_unused_named_impls(source, filename, notes):
    # Named impl declarations do not themselves override default selection.
    # Only a reference to their name or a private import selects one. We can
    # erase a private declaration in a closed standalone module if no such
    # name is present anywhere, and no macro definition can synthesize one.
    tokens = tokenize(source, filename, rattle=filename.endswith(".rt"))
    words = [t.text.removeprefix("r#") for t in tokens]
    if any(w in ("macro_rules", "macro", "concat_idents", "include", "include_str", "include_bytes")
           for w in words):
        return source
    if any(words[i] == "mod" and words[i+2] == ";" for i in range(len(words)-2)):
        return source
    pairs = matching(tokens, filename)
    edits = []
    macro_trees = []
    for k in range(len(words)-2):
        if tokens[k].kind == "ident" and words[k+1] == "!" and words[k+2] in ("{","(","["):
            macro_trees.append((k+2,pairs[k+2]))
    for i, w in enumerate(words):
        if any(a <= i <= b for a,b in macro_trees):
            continue
        if edits and edits[-1][0] <= tokens[i].start < edits[-1][1]:
            continue
        if w != "impl" or (i and words[i-1] in ("pub", "unsafe", ")", "]")):
            continue
        angle = 0
        named = None
        trait_impl = False
        j = i+1
        while j < len(words):
            t = words[j]
            if angle == 0 and t == "{":
                break
            if angle == 0 and t in (";", "}", "="):
                break
            if t == "<":
                angle += 1
            elif t == ">" and words[j-1] != "-":
                angle -= 1
            elif t in ("(", "["):
                j = pairs[j]
            elif angle == 0 and t == "for":
                trait_impl = True
            elif (angle == 0 and trait_impl and t == "as" and j+2 < len(words)
                  and tokens[j+1].kind == "ident" and words[j+2] in ("{", "where")):
                named = words[j+1]
            j += 1
        if named is None or j == len(words) or words[j] != "{":
            continue
        if words.count(named) != 1:
            continue
        end = pairs[j]
        start = tokens[i].start
        stop = tokens[end].end
        edits.append((start,stop,source[start:stop].count("\n")))
        notes.append(dict(line=tokens[i].line, kind="named-impl", text=named, status="unchecked",
                          reason="unreferenced private named impl in closed standalone source"))
    for start,stop,newlines in sorted(edits, reverse=True):
        source = source[:start] + " " + "\n" * newlines + source[stop:]
    return source
