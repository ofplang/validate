"""Deriving a compartment relation: the algebra, the node rules, the walk.

Intent: 29.9's checks read declarations, so the conformance suite observes them
and nothing else. 29.8 is normative about what a structured node and a composite
*mean*, and that meaning is derived rather than checked -- no diagnostic code
reports it, so no conformance case can pin it. These do.

Three layers, and each is pinned where it can go wrong:

  * the algebra (29.5), whose laws are what make the walk independent of the
    order it visits paths in;
  * the per-kind node rules (29.8), where a bound saturates or does not; and
  * the body walk, whose one real claim is that two paths arriving at one pair
    merge -- which is what makes a protocol that pools and redistributes read
    `opaque` rather than keeping a correspondence that is gone.
"""

from __future__ import annotations

import itertools

import pytest

from ofplang.validate import compartment_kinds as kinds
from ofplang.validate.compartment_relation import (
    body_node_ports,
    body_node_relations,
    derive,
    pairs_touching,
    relate,
)
from ofplang.validate.provenance import Endpoint, parse_endpoint

ALL = sorted(kinds.KINDS)


# --- the algebra (spec 29.5) -------------------------------------------------


@pytest.mark.parametrize("kind", ALL)
def test_every_kind_is_its_own_triple(kind: str) -> None:
    """A kind is a pair of bounds and an extent, and nothing else (29.4)."""
    triple = (kinds.origins(kind), kinds.targets(kind), kinds.extent(kind))
    assert kinds._BY_TRIPLE[triple] == kind


@pytest.mark.parametrize("kind", ALL)
def test_identity_is_the_unit_of_compose(kind: str) -> None:
    assert kinds.compose(kinds.IDENTITY, kind) == kind
    assert kinds.compose(kind, kinds.IDENTITY) == kind


@pytest.mark.parametrize("kind", ALL)
def test_none_is_the_zero_of_compose(kind: str) -> None:
    assert kinds.compose(kinds.NONE, kind) == kinds.NONE
    assert kinds.compose(kind, kinds.NONE) == kinds.NONE


@pytest.mark.parametrize("kind", ALL)
def test_compose_is_idempotent(kind: str) -> None:
    """What makes a `do_while` read the same however many rounds run (29.8)."""
    assert kinds.compose(kind, kind) == kind


@pytest.mark.parametrize("kind", ALL)
def test_none_is_the_unit_of_merge(kind: str) -> None:
    assert kinds.merge(kinds.NONE, kind) == kind


def test_identity_merged_with_itself_stays_identity() -> None:
    """Two paths that each keep content where it is keep it where it is."""
    assert kinds.merge(kinds.IDENTITY, kinds.IDENTITY) == kinds.IDENTITY


@pytest.mark.parametrize("a,b", list(itertools.product(ALL, ALL)))
def test_merge_and_join_are_commutative(a: str, b: str) -> None:
    assert kinds.merge(a, b) == kinds.merge(b, a)
    assert kinds.join(a, b) == kinds.join(b, a)


def _le(a: str, b: str) -> bool:
    """`a` claims no more than `b` on either bound or on the extent."""
    order = {kinds.ZERO: 0, kinds.ONE: 1, kinds.MANY: 2}
    reach = {kinds.EMPTY: 0, kinds.DIAGONAL: 1, kinds.FULL: 2}
    return (
        order[kinds.origins(a)] <= order[kinds.origins(b)]
        and order[kinds.targets(a)] <= order[kinds.targets(b)]
        and reach[kinds.extent(a)] <= reach[kinds.extent(b)]
    )


@pytest.mark.parametrize("a,b", list(itertools.product(ALL, ALL)))
def test_join_is_the_least_upper_bound(a: str, b: str) -> None:
    """A branch is no weaker than its stronger arm, and no stronger (29.5)."""
    joined = kinds.join(a, b)
    assert _le(a, joined) and _le(b, joined)
    assert all(not _le(c, joined) or c == joined for c in ALL if _le(a, c) and _le(b, c))


@pytest.mark.parametrize("a,b", list(itertools.product(ALL, ALL)))
def test_join_claims_no_more_than_merge(a: str, b: str) -> None:
    """Arms that cannot both run must not be read as if they both did."""
    assert _le(kinds.join(a, b), kinds.merge(a, b))


@pytest.mark.parametrize(
    "kind,origins_too,targets_too,expected",
    [
        (kinds.IDENTITY, True, False, kinds.MANY_TO_ONE),
        (kinds.IDENTITY, False, True, kinds.ONE_TO_MANY),
        (kinds.IDENTITY, True, True, kinds.OPAQUE),
        (kinds.ONE_TO_ONE, True, False, kinds.MANY_TO_ONE),
        (kinds.ONE_TO_MANY, True, False, kinds.OPAQUE),
        (kinds.MANY_TO_ONE, False, True, kinds.OPAQUE),
        (kinds.OPAQUE, True, True, kinds.OPAQUE),
    ],
)
def test_saturation_raises_one_bound(
    kind: str, origins_too: bool, targets_too: bool, expected: str
) -> None:
    assert (
        kinds.saturate(kind, origins_too=origins_too, targets_too=targets_too)
        == expected
    )


@pytest.mark.parametrize("origins_too,targets_too", [(True, False), (False, True), (True, True)])
def test_saturation_leaves_none_alone(origins_too: bool, targets_too: bool) -> None:
    """No path is no path at any traversal length (29.8)."""
    assert (
        kinds.saturate(kinds.NONE, origins_too=origins_too, targets_too=targets_too)
        == kinds.NONE
    )


# --- documents ---------------------------------------------------------------

PLATE = {"domain": "object", "compartments": {}}
TUBE = {"domain": "object"}


def _doc(processes: dict, entry: str, features: list[str] | None = None) -> dict:
    return {
        "spec_version": "0.6",
        "features": ["compartments", *(features or [])],
        "types": {"Plate96": PLATE, "Tube": TUBE},
        "processes": processes,
        "entry": entry,
    }


def _relations(doc: dict) -> dict:
    derived = derive(doc)
    assert derived.ok, [d.code for d in derived.diagnostics if d.severity == "error"]
    return derived.relations


def _port(type_name: str = "Plate96") -> dict:
    return {"type": type_name, "phase": "data"}


def _moves(src: str, dst: str, kind: str, types: tuple[str, str] = ("Plate96", "Plate96")) -> dict:
    """An atomic process with one input, one output, and one declared kind."""
    return {
        "kind": "atomic",
        "inputs": {src: _port(types[0])},
        "outputs": {dst: _port(types[1])},
        "objects": {"consume": [f"inputs.{src}"], "create": [f"outputs.{dst}"]},
        "compartment_map": [{"from": f"inputs.{src}", "to": f"outputs.{dst}", "kind": kind}],
    }


# --- what an atomic process declares (spec 29.6, 29.7) -----------------------


def test_a_process_that_declares_nothing_is_opaque_everywhere() -> None:
    """The bound v0 held before 29 existed, and the one 29.6 keeps for it."""
    doc = _doc(
        {
            "move": {
                "kind": "atomic",
                "inputs": {"plate": _port(), "tube": _port("Tube")},
                "outputs": {"plate": _port(), "tube": _port("Tube")},
                "objects": {
                    "map": {
                        "outputs.plate": "inputs.plate",
                        "outputs.tube": "inputs.tube",
                    }
                },
            }
        },
        "move",
    )
    assert set(_relations(doc)["move"].values()) == {"opaque"}


def test_the_marker_says_identity_within_a_carrier_and_none_across() -> None:
    """Both halves of what 29.7 states in one word."""
    doc = _doc(
        {
            "move": {
                "kind": "atomic",
                "inputs": {"plate": _port(), "tube": _port("Tube")},
                "outputs": {"plate": _port(), "tube": _port("Tube")},
                "behavior": ["compartment_identity_map"],
                "objects": {
                    "map": {
                        "outputs.plate": "inputs.plate",
                        "outputs.tube": "inputs.tube",
                    }
                },
            }
        },
        "move",
    )
    assert _relations(doc)["move"] == {
        ("plate", "plate"): "identity",
        ("tube", "tube"): "identity",
        ("plate", "tube"): "none",
        ("tube", "plate"): "none",
    }


def test_a_same_carrier_pair_no_entry_mentions_is_identity() -> None:
    """29.6's default, and why a process writing one entry writes only one."""
    doc = _doc(
        {
            "pool": {
                "kind": "atomic",
                "inputs": {"plate": _port(), "tube": _port("Tube")},
                "outputs": {"plate": _port(), "tube": _port("Tube")},
                "objects": {
                    "map": {
                        "outputs.plate": "inputs.plate",
                        "outputs.tube": "inputs.tube",
                    }
                },
                "compartment_map": [
                    {"from": "inputs.plate", "to": "outputs.tube", "kind": "many_to_one"},
                    {"from": "inputs.tube", "to": "outputs.plate", "kind": "none"},
                ],
            }
        },
        "pool",
    )
    relation = _relations(doc)["pool"]
    assert relation[("plate", "tube")] == "many_to_one"
    assert relation[("plate", "plate")] == "identity"
    assert relation[("tube", "tube")] == "identity"


# --- composing a body (spec 29.8) --------------------------------------------


def _chain(*kinds_in_order: str) -> dict:
    """A composite that sends one plate through one node per kind given."""
    steps = {
        f"step{i}": _moves("src", "dest", kind) for i, kind in enumerate(kinds_in_order)
    }
    nodes = []
    previous = "inputs.plate"
    for i in range(len(kinds_in_order)):
        nodes.append({"id": f"N{i}", "process": f"step{i}", "state": {"src": {"from": previous}}})
        previous = f"N{i}.dest"
    steps["run"] = {
        "kind": "composite",
        "inputs": {"plate": _port()},
        "outputs": {"plate": _port()},
        "body": {"nodes": nodes, "returns": {"plate": {"from": previous}}},
    }
    return _doc(steps, "run")


@pytest.mark.parametrize(
    "written,expected",
    [
        (("identity", "identity"), "identity"),
        (("identity", "one_to_one"), "one_to_one"),
        (("one_to_many", "many_to_one"), "opaque"),
        (("many_to_one", "one_to_many"), "opaque"),
        (("one_to_one", "none"), "none"),
        (("none", "one_to_one"), "none"),
    ],
)
def test_a_chain_of_nodes_composes(written: tuple[str, ...], expected: str) -> None:
    assert _relations(_chain(*written))["run"][("plate", "plate")] == expected


def test_a_none_in_the_middle_cuts_the_relation() -> None:
    """And it is a statement, not a loss: content entered somewhere later.

    29.8's point about the origin of a question being free is what this pins.
    Seeding the walk after the `none` leaves the rest of the protocol readable,
    which is why nothing here widens a `none` away.
    """
    doc = _chain("identity", "none", "identity")
    derived = derive(doc)
    assert derived.relations["run"][("plate", "plate")] == "none"

    body = derived.body_of("run")
    assert body is not None
    node_relations = body_node_relations(body, derived.sigs, derived.relations)
    answer = relate(
        body,
        derived.sigs["run"],
        node_relations,
        Endpoint("N1", "outputs", "dest"),
        Endpoint(None, "outputs", "plate"),
        node_ports=body_node_ports(body, derived.sigs),
    )
    assert answer is not None and answer.kind == "identity"


def test_two_paths_arriving_at_one_pair_merge() -> None:
    """A split and a rejoin: one well reaches the output twice over, so the
    output's origin bound is no longer one."""
    doc = _doc(
        {
            "split": {
                "kind": "atomic",
                "inputs": {"src": _port()},
                "outputs": {"a": _port(), "b": _port()},
                "objects": {"consume": ["inputs.src"], "create": ["outputs.a", "outputs.b"]},
                "compartment_map": [
                    {"from": "inputs.src", "to": "outputs.a", "kind": "identity"},
                    {"from": "inputs.src", "to": "outputs.b", "kind": "identity"},
                ],
            },
            "combine": {
                "kind": "atomic",
                "inputs": {"a": _port(), "b": _port()},
                "outputs": {"out": _port()},
                "objects": {
                    "consume": ["inputs.a", "inputs.b"],
                    "create": ["outputs.out"],
                },
                "compartment_map": [
                    {"from": "inputs.a", "to": "outputs.out", "kind": "identity"},
                    {"from": "inputs.b", "to": "outputs.out", "kind": "identity"},
                ],
            },
            "run": {
                "kind": "composite",
                "inputs": {"plate": _port()},
                "outputs": {"plate": _port()},
                "body": {
                    "nodes": [
                        {"id": "S", "process": "split", "state": {"src": {"from": "inputs.plate"}}},
                        {
                            "id": "C",
                            "process": "combine",
                            "state": {"a": {"from": "S.a"}, "b": {"from": "S.b"}},
                        },
                    ],
                    "returns": {"plate": {"from": "C.out"}},
                },
            },
        },
        "run",
    )
    assert _relations(doc)["run"][("plate", "plate")] == "identity"


# --- structured nodes (spec 29.8) --------------------------------------------


def _node_relation(doc: dict, process: str, node: str) -> dict:
    derived = derive(doc)
    assert derived.ok, [d.code for d in derived.diagnostics if d.severity == "error"]
    body = derived.body_of(process)
    assert body is not None
    return body_node_relations(body, derived.sigs, derived.relations)[node]


def _folded(entries: list[dict], carries: tuple[str, ...] = ("pool",)) -> dict:
    """A `fold` over `plates`, carrying one or two Objects, with `entries` the
    target's whole declared relation."""
    carry_types = {"pool": "Tube", "rack": "Plate96"}
    inputs = {"plate": _port(), **{c: _port(carry_types[c]) for c in carries}}
    outputs = dict(inputs)
    node_outputs = {"plate": {"mode": "collect"}}
    node_outputs.update({c: {"mode": "carry"} for c in carries})
    return _doc(
        {
            "one_round": {
                "kind": "atomic",
                "inputs": inputs,
                "outputs": outputs,
                "objects": {"map": {f"outputs.{n}": f"inputs.{n}" for n in inputs}},
                "compartment_map": entries,
            },
            "run": {
                "kind": "composite",
                "inputs": {
                    "plates": {"type": "Array<Plate96>", "phase": "data"},
                    **{c: _port(carry_types[c]) for c in carries},
                },
                "outputs": {
                    "plates": {"type": "Array<Plate96>", "phase": "data"},
                    **{c: _port(carry_types[c]) for c in carries},
                },
                "body": {
                    "nodes": [
                        {
                            "id": "F",
                            "kind": "fold",
                            "process": "one_round",
                            "carry": {c: {"from": f"inputs.{c}"} for c in carries},
                            "each": {"plate": {"from": "inputs.plates"}},
                            "outputs": node_outputs,
                        }
                    ],
                    "returns": {
                        "plates": {"from": "F.plate"},
                        **{c: {"from": f"F.{c}"} for c in carries},
                    },
                },
            },
        },
        "run",
        features=["node_fold"],
    )


def test_fold_each_to_collect_is_unchanged() -> None:
    """The one edge a `fold` has that a `map` also has: one path, no merge."""
    doc = _folded(
        [
            {"from": "inputs.plate", "to": "outputs.plate", "kind": "one_to_one"},
            {"from": "inputs.plate", "to": "outputs.pool", "kind": "one_to_one"},
            {"from": "inputs.pool", "to": "outputs.plate", "kind": "none"},
        ]
    )
    relation = _node_relation(doc, "run", "F")
    assert relation[("plate", "plate")] == "one_to_one"


def test_fold_each_to_carry_saturates_the_origin_bound() -> None:
    """L invocations write into one carry, so its content has many origins."""
    doc = _folded(
        [
            {"from": "inputs.plate", "to": "outputs.plate", "kind": "one_to_one"},
            {"from": "inputs.plate", "to": "outputs.pool", "kind": "one_to_one"},
            {"from": "inputs.pool", "to": "outputs.plate", "kind": "none"},
        ]
    )
    assert _node_relation(doc, "run", "F")[("plate", "pool")] == "many_to_one"


def test_fold_carry_to_collect_saturates_the_target_bound() -> None:
    """One carry is read by L invocations, so its content has many targets."""
    doc = _folded(
        [
            {"from": "inputs.plate", "to": "outputs.plate", "kind": "one_to_one"},
            {"from": "inputs.plate", "to": "outputs.pool", "kind": "none"},
            {"from": "inputs.pool", "to": "outputs.plate", "kind": "one_to_one"},
        ]
    )
    assert _node_relation(doc, "run", "F")[("pool", "plate")] == "one_to_many"


def test_fold_through_a_carry_and_back_out_is_opaque() -> None:
    """Pooling and redistributing destroys the correspondence, and says so.

    The direct `each` -> `collect` path is `identity` and crosses no element.
    The other runs `each` -> carry -> `collect`, and `many_to_one` composed
    with `one_to_many` is many:many; merging the two gives `opaque`.
    """
    doc = _folded(
        [
            {"from": "inputs.plate", "to": "outputs.plate", "kind": "identity"},
            {"from": "inputs.plate", "to": "outputs.pool", "kind": "many_to_one"},
            {"from": "inputs.pool", "to": "outputs.plate", "kind": "one_to_many"},
        ]
    )
    assert _node_relation(doc, "run", "F")[("plate", "plate")] == "opaque"


def test_fold_between_two_carries_saturates_both_bounds() -> None:
    """Content may cross at any invocation, so neither bound survives."""
    doc = _folded(
        [
            {"from": "inputs.plate", "to": "outputs.plate", "kind": "one_to_one"},
            {"from": "inputs.plate", "to": "outputs.pool", "kind": "none"},
            {"from": "inputs.plate", "to": "outputs.rack", "kind": "none"},
            {"from": "inputs.pool", "to": "outputs.plate", "kind": "none"},
            {"from": "inputs.pool", "to": "outputs.rack", "kind": "one_to_one"},
            {"from": "inputs.rack", "to": "outputs.plate", "kind": "none"},
            {"from": "inputs.rack", "to": "outputs.pool", "kind": "none"},
        ],
        carries=("pool", "rack"),
    )
    assert _node_relation(doc, "run", "F")[("pool", "rack")] == "opaque"


def test_fold_widens_a_carrys_none_to_itself_to_identity() -> None:
    """The one rule 29.8 states for `fold`: an empty `each` returns the carry
    untouched (18.2), which `none` -- and only `none` -- would contradict."""
    doc = _folded(
        [
            {"from": "inputs.plate", "to": "outputs.plate", "kind": "one_to_one"},
            {"from": "inputs.plate", "to": "outputs.pool", "kind": "none"},
            {"from": "inputs.pool", "to": "outputs.plate", "kind": "none"},
            {"from": "inputs.pool", "to": "outputs.pool", "kind": "none"},
        ]
    )
    assert _node_relation(doc, "run", "F")[("pool", "pool")] == "identity"


def _looped(entries: list[dict], carries: tuple[str, ...]) -> dict:
    inputs = {c: _port() for c in carries}
    outputs = {**inputs, "more": {"type": "Bool", "phase": "data"}}
    node_outputs = {c: {"mode": "carry"} for c in carries}
    node_outputs["more"] = {"mode": "drop"}
    return _doc(
        {
            "one_round": {
                "kind": "atomic",
                "inputs": inputs,
                "outputs": outputs,
                "objects": {"map": {f"outputs.{c}": f"inputs.{c}" for c in carries}},
                "compartment_map": entries,
            },
            "run": {
                "kind": "composite",
                "inputs": {c: _port() for c in carries},
                "outputs": {c: _port() for c in carries},
                "body": {
                    "nodes": [
                        {
                            "id": "L",
                            "kind": "do_while",
                            "process": "one_round",
                            "carry": {c: {"from": f"inputs.{c}"} for c in carries},
                            "condition": {"output": "more"},
                            "max_iterations": {"value": 10},
                            "outputs": node_outputs,
                        }
                    ],
                    "returns": {c: {"from": f"L.{c}"} for c in carries},
                },
            },
        },
        "run",
        features=["node_do_while"],
    )


def test_do_while_keeps_a_carrys_relation_to_itself() -> None:
    """Every kind is idempotent, so the node reads the same however many rounds
    run -- and a `do_while` invokes its target at least once (19), so nothing
    widens its `none` the way a `fold`'s is widened."""
    doc = _looped(
        [{"from": "inputs.plate", "to": "outputs.plate", "kind": "one_to_one"}],
        carries=("plate",),
    )
    assert _node_relation(doc, "run", "L")[("plate", "plate")] == "one_to_one"


def test_do_while_between_two_carries_is_opaque() -> None:
    """One path per round, all on one pair, so 29.5 merges them."""
    doc = _looped(
        [
            {"from": "inputs.src", "to": "outputs.src", "kind": "one_to_one"},
            {"from": "inputs.src", "to": "outputs.dst", "kind": "one_to_one"},
            {"from": "inputs.dst", "to": "outputs.src", "kind": "none"},
            {"from": "inputs.dst", "to": "outputs.dst", "kind": "one_to_one"},
        ],
        carries=("src", "dst"),
    )
    assert _node_relation(doc, "run", "L")[("src", "dst")] == "opaque"


def test_map_carries_its_targets_relation_unchanged() -> None:
    """21 gives a `map` `each` and `bind`, and 11 keeps `bind` to Pure Data, so
    no relation can cross two elements and no bound saturates."""
    doc = _doc(
        {
            "pool_one": _moves("plate", "tube", "many_to_one", ("Plate96", "Tube")),
            "run": {
                "kind": "composite",
                "inputs": {"plates": {"type": "Array<Plate96>", "phase": "data"}},
                "outputs": {"tubes": {"type": "Array<Tube>", "phase": "data"}},
                "body": {
                    "nodes": [
                        {
                            "id": "M",
                            "kind": "map",
                            "process": "pool_one",
                            "each": {"plate": {"from": "inputs.plates"}},
                        }
                    ],
                    "returns": {"tubes": {"from": "M.tube"}},
                },
            },
        },
        "run",
        features=["node_map"],
    )
    assert _relations(doc)["run"][("plates", "tubes")] == "many_to_one"


@pytest.mark.parametrize(
    "written,expected",
    [
        (None, "opaque"),
        ("one_to_one", "one_to_one"),
        ("one_to_many", "one_to_many"),
        ("many_to_one", "many_to_one"),
        ("none", "none"),
    ],
)
def test_a_single_compartment_kind_separates_once_a_map_lifts_it(
    written: str | None, expected: str
) -> None:
    """On a tube against a tube the five kinds but `none` coincide (29.4); a
    `map` carries the kind unchanged onto `Array<Tube>` (29.8), where they do
    not. The shape of growth_curve: two tube-to-tube transfers, each mapped."""
    entry = {"from": "inputs.src", "to": "outputs.dest"}
    if written is not None:
        entry["kind"] = written
    transfer = {
        "kind": "atomic",
        "inputs": {"src": _port("Tube")},
        "outputs": {"dest": _port("Tube")},
        "objects": {"consume": ["inputs.src"], "create": ["outputs.dest"]},
        "compartment_map": [entry],
    }
    doc = _doc(
        {
            "transfer": transfer,
            "run": {
                "kind": "composite",
                "inputs": {"tubes": {"type": "Array<Tube>", "phase": "data"}},
                "outputs": {"tubes": {"type": "Array<Tube>", "phase": "data"}},
                "body": {
                    "nodes": [
                        {
                            "id": "M1",
                            "kind": "map",
                            "process": "transfer",
                            "each": {"src": {"from": "inputs.tubes"}},
                        },
                        {
                            "id": "M2",
                            "kind": "map",
                            "process": "transfer",
                            "each": {"src": {"from": "M1.dest"}},
                        },
                    ],
                    "returns": {"tubes": {"from": "M2.dest"}},
                },
            },
        },
        "run",
        features=["node_map"],
    )
    derived = derive(doc)
    assert derived.ok
    assert not [d for d in derived.diagnostics if d.severity == "warning"]
    assert derived.relations["run"][("tubes", "tubes")] == expected


def _branched(else_arm: bool) -> dict:
    processes = {
        "rearrange": {
            "kind": "atomic",
            "inputs": {"plate": _port()},
            "outputs": {"plate": _port()},
            "objects": {"map": {"outputs.plate": "inputs.plate"}},
            "compartment_map": [
                {"from": "inputs.plate", "to": "outputs.plate", "kind": "one_to_one"}
            ],
        },
        "pool_into": {
            "kind": "atomic",
            "inputs": {"plate": _port()},
            "outputs": {"plate": _port()},
            "objects": {"map": {"outputs.plate": "inputs.plate"}},
            "compartment_map": [
                {"from": "inputs.plate", "to": "outputs.plate", "kind": "many_to_one"}
            ],
        },
    }
    node = {
        "id": "B",
        "kind": "branch",
        "condition": {"from": "inputs.flag"},
        "args": {"plate": {"from": "inputs.plate"}},
        "then": {"process": "rearrange"},
        "outputs": {"plate": {"mode": "common"}},
    }
    if else_arm:
        node["else"] = {"process": "pool_into"}
    processes["run"] = {
        "kind": "composite",
        "inputs": {"plate": _port(), "flag": {"type": "Bool", "phase": "data"}},
        "outputs": {"plate": _port()},
        "body": {"nodes": [node], "returns": {"plate": {"from": "B.plate"}}},
    }
    return _doc(processes, "run", features=["node_branch"])


def test_a_branch_joins_its_arms_rather_than_merging_them() -> None:
    """The two arms do not both happen. `one_to_one` is (1, 1) and
    `many_to_one` is (many, 1); the join keeps the bound neither arm was ever
    in doubt about, where merging would throw it away."""
    assert _relations(_branched(else_arm=True))["run"][("plate", "plate")] == "many_to_one"


def test_an_omitted_else_contributes_the_identity_map() -> None:
    """20's implicit arm returns each branch argument as the same-name output
    with the same identity, so the join with it changes nothing here."""
    assert _relations(_branched(else_arm=False))["run"][("plate", "plate")] == "one_to_one"


# --- asking a question (spec 29.3, 29.8) -------------------------------------


@pytest.mark.parametrize(
    "text,expected",
    [
        ("inputs.plate", Endpoint(None, "inputs", "plate")),
        ("outputs.plate", Endpoint(None, "outputs", "plate")),
        ("N1.inputs.src", Endpoint("N1", "inputs", "src")),
        ("N1.outputs.dest", Endpoint("N1", "outputs", "dest")),
        ("plate", None),
        ("N1.state.src", None),
        ("a.b.c.d", None),
    ],
)
def test_an_endpoint_is_a_side_and_a_port(text: str, expected: Endpoint | None) -> None:
    assert parse_endpoint(text) == expected


def _ask(doc: dict, frm: Endpoint, to: Endpoint):
    derived = derive(doc)
    assert derived.ok
    body = derived.body_of("run")
    assert body is not None
    return relate(
        body,
        derived.sigs["run"],
        body_node_relations(body, derived.sigs, derived.relations),
        frm,
        to,
        node_ports=body_node_ports(body, derived.sigs),
    )


def test_a_question_may_be_asked_between_two_node_ports() -> None:
    """29.3 restricts a *declaration* to one input and one output because an
    atomic process has no interior. A question has a body to be asked in."""
    answer = _ask(
        _chain("one_to_one", "many_to_one", "identity"),
        Endpoint("N1", "inputs", "src"),
        Endpoint("N2", "outputs", "dest"),
    )
    assert answer is not None and answer.kind == "many_to_one"


def test_a_question_asked_backwards_is_reported_rather_than_answered() -> None:
    """`none` would be indistinguishable from "no content crosses", which is a
    different statement."""
    answer = _ask(
        _chain("identity", "identity"),
        Endpoint("N1", "outputs", "dest"),
        Endpoint("N0", "inputs", "src"),
    )
    assert answer is not None and answer.out_of_order


def _two_branches() -> dict:
    """Two nodes neither of which reads the other, and a third after one."""
    return _doc(
        {
            "step": _moves("src", "dest", "identity"),
            "run": {
                "kind": "composite",
                "inputs": {"p": _port(), "q": _port()},
                "outputs": {"p": _port(), "q": _port()},
                "body": {
                    "nodes": [
                        {"id": "A", "process": "step", "state": {"src": {"from": "inputs.p"}}},
                        {"id": "B", "process": "step", "state": {"src": {"from": "inputs.q"}}},
                        {"id": "C", "process": "step", "state": {"src": {"from": "A.dest"}}},
                    ],
                    "returns": {"p": {"from": "C.dest"}, "q": {"from": "B.dest"}},
                },
            },
        },
        "run",
    )


@pytest.mark.parametrize("first,second", [("A", "B"), ("B", "A")])
def test_two_independent_branches_have_no_earlier_and_no_later(
    first: str, second: str
) -> None:
    """The body's order is partial. Neither node reaches the other, so `none`
    is the answer both ways round -- and it is a statement, not a refusal:
    nothing connects them, so no content crosses.

    Comparing positions in a linearisation instead would call one of the two
    the earlier and report the other question as backwards, which makes the
    same pair of ports answer differently depending on which way it is asked.
    """
    answer = _ask(
        _two_branches(),
        Endpoint(first, "outputs", "dest"),
        Endpoint(second, "outputs", "dest"),
    )
    assert answer is not None
    assert answer.kind == "none" and not answer.out_of_order


def test_a_node_that_does_reach_the_other_is_still_ordered() -> None:
    """C reads A, so the pair has a reading one way and is backwards the other."""
    doc = _two_branches()
    forward = _ask(doc, Endpoint("A", "outputs", "dest"), Endpoint("C", "outputs", "dest"))
    backward = _ask(doc, Endpoint("C", "outputs", "dest"), Endpoint("A", "outputs", "dest"))
    assert forward is not None and forward.kind == "identity"
    assert backward is not None and backward.out_of_order


def test_a_nodes_own_output_is_after_its_own_input() -> None:
    """A node input resolves to the value bound to it, which is earlier."""
    answer = _ask(
        _two_branches(), Endpoint("A", "outputs", "dest"), Endpoint("A", "inputs", "src")
    )
    assert answer is not None and answer.out_of_order


def test_structural_order_does_not_depend_on_what_crosses() -> None:
    """A node's output is after its input even where nothing crosses between
    them. Which of two ports is the earlier is not a question about content."""
    answer = _ask(
        _chain("none", "identity"),
        Endpoint("N1", "outputs", "dest"),
        Endpoint("N0", "inputs", "src"),
    )
    assert answer is not None and answer.out_of_order


def test_a_port_the_process_does_not_have_is_not_an_answer() -> None:
    answer = _ask(
        _chain("identity"), Endpoint(None, "inputs", "nope"), Endpoint(None, "outputs", "plate")
    )
    assert answer is None


def test_every_pair_a_port_takes_part_in_is_listed() -> None:
    """A kind bounds a pair, not a port (29.5). The `identity` 29.6 fills in is
    written nowhere, and is exactly what a reader of a `many_to_one` needs
    beside it."""
    relation = _relations(
        _doc(
            {
                "pool": {
                    "kind": "atomic",
                    "inputs": {"plate": _port(), "tube": _port("Tube")},
                    "outputs": {"tube": _port("Tube")},
                    "objects": {
                        "consume": ["inputs.plate", "inputs.tube"],
                        "create": ["outputs.tube"],
                    },
                    "compartment_map": [
                        {"from": "inputs.plate", "to": "outputs.tube", "kind": "many_to_one"},
                        {"from": "inputs.tube", "to": "outputs.tube", "kind": "identity"},
                    ],
                }
            },
            "pool",
        )
    )["pool"]
    assert pairs_touching(relation, "outputs", "tube") == [
        ("plate", "tube", "many_to_one"),
        ("tube", "tube", "identity"),
    ]


# --- the command line --------------------------------------------------------


def test_an_invalid_document_derives_nothing() -> None:
    """A relation read off a document no rule has vouched for would still look
    like an answer."""
    derived = derive({"spec_version": "0.6", "processes": {}})
    assert not derived.ok and derived.relations == {}


# --- content that goes out and comes back (spec 29.5, 29.8) ------------------


def _one_way(src: str, dst: str) -> dict:
    """Two carriers; content moves from one into the other and not back."""
    return {
        "kind": "atomic",
        "inputs": {"p": _port(), "q": _port()},
        "outputs": {"p": _port(), "q": _port()},
        "objects": {"map": {"outputs.p": "inputs.p", "outputs.q": "inputs.q"}},
        "compartment_map": [
            {"from": f"inputs.{src}", "to": f"outputs.{dst}", "kind": "one_to_one"},
            {"from": f"inputs.{dst}", "to": f"outputs.{src}", "kind": "none"},
        ],
    }


def test_content_may_leave_a_carrier_and_come_back_to_it() -> None:
    """A body is a DAG -- `node_dependency_cycle` sees to that -- but a *carrier*
    is not a value, and nothing stops content leaving one and returning.

    Here `p` pours into `q` at one node and `q` pours into `p` at the next. The
    (p, p) pair then has two routes, the one that stayed and the one that went
    round, and 29.5 merges them: `identity` added to `one_to_one` is `opaque`.
    Which is the truth -- a well of the plate that comes out may hold what two
    wells of the plate that went in held.
    """
    doc = _doc(
        {
            "pq": _one_way("p", "q"),
            "qp": _one_way("q", "p"),
            "run": {
                "kind": "composite",
                "inputs": {"p": _port(), "q": _port()},
                "outputs": {"p": _port(), "q": _port()},
                "body": {
                    "nodes": [
                        {
                            "id": "N1",
                            "process": "pq",
                            "state": {"p": {"from": "inputs.p"}, "q": {"from": "inputs.q"}},
                        },
                        {
                            "id": "N2",
                            "process": "qp",
                            "state": {"p": {"from": "N1.p"}, "q": {"from": "N1.q"}},
                        },
                    ],
                    "returns": {"p": {"from": "N2.p"}, "q": {"from": "N2.q"}},
                },
            },
        },
        "run",
    )
    relation = _relations(doc)["run"]
    assert relation[("p", "p")] == "opaque"
    assert relation[("p", "q")] == "one_to_one"
    assert relation[("q", "p")] == "one_to_one"


def _cycling(extra: list[dict], carries: tuple[str, ...] = ("p", "q")) -> dict:
    """A `fold` whose two carries pour into each other every invocation."""
    ports = {"plate": _port(), **{c: _port() for c in carries}}
    entries = [
        {"from": "inputs.p", "to": "outputs.q", "kind": "one_to_one"},
        {"from": "inputs.q", "to": "outputs.p", "kind": "one_to_one"},
        *extra,
    ]
    written = {(e["from"], e["to"]) for e in entries}
    for i in ports:
        for o in ports:
            if i != o and (f"inputs.{i}", f"outputs.{o}") not in written:
                entries.append({"from": f"inputs.{i}", "to": f"outputs.{o}", "kind": "none"})
    return _doc(
        {
            "round": {
                "kind": "atomic",
                "inputs": ports,
                "outputs": dict(ports),
                "objects": {"map": {f"outputs.{n}": f"inputs.{n}" for n in ports}},
                "compartment_map": entries,
            },
            "run": {
                "kind": "composite",
                "inputs": {
                    "plates": {"type": "Array<Plate96>", "phase": "data"},
                    **{c: _port() for c in carries},
                },
                "outputs": {
                    "plates": {"type": "Array<Plate96>", "phase": "data"},
                    **{c: _port() for c in carries},
                },
                "body": {
                    "nodes": [
                        {
                            "id": "F",
                            "kind": "fold",
                            "process": "round",
                            "carry": {c: {"from": f"inputs.{c}"} for c in carries},
                            "each": {"plate": {"from": "inputs.plates"}},
                            "outputs": {
                                "plate": {"mode": "collect"},
                                **{c: {"mode": "carry"} for c in carries},
                            },
                        }
                    ],
                    "returns": {
                        "plates": {"from": "F.plate"},
                        **{c: {"from": f"F.{c}"} for c in carries},
                    },
                },
            },
        },
        "run",
        features=["node_fold"],
    )


def test_a_round_trip_between_two_carries_saturates_every_pair_it_touches() -> None:
    """The one place a genuine cycle lives: a carry outlives an invocation, so
    over L rounds content crosses and crosses back without bound.

    Nothing special computes this. An edge between two *distinct* carry ports
    already saturates both bounds (29.8), so it is `opaque` or `none` before
    any cycle is considered, and a round trip needs two distinct carries -- a
    carry's edge to *itself* is the one thread, not a second route. So the
    moment a path closes a cycle it is at the top of the lattice already, and
    no bound can be left standing by a loop.
    """
    relation = _node_relation(
        _cycling([{"from": "inputs.p", "to": "outputs.plate", "kind": "one_to_one"}]),
        "run",
        "F",
    )
    for pair in (("p", "p"), ("q", "q"), ("p", "q"), ("q", "p")):
        assert relation[pair] == "opaque", pair


def test_a_carry_on_a_cycle_cannot_hand_a_tight_bound_to_a_collect() -> None:
    """`p` pours into the collect output by `one_to_one`, which saturated alone
    would read `one_to_many`. But `p` sits on a cycle with `q`, so what is in
    `p` at a later round is not what went in, and the pair is `opaque`."""
    relation = _node_relation(
        _cycling([{"from": "inputs.p", "to": "outputs.plate", "kind": "one_to_one"}]),
        "run",
        "F",
    )
    assert relation[("p", "plate")] == "opaque"


def test_an_each_port_feeding_a_carry_on_a_cycle_is_opaque_too() -> None:
    """The same from the other side: content enters the cycle and is lost in it."""
    relation = _node_relation(
        _cycling([{"from": "inputs.plate", "to": "outputs.p", "kind": "one_to_one"}]),
        "run",
        "F",
    )
    assert relation[("plate", "p")] == "opaque"
