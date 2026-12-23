"""Source contract metadata alongside executable Rattle MIR, never a proof."""
from hashlib import sha256
from pathlib import Path

from .frontend import Frontend
from .proof import PIN


def contract_map(source: Path, artifact: Path) -> dict:
    data = source.read_bytes()
    front = Frontend(data.decode("utf8"), source.name)
    front.scan()
    # Keep the original statuses separate from the preview instrumentation plan.
    sites = []
    for opening, site in sorted(front.sites.items()):
        sites.append(dict(name=site.name, context=site.context, params=site.params,
                          result=site.result, body_line=front.tokens[opening].line,
                          end_line=front.tokens[front.pairs[opening]].line,
                          clauses=[dict(row) for row in site.clauses]))
    front.emit()
    return dict(schema=1, pin=PIN, source=source.name,
                source_sha256=sha256(data).hexdigest(),
                artifact_sha256=sha256(artifact.read_bytes()).hexdigest(),
                sites=sites, preview_plan=front.records,
                artifact_instrumented=False)


def validate_map(source: Path, artifact: Path, metadata: dict) -> None:
    """Detect stale inputs or edits. Only consume maps from a trusted build."""
    if contract_map(source, artifact) != metadata:
        raise ValueError("source, MIR or contract metadata changed")
