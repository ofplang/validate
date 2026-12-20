"""Deriving a process's compartment relation (spec 29.8).

Intent: 29.9's checks all read what a type or a process wrote, so the validator
builds no relation to check them with. 29.8 is normative about what a structured
node and a composite *mean*, and that meaning is what a consumer of the IR reads.
This module computes it.

It lives here, next to the checks, because of what it has to read: which pairs
of ports are on one carrier comes from `objects.map` (29.6), the kinds come from
`compartment_map` and the `compartment_identity_map` marker, and the node
sections come from 17-20. Those are validate's rules. A second home for this
would be a second implementation of them, which is the mistake ofplang-schedule
spent four releases paying for.

Three layers, each one the previous one placed somewhere:

* an **atomic** process's relation is what it declared, completed by 29.6;
* a **node's** relation is its target's, with the saturations its kind forces
  (29.8). A node's ports carry its target's names, as they do for a skeleton;
* a **composite's** relation is composed along its bindings and merged wherever
  two paths arrive at one pair.

The composite walk is not the skeleton's. `skeleton.compose_body` follows one
chain per Object because linearity (12.2) makes each value's consumer unique; a
compartment relation is neither injective nor a function, so this is a forward
propagation over the body's dependency order instead. Only the number of edges
differs: the computation at each edge is still the table lookup of 29.5.

What propagates is a map from a **seed** to a kind, one per Object-bearing body
value. Deriving a composite's own relation seeds its input ports, because those
are what an enclosing document binds to. A reader may seed anywhere else in the
body instead, which is what makes a `none` in the middle a located source rather
than a loss: the question's origin is not fixed to the process's input (29.8).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ofplang.validate import compartment_kinds as kinds

# Several of the names below are private in their own modules, and are imported
# rather than rewritten on purpose: each is the one reader of its own piece of
# syntax in this codebase, and a second reader of any of them would drift from
# it -- which is the mistake ofplang-schedule spent four releases paying for.
from ofplang.validate.compartments import _has_behavior as has_behavior
from ofplang.validate.compartments import _parse_entries as parse_entries
from ofplang.validate.compartments import _same_carrier_pairs as same_carrier_pairs
from ofplang.validate.diagnostics import Diagnostics
from ofplang.validate.objects import COMPARTMENT_IDENTITY_MAP, ProcSig
from ofplang.validate.objects import _arm_process as arm_process
from ofplang.validate.objects import _dependency_order as dependency_order
from ofplang.validate.objects import _output_mode as output_mode
from ofplang.validate.objects import _text_of as text_of
from ofplang.validate.yamlnode import YMap, YNode, YScalar, YSeq

#: A process's relation: (input port, output port) -> kind. Only Object-bearing
#: ports appear, since a Pure Data port has no compartments (29.2).
Relation = dict[tuple[str, str], str]

#: What a body reference names a composite input port by, and where a `returns`
#: entry sends a value. Neither can collide with a node id (11).
INPUTS = "inputs"
RETURNS = "returns"

#: A body value: the node that produced it and the port it left by, or
#: (`inputs`, port) for one the composite was given.
Value = tuple[str, str]


def _object_ports(sig: ProcSig) -> tuple[list[str], list[str]]:
    """The Object-bearing input and output port names, in declaration order."""
    return (
        [n for n, p in sig.inputs.items() if p.object_bearing],
        [n for n, p in sig.outputs.items() if p.object_bearing],
    )


def atomic_relation(proc: YMap, sig: ProcSig) -> Relation:
    """What an atomic process declares, completed by the defaults of 29.6.

    A process that declares neither the section nor the marker relates every
    pair by `opaque`, which is the bound v0 held before 29 existed. One that
    declares either accounts for every pair: a same-carrier pair no entry
    mentions is `identity`, and a cross-carrier pair none mentions is a
    validation error -- so on a valid document the `opaque` this leaves on such
    a pair is unreachable, and it is the sound answer if it is reached anyway.

    Two entries on one pair both hold, so they merge (29.5). 29.9 does not
    forbid the shape, and merging is what two relations on one pair mean.
    """
    object_inputs, object_outputs = _object_ports(sig)
    section = proc.get("compartment_map")
    marker = has_behavior(proc, COMPARTMENT_IDENTITY_MAP)

    if not isinstance(section, YSeq) and not marker:
        return {(i, o): kinds.DEFAULT for i in object_inputs for o in object_outputs}

    same = same_carrier_pairs(proc, sig)
    out: Relation = {}
    for i in object_inputs:
        for o in object_outputs:
            if marker:
                # The marker says both halves in one word (29.7).
                out[(i, o)] = kinds.IDENTITY if (i, o) in same else kinds.NONE
            else:
                out[(i, o)] = kinds.IDENTITY if (i, o) in same else kinds.DEFAULT

    if isinstance(section, YSeq):
        # The document is valid here, so the entries parse; the collector is
        # discarded rather than a second parser written for them.
        written: Relation = {}
        for entry in parse_entries(section, "", sig, Diagnostics(), "strict"):
            pair = (entry.src, entry.dst)
            effective = entry.effective
            written[pair] = (
                kinds.merge(written[pair], effective) if pair in written else effective
            )
        out.update(written)

    return out


def _carry_ports(node: YMap) -> set[str]:
    section = node.get("carry")
    return set(section.keys()) if isinstance(section, YMap) else set()


def _each_ports(node: YMap) -> set[str]:
    section = node.get("each")
    return set(section.keys()) if isinstance(section, YMap) else set()


def _modes(node: YMap, names: list[str]) -> dict[str, str | None]:
    """The mode each output of a `fold` or `do_while` leaves by (18.3, 19.2).

    With the section omitted, a carry output is exposed as carry and everything
    else is dropped, which is the default `structured_exposed_port` reads.
    """
    section = node.get("outputs")
    carry = _carry_ports(node)
    if isinstance(section, YMap):
        return {n: output_mode(section, n) for n in names}
    return {n: ("carry" if n in carry else None) for n in names}


def _identity_arm(object_inputs: list[str], object_outputs: list[str]) -> Relation:
    """The arm 20 supplies where `else` is omitted (29.8).

    It returns each Object-bearing branch argument as the same-name output with
    the same identity, so content stays where it is: `identity` within a carrier
    and `none` across two, which is what the marker of 29.7 says in one word.
    The `opaque` of 29.6 is not what it contributes -- that default bounds a
    process which declines to describe itself, and this arm declines nothing.
    """
    return {
        (i, o): kinds.IDENTITY if i == o else kinds.NONE
        for i in object_inputs
        for o in object_outputs
    }


def _structured(node: YMap, kind: str, inner: Relation, sig: ProcSig) -> Relation:
    """A `fold` or `do_while` node's relation, read on its unrolled body (29.8).

    The unrolled body is the target placed once per invocation with the carry
    threaded from one to the next, so a node's relation is not its target's pair
    by pair: a path may leave an `each` port, sit in a carry, and come back out
    at a `collect` output several invocations later. That path composes and
    merges like any other, and merging it with the direct path is what makes
    such an output `opaque` where a carry is both written and read -- which is a
    protocol that pools and redistributes, and `opaque` is the true answer for
    it.

    So the edges are built once, with the saturation each one carries, and then
    closed over the carry ports. What decides each saturation is how many paths
    the unrolled body holds between the two ports, and nothing else:

    ====================  =======  ===========================================
    edge                  paths    effect
    ====================  =======  ===========================================
    carry -> same carry    1       idempotent, unchanged
    carry -> other carry   L       both bounds saturate
    each -> carry          L       the origin bound saturates
    carry -> collect       L       the target bound saturates
    each -> collect        1       per invocation, unchanged
    ====================  =======  ===========================================

    A `do_while` has no `each`, so it has neither saturation that involves one;
    invoking its target at least once (19), it needs no widening for an empty
    traversal either. A `fold`'s carry port joins its relation to itself with
    `identity`, because an empty `each` returns the carry untouched (18.2),
    which `none` -- and only `none` -- would contradict.
    """
    carry = _carry_ports(node)
    each = _each_ports(node)
    object_inputs, object_outputs = _object_ports(sig)
    modes = _modes(node, object_outputs)

    def is_collect(name: str) -> bool:
        # An Object output of a `fold` or `do_while` is a carry or a collect
        # (18.3, 19.1); `last` is one per-invocation value and cannot bear an
        # Object, so reading it here as a collect never arises.
        return modes.get(name) in ("collect", "last")

    def edge(i: str, o: str) -> str:
        k = inner.get((i, o), kinds.NONE)
        if i in carry and o in carry:
            if i == o:
                return kinds.join(k, kinds.IDENTITY) if kind == "fold" else k
            return kinds.saturate(k, origins_too=True, targets_too=True)
        if i in each and o in carry:
            return kinds.saturate(k, origins_too=True)
        if i in carry and is_collect(o):
            return kinds.saturate(k, targets_too=True)
        return k

    carried = sorted(carry)
    direct: Relation = {
        (i, o): edge(i, o) for i in object_inputs for o in object_outputs
    }

    # Close over the carry ports: an intermediate vertex of a path is a carrier
    # that outlives one invocation, and only a carry port does (11, 16).
    #
    # A path through a carry it already starts or ends at is not a second path.
    # Going out of a carry and back into the same one is what that carry's own
    # relation already says, and merging it with the direct edge would read one
    # route as two -- which, the merge being an addition, would saturate a bound
    # that nothing saturates.
    for via in carried:
        for i in object_inputs:
            if i == via:
                continue
            into = direct.get((i, via), kinds.NONE)
            if into == kinds.NONE:
                continue
            for o in object_outputs:
                if o == via:
                    continue
                out_of = direct.get((via, o), kinds.NONE)
                if out_of == kinds.NONE:
                    continue
                through = kinds.compose(into, out_of)
                if through == kinds.NONE:
                    continue
                direct[(i, o)] = kinds.merge(direct[(i, o)], through)

    return direct


def node_relation(
    node: YMap, sigs: dict[str, ProcSig], relations: dict[str, Relation]
) -> Relation | None:
    """The relation a body node has, placed at that node (29.8).

    A node's ports carry its target's names, as a skeleton's do, so a plain node
    and a `map` are their target's relation unchanged -- a `map` because 21 gives
    it `each` and `bind`, and 11 keeps `bind` to Pure Data, so no relation can
    cross two elements. What is kept is the kind, not the element
    correspondence: the lift is block-diagonal by element and no kind of 29.4
    can say so.
    """
    kind = text_of(node.get("kind"))

    if kind == "branch":
        then_name = text_of(arm_process(node, "then"))
        else_name = text_of(arm_process(node, "else"))
        then_rel = relations.get(then_name) if then_name is not None else None
        if then_rel is None:
            return None
        then_sig = sigs.get(then_name or "")
        if else_name is None:
            if then_sig is None:
                return None
            object_inputs, object_outputs = _object_ports(then_sig)
            else_rel: Relation | None = _identity_arm(object_inputs, object_outputs)
        else:
            else_rel = relations.get(else_name)
        if else_rel is None:
            return None
        # Only one arm runs, so the arms join rather than merge (29.5).
        return {
            pair: kinds.join(k, else_rel.get(pair, kinds.NONE))
            for pair, k in then_rel.items()
        }

    name = text_of(node.get("process"))
    inner = relations.get(name) if name is not None else None
    sig = sigs.get(name or "")
    if inner is None or sig is None:
        return None

    if kind in ("fold", "do_while"):
        return _structured(node, kind, inner, sig)

    # A plain node, or a `map`, whose lift carries the kind unchanged.
    return dict(inner)


def sources(body: YMap) -> dict[tuple[str, str], Value]:
    """Where each node input port gets its value: (node, port) -> value.

    The inverse of `skeleton._consumers`, and a function for the same reason a
    binding names exactly one source (11).
    """
    out: dict[tuple[str, str], Value] = {}
    nodes = body.get("nodes")
    if not isinstance(nodes, YSeq):
        return out
    for item in nodes.items:
        if not isinstance(item, YMap):
            continue
        nid = item.get("id")
        if not isinstance(nid, YScalar):
            continue
        for section in ("state", "bind", "carry", "args", "each"):
            bound = item.get(section)
            if not isinstance(bound, YMap):
                continue
            for port in bound.keys():
                entry = bound.get(port)
                if not isinstance(entry, YMap):
                    continue
                frm = entry.get("from")
                if isinstance(frm, YScalar):
                    parts = frm.text.split(".")
                    if len(parts) == 2:
                        out[(nid.text, port)] = (parts[0], parts[1])
    return out


def node_order(body: YMap) -> list[str]:
    """The body's node ids, each after every node it reads a value from.

    The reference pass has already reported a cycle (27 rule for
    `node_dependency_cycle`), so a node whose turn never comes is appended at
    the end rather than dropped: the walk then reads what it can of it.
    """
    nodes = body.get("nodes")
    ids: list[str] = []
    if isinstance(nodes, YSeq):
        for item in nodes.items:
            if isinstance(item, YMap):
                written = item.get("id")
                if isinstance(written, YScalar):
                    ids.append(written.text)

    needs: dict[str, set[str]] = {nid: set() for nid in ids}
    for (nid, _port), (owner, _name) in sources(body).items():
        if nid in needs and owner in needs:
            needs[nid].add(owner)

    order: list[str] = []
    placed: set[str] = set()
    remaining = list(ids)
    while remaining:
        ready = [nid for nid in remaining if needs[nid] <= placed]
        if not ready:
            order.extend(remaining)
            break
        for nid in ready:
            order.append(nid)
            placed.add(nid)
        remaining = [nid for nid in remaining if nid not in placed]
    return order


#: What propagates: one kind per seed, for one body value.
Reach = dict[str, str]


@dataclass
class Walk:
    """A body walked forward from a set of seeds (29.8).

    `reach[value][seed]` is how content at `seed` may arrive at `value`. A value
    with no entry was reached from no seed at all, which is the same answer as
    `none` and is where `objects.create`, a same-carrier `none`, and an Object
    whose earlier history the document does not model all land: a place where
    content originates.
    """

    reach: dict[Value, Reach] = field(default_factory=dict)
    #: Each node's position in the walk, for telling which of two ports is the
    #: earlier -- the ordering an atomic process does not have (29.3).
    position: dict[str, int] = field(default_factory=dict)

    def at(self, value: Value) -> Reach:
        return self.reach.get(value, {})


def walk_body(
    body: YMap,
    node_relations: dict[str, Relation],
    seeds: dict[Value, str],
) -> Walk:
    """Propagate every seed forward over the body (29.8).

    One pass in dependency order is enough: a value is complete once every node
    before it has been read. Two paths arriving at one pair merge, which is what
    makes an output `opaque` where a carry is both written and read.
    """
    walk = Walk()
    for value, seed in seeds.items():
        walk.reach.setdefault(value, {})[seed] = kinds.IDENTITY

    bound = sources(body)
    order = node_order(body)
    walk.position = {nid: i for i, nid in enumerate(order)}

    for nid in order:
        relation = node_relations.get(nid)
        if relation is None:
            continue
        for (i, o), k in relation.items():
            if k == kinds.NONE:
                continue
            source = bound.get((nid, i))
            if source is None:
                continue
            arriving = walk.at(source)
            if not arriving:
                continue
            target = walk.reach.setdefault((nid, o), {})
            for seed, so_far in arriving.items():
                step = kinds.compose(so_far, k)
                if step == kinds.NONE:
                    continue
                target[seed] = (
                    kinds.merge(target[seed], step) if seed in target else step
                )
    return walk


def reaches(
    body: YMap, node_relations: dict[str, Relation], start: Value
) -> set[Value]:
    """Every body value structurally after `start`, whatever crosses to it.

    Structure, not content: a node's output comes after what its inputs are
    bound to even where the node relates the two by `none`. That is the whole
    point of separating this from the walk -- `none` is an answer about content,
    and asking which of two ports is the earlier is not a question about
    content at all.

    One pass in dependency order, for the same reason the walk takes one: a
    value is settled once every node before it has been read.
    """
    bound = sources(body)
    seen = {start}
    for nid in node_order(body):
        relation = node_relations.get(nid)
        if relation is None:
            continue
        for i, o in relation:
            source = bound.get((nid, i))
            if source is not None and source in seen:
                seen.add((nid, o))
    return seen


def _returns(body: YMap) -> dict[str, Value]:
    out: dict[str, Value] = {}
    section = body.get(RETURNS)
    if not isinstance(section, YMap):
        return out
    for name in section.keys():
        entry = section.get(name)
        if not isinstance(entry, YMap):
            continue
        frm = entry.get("from")
        if isinstance(frm, YScalar):
            parts = frm.text.split(".")
            if len(parts) == 2:
                out[name] = (parts[0], parts[1])
    return out


def composite_relation(
    body: YMap, sig: ProcSig, node_relations: dict[str, Relation]
) -> Relation:
    """A composite's own relation, which is what an enclosing document binds to.

    Seeded at the composite's Object-bearing input ports and read at its
    `returns`. A pair no path connects is `none`: the output's content has no
    origin at that input, which locates where it entered rather than losing what
    was known of it (29.8).
    """
    object_inputs, object_outputs = _object_ports(sig)
    seeds = {(INPUTS, name): name for name in object_inputs}
    walk = walk_body(body, node_relations, seeds)
    returned = _returns(body)

    out: Relation = {}
    for o in object_outputs:
        value = returned.get(o)
        arriving = walk.at(value) if value is not None else {}
        for i in object_inputs:
            out[(i, o)] = arriving.get(i, kinds.NONE)
    return out


def process_relations(doc: YMap, sigs: dict[str, ProcSig]) -> dict[str, Relation]:
    """Every process's relation, composites composed along their bodies (29.8).

    In dependency order, so a composite invoking another already has it. The
    process graph is acyclic (10.2) and `recursive_process_dependency` has
    already reported it where it is not.

    This reports nothing. It is the semantic artifact a consumer reads, and no
    validation rule depends on it -- which is why `compartments` checks
    declarations only and this is a module of its own.
    """
    processes = doc.get("processes")
    out: dict[str, Relation] = {}
    if not isinstance(processes, YMap):
        return out

    for pname in dependency_order(processes):
        proc = processes.get(pname)
        sig = sigs.get(pname)
        if not isinstance(proc, YMap) or sig is None:
            continue
        if sig.kind != "composite":
            out[pname] = atomic_relation(proc, sig)
            continue
        body = proc.get("body")
        if not isinstance(body, YMap):
            continue
        out[pname] = composite_relation(body, sig, body_node_relations(body, sigs, out))
    return out


def body_node_relations(
    body: YMap, sigs: dict[str, ProcSig], relations: dict[str, Relation]
) -> dict[str, Relation]:
    """Each node of a body, by id, with the relation it has where it stands."""
    out: dict[str, Relation] = {}
    nodes = body.get("nodes")
    if not isinstance(nodes, YSeq):
        return out
    for item in nodes.items:
        if not isinstance(item, YMap):
            continue
        nid = item.get("id")
        relation = node_relation(item, sigs, relations)
        if isinstance(nid, YScalar) and relation is not None:
            out[nid.text] = relation
    return out


def _node_of(body: YMap, nid: str) -> YMap | None:
    nodes = body.get("nodes")
    if not isinstance(nodes, YSeq):
        return None
    for item in nodes.items:
        if isinstance(item, YMap):
            got = item.get("id")
            if isinstance(got, YScalar) and got.text == nid:
                return item
    return None


@dataclass(frozen=True)
class Endpoint:
    """A port named in a question: `[<node>.]inputs|outputs.<port>`.

    29.3 gives a *declaration* one input port and one output port, because an
    atomic process has no interior in which one thing is earlier than another. A
    question has a body to be earlier in, so it takes any two ports and the
    dependency order decides which is which (29.8).
    """

    node: str | None
    side: str
    port: str

    def __str__(self) -> str:
        return ".".join(part for part in (self.node, self.side, self.port) if part)


def parse_endpoint(text: str) -> Endpoint | None:
    """Read `inputs.plate`, `P1.outputs.tube`; `None` for anything else."""
    parts = text.split(".")
    if len(parts) == 2 and parts[0] in (INPUTS, "outputs"):
        return Endpoint(None, parts[0], parts[1])
    if len(parts) == 3 and parts[1] in (INPUTS, "outputs"):
        return Endpoint(parts[0], parts[1], parts[2])
    return None


def resolve(
    body: YMap,
    endpoint: Endpoint,
    sig: ProcSig,
    node_relations: dict[str, Relation] | None = None,
) -> Value | None:
    """The body value an endpoint names, or `None` where nothing is there.

    A node's *input* port resolves to the value bound to it. Seeding there and
    seeding at that value are the same question: a binding moves no content, so
    the edge carries `identity` and composing with it changes nothing.

    A port the process does not have resolves to nothing rather than to an
    unreached value, because `none` is an answer and "there is no such port" is
    not one.
    """
    if endpoint.node is None:
        if endpoint.side == INPUTS:
            port = sig.inputs.get(endpoint.port)
            if port is None or not port.object_bearing:
                return None
            return (INPUTS, endpoint.port)
        return _returns(body).get(endpoint.port)

    relation = (node_relations or {}).get(endpoint.node)
    if relation is None:
        return None
    if endpoint.side == "outputs":
        if not any(o == endpoint.port for _i, o in relation):
            return None
        return (endpoint.node, endpoint.port)
    if not any(i == endpoint.port for i, _o in relation):
        return None
    return sources(body).get((endpoint.node, endpoint.port))


def _position(walk: Walk, value: Value) -> int:
    """Where a value stands in the body's order; a composite input is first."""
    owner, _port = value
    return -1 if owner == INPUTS else walk.position.get(owner, len(walk.position))


@dataclass(frozen=True)
class Answer:
    """What a question about two ports gets back."""

    kind: str
    #: True where the body runs the other way: `from` is reachable from `to`,
    #: so the question was asked backwards. The pair then has no reading, and
    #: `none` would be indistinguishable from "no content crosses", which is a
    #: different statement.
    #:
    #: Two ports neither of which reaches the other are *not* this. Nothing
    #: connects them in either direction, and `none` says exactly that -- the
    #: body's order is a partial one, and two independent branches have no
    #: earlier and no later between them.
    out_of_order: bool = False
    #: Every body value the seed reaches, in the body's order, with the kind it
    #: arrives there by. One of them is the value asked about; the rest are
    #: where it came through, which is what a reader wants when the answer
    #: surprises them.
    reached: tuple[tuple[Value, str], ...] = ()
    #: The body value `to` named, so a reader can see which line of `reached`
    #: is the answer.
    asked: Value | None = None


def relate(
    body: YMap,
    sig: ProcSig,
    node_relations: dict[str, Relation],
    frm: Endpoint,
    to: Endpoint,
) -> Answer | None:
    """How content at `frm` may reach `to`, read on the body (29.8).

    `None` where either endpoint names nothing the body has. Where the two name
    one value the answer is `identity`: content is where it is. Where the body
    runs the other way the question is reported rather than answered.
    """
    from_value = resolve(body, frm, sig, node_relations)
    to_value = resolve(body, to, sig, node_relations)
    if from_value is None or to_value is None:
        return None
    if from_value == to_value:
        return Answer(kinds.IDENTITY)

    # Which of the two is the earlier is decided by reachability, not by a
    # position in some linear order: the body's order is partial, and a
    # linearisation would call one of two independent branches the earlier and
    # report the other question as backwards.
    forward = reaches(body, node_relations, from_value)
    if to_value not in forward and from_value in reaches(
        body, node_relations, to_value
    ):
        return Answer(kinds.NONE, out_of_order=True)
    # Where neither reaches the other the walk answers `none`, and that is a
    # statement: no content crosses, because nothing connects them.

    seed = str(frm)
    walk = walk_body(body, node_relations, {from_value: seed})
    reached = sorted(
        (
            (value, by[seed])
            for value, by in walk.reach.items()
            if seed in by and value != from_value
        ),
        key=lambda item: (_position(walk, item[0]), item[0]),
    )
    return Answer(
        walk.at(to_value).get(seed, kinds.NONE),
        reached=tuple(reached),
        asked=to_value,
    )


def pairs_touching(relation: Relation, side: str, port: str) -> list[tuple[str, str, str]]:
    """Every pair of a relation that one port takes part in, as (from, to, kind).

    A kind bounds a port *pair*, not a port (29.5), and the pairs 29.6 fills in
    by default are not written anywhere. Showing all of them is what keeps a
    `one_to_one` from being read as "one origin": the same-carrier `identity`
    nobody wrote is right there beside it.
    """
    out = []
    for (i, o), k in relation.items():
        if (side == INPUTS and i == port) or (side == "outputs" and o == port):
            out.append((i, o, k))
    return sorted(out)


@dataclass(frozen=True)
class Derivation:
    """A document's relations, or the reason there are none.

    `relations` is empty where the document did not validate. Deriving from an
    invalid document would mean reading sections no rule had vouched for, and
    the answer would look like an answer.
    """

    relations: dict[str, Relation]
    diagnostics: tuple
    root: YMap | None = None
    sigs: dict[str, ProcSig] = field(default_factory=dict)
    entry: str | None = None

    @property
    def ok(self) -> bool:
        return self.root is not None

    def body_of(self, pname: str) -> YMap | None:
        """The body of a composite, for a question asked inside one."""
        processes = self.root.get("processes") if self.root is not None else None
        proc = processes.get(pname) if isinstance(processes, YMap) else None
        body = proc.get("body") if isinstance(proc, YMap) else None
        return body if isinstance(body, YMap) else None


def _entry_name(root: YMap) -> str | None:
    """The process a document starts from: `entry`, or `main` (10.3)."""
    named = root.get("entry")
    if isinstance(named, YScalar):
        return named.text
    processes = root.get("processes")
    if isinstance(processes, YMap) and "main" in processes.keys():
        return "main"
    return None


def derive(
    source,
    *,
    mode: str = "strict",
    base_dir=None,
) -> Derivation:
    """Every process's compartment relation for a document (29.8).

    Takes what :func:`ofplang.validate.validate` takes -- a path or an
    already-expanded document -- and validates first: a
    relation derived from a document no rule has vouched for would read sections
    nothing checked, and would still look like an answer.

    The tree is loaded a second time after validation because the public result
    carries diagnostics and a plain document, not the position-carrying tree
    this walks. Loading twice is the cost of not having a second reader.
    """
    from ofplang.validate.imports import load_expanded
    from ofplang.validate.objects import build_signatures
    from ofplang.validate.types import build_env
    from ofplang.validate.validator import validate
    from ofplang.validate.yamlnode import from_object

    result = validate(source, mode=mode, base_dir=base_dir)
    if result.errors:
        return Derivation(relations={}, diagnostics=tuple(result.diagnostics))

    root: YNode
    if isinstance(source, YMap):
        root = source
    elif isinstance(source, dict):
        root = from_object(source)
    else:
        root = load_expanded(source, base_dir)
    if not isinstance(root, YMap):
        return Derivation(relations={}, diagnostics=tuple(result.diagnostics))

    env = build_env(root)
    sigs = build_signatures(root, env)
    return Derivation(
        relations=process_relations(root, sigs),
        diagnostics=tuple(result.diagnostics),
        root=root,
        sigs=sigs,
        entry=_entry_name(root),
    )
