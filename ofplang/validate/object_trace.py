"""Following one Object through a body (spec 12.4, 13.1).

Intent: 13.1 gives every output Object slot a provenance and every input slot a
fate, and 12.4 says where a process moves Object identity to. The validator
computes that structure to check it and then throws away the one thing a reader
wants -- *which* Object, and where it came from.

The Object layer is the opposite of the compartment one in every way that
matters to a walk:

* `phi` is a partial **injection** (12.4.1) and every body value is referred to
  exactly once (12.2), so a value has one use and one source. Tracking is a
  chain, not a propagation, and it runs backwards as well as forwards.
* there is no algebra to speak of. Two correspondence kinds and one table
  (`compose_kind`), where a compartment relation needs four operations.
* a `branch` needs no join: 20.2 requires its arms to have equal skeletons, so
  whichever arm runs, the chain is the same.

So this module adds no walk. `skeleton.follow` and `skeleton.back` are the
chain, and `skeleton.compose_body` -- which the validator already runs -- is
the same forward walk with its steps thrown away. What is here is the reading
of a question: which body value a port names, and what to say about two of them.

What it cannot say is what 12.4.1 does not say. A skeleton never enumerates a
collection and never names an index, so an `Array<Plate96>` port is followed as
a slot family and not as a plate. That is the same place the compartment
vocabulary stops, for the same reason.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ofplang.validate.objects import ProcSig, build_signatures, check_objects, node_skeleton
from ofplang.validate.provenance import INPUTS, OUTPUTS, Endpoint, Value
from ofplang.validate.skeleton import (
    CONSUMED,
    CREATED,
    IDENTITY,
    Skeleton,
    Step,
    Trail,
    _consumers,
    back,
    compose_kind,
    follow,
    returned,
    sources,
)
from ofplang.validate.yamlnode import YMap, YScalar, YSeq


@dataclass(frozen=True)
class Tracing:
    """A document's skeletons, or the reason there are none.

    `skeletons` is empty where the document did not validate: following an
    Object through a body no rule has vouched for would read an `objects`
    section nothing checked, and the chain would still look like a chain.
    """

    skeletons: dict[str, Skeleton]
    diagnostics: tuple
    root: YMap | None = None
    sigs: dict[str, ProcSig] = field(default_factory=dict)
    entry: str | None = None

    @property
    def ok(self) -> bool:
        return self.root is not None

    def body_of(self, pname: str) -> YMap | None:
        """The body of a composite; `None` for an atomic process."""
        processes = self.root.get("processes") if self.root is not None else None
        proc = processes.get(pname) if isinstance(processes, YMap) else None
        body = proc.get("body") if isinstance(proc, YMap) else None
        return body if isinstance(body, YMap) else None


def body_node_skeletons(
    body: YMap, sigs: dict[str, ProcSig], skeletons: dict[str, Skeleton]
) -> dict[str, Skeleton]:
    """Each node of a body, by id, with the skeleton it has where it stands."""
    out: dict[str, Skeleton] = {}
    nodes = body.get("nodes")
    if not isinstance(nodes, YSeq):
        return out
    for item in nodes.items:
        if not isinstance(item, YMap):
            continue
        nid = item.get("id")
        sk = node_skeleton(item, sigs, skeletons)
        if isinstance(nid, YScalar) and sk is not None:
            out[nid.text] = sk
    return out


def resolve(
    body: YMap,
    endpoint: Endpoint,
    sig: ProcSig,
    node_skeletons: dict[str, Skeleton],
) -> Value | None:
    """The body value an endpoint names, or `None` where no Object is there.

    A node's *input* port resolves to the value bound to it, which is the same
    Object: a binding carries identity and is not a step.
    """
    if endpoint.node is None:
        if endpoint.side == INPUTS:
            port = sig.inputs.get(endpoint.port)
            if port is None or not port.object_bearing:
                return None
            return (INPUTS, endpoint.port)
        return returned(body).get(endpoint.port)

    sk = node_skeletons.get(endpoint.node)
    if sk is None:
        return None
    if endpoint.side == OUTPUTS:
        if endpoint.port in sk.created or any(
            o == endpoint.port for o, _k in sk.phi.values()
        ):
            return (endpoint.node, endpoint.port)
        return None
    if endpoint.port not in sk.phi and endpoint.port not in sk.consumed:
        return None
    return sources(body).get((endpoint.node, endpoint.port))


@dataclass(frozen=True)
class Provenance:
    """Where one Object came from and where it goes.

    Both trails read in the body's order, so `before` ends at the asked value
    and `after` starts there. Each carries its own ending in the vocabulary of
    13.1, which is what a reader of a stopped chain needs: a chain that ends at
    a `consume` has ended, and one that begins at a `create` began.
    """

    at: Value
    before: Trail
    after: Trail


def provenance_of(
    body: YMap,
    sig: ProcSig,
    node_skeletons: dict[str, Skeleton],
    at: Endpoint,
) -> Provenance | None:
    """Follow the Object a port holds both ways (12.4.5)."""
    value = resolve(body, at, sig, node_skeletons)
    if value is None:
        return None
    return Provenance(
        at=value,
        before=back(sources(body), node_skeletons, value),
        after=follow(_consumers(body), node_skeletons, value),
    )


@dataclass(frozen=True)
class Sameness:
    """Whether two ports hold one Object, and how it got from one to the other.

    There is no backwards question here. A compartment relation is directed --
    content moves one way and asking the other way is a different question --
    but holding one Object is symmetric, so `steps` simply reads in the body's
    order whichever way round it was asked.
    """

    same: bool
    kind: str = IDENTITY
    steps: tuple[Step, ...] = ()


def _kind_through(start: Value, trail: Trail, target: Value) -> tuple[str, int] | None:
    """The correspondence accumulated from `start` to `target` along a trail,
    with how many of its steps that took; `None` where it never arrives."""
    if start == target:
        return (IDENTITY, 0)
    kind = IDENTITY
    for i, step in enumerate(trail.steps, start=1):
        kind = compose_kind(kind, step.kind)
        if (step.node, step.out_of) == target:
            return (kind, i)
    return None


def same_object(
    body: YMap,
    sig: ProcSig,
    node_skeletons: dict[str, Skeleton],
    frm: Endpoint,
    to: Endpoint,
) -> Sameness | None:
    """Whether two ports hold one Object (12.2, 12.4.1).

    Linearity is what makes this answerable at all: one value has one use, so
    either the chain from one reaches the other or no chain does, and there is
    nothing in between for the answer to be uncertain about.
    """
    a = resolve(body, frm, sig, node_skeletons)
    b = resolve(body, to, sig, node_skeletons)
    if a is None or b is None:
        return None

    consumers = _consumers(body)
    for start, target in ((a, b), (b, a)):
        trail = follow(consumers, node_skeletons, start)
        got = _kind_through(start, trail, target)
        if got is not None:
            kind, taken = got
            return Sameness(True, kind, trail.steps[:taken])
    return Sameness(False)


def _entry_name(root: YMap) -> str | None:
    """The process a document starts from: `entry`, or `main` (10.3)."""
    named = root.get("entry")
    if isinstance(named, YScalar):
        return named.text
    processes = root.get("processes")
    if isinstance(processes, YMap) and "main" in processes.keys():
        return "main"
    return None


def trace(source, *, mode: str = "strict", base_dir=None) -> Tracing:
    """Every process's Object skeleton for a document (12.4.5).

    Takes what :func:`ofplang.validate.validate` takes, and validates first for
    the reason :func:`ofplang.validate.compartment_relation.derive` does. The
    skeletons come from the Object pass itself rather than from a second
    reading of `objects`: that pass already resolves every path and counts
    every fate, and a second reader could disagree with it.
    """
    from ofplang.validate.diagnostics import Diagnostics
    from ofplang.validate.imports import load_expanded
    from ofplang.validate.types import build_env
    from ofplang.validate.validator import validate
    from ofplang.validate.yamlnode import YNode, from_object

    result = validate(source, mode=mode, base_dir=base_dir)
    if result.errors:
        return Tracing(skeletons={}, diagnostics=tuple(result.diagnostics))

    root: YNode
    if isinstance(source, YMap):
        root = source
    elif isinstance(source, dict):
        root = from_object(source)
    else:
        root = load_expanded(source, base_dir)
    if not isinstance(root, YMap):
        return Tracing(skeletons={}, diagnostics=tuple(result.diagnostics))

    env = build_env(root)
    sigs = build_signatures(root, env)
    # The document is valid here, so the pass reports nothing; the collector is
    # discarded rather than a second reader of `objects` written for this.
    skeletons = check_objects(root, Diagnostics(), env, sigs)
    return Tracing(
        skeletons=skeletons,
        diagnostics=tuple(result.diagnostics),
        root=root,
        sigs=sigs,
        entry=_entry_name(root),
    )


#: Re-exported so a caller of this module needs no second import to read what a
#: trail says: these are the endings of 13.1, spelled as `Trail.ending`.
__all__ = [
    "CONSUMED",
    "CREATED",
    "Provenance",
    "Sameness",
    "Tracing",
    "body_node_skeletons",
    "provenance_of",
    "resolve",
    "same_object",
    "trace",
]
