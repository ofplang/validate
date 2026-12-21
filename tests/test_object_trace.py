"""Following one Object through a body: the chain, its ends, and sameness.

Intent: the validator computes a skeleton to check it (13) and throws away the
one thing a reader wants -- which Object, and where it came from. These pin the
reading that is kept instead:

  * the chain runs both ways, because `phi` is a partial injection (12.4.1) and
    a body value has one use (12.2);
  * each end is named in the vocabulary of 13.1, so a chain that stops says why;
  * `consume` + `create` is not a continuation (13.2), which is the one place
    the Object layer and the compartment layer answer differently about the
    same pair of ports -- and both are right.
"""

from __future__ import annotations

import pytest

from ofplang.validate.compartment_relation import derive
from ofplang.validate.object_trace import (
    body_node_skeletons,
    provenance_of,
    resolve,
    same_object,
    trace,
)
from ofplang.validate.provenance import Endpoint
from ofplang.validate.skeleton import CONSUMED, CREATED, INPUTS, RETURNS

PLATE = {"domain": "object", "compartments": {}}
TUBE = {"domain": "object"}


def _port(type_name: str = "Plate96") -> dict:
    return {"type": type_name, "phase": "data"}


def _doc(processes: dict, entry: str) -> dict:
    return {
        "spec_version": "0.6",
        "features": ["compartments"],
        "types": {"Plate96": PLATE, "Tube": TUBE},
        "processes": processes,
        "entry": entry,
    }


#: A process that keeps the Object: one plate in, the same plate out (15).
KEEP = {
    "kind": "atomic",
    "inputs": {"plate": _port()},
    "outputs": {"plate": _port()},
    "behavior": ["compartment_identity_map"],
    "objects": {"map": {"outputs.plate": "inputs.plate"}},
}

#: A process that replaces the carrier: the plate that goes in is gone, and the
#: one that comes out is a new Object (13.2). Its content crosses all the same,
#: which is a cross-carrier pair and so needs an entry (29.6).
REPLACE = {
    "kind": "atomic",
    "inputs": {"src": _port()},
    "outputs": {"dest": _port()},
    "objects": {"consume": ["inputs.src"], "create": ["outputs.dest"]},
    "compartment_map": [
        {"from": "inputs.src", "to": "outputs.dest", "kind": "identity"}
    ],
}

DISCARD = {
    "kind": "atomic",
    "inputs": {"plate": _port()},
    "objects": {"consume": ["inputs.plate"]},
}


def _kept() -> dict:
    """Two nodes that keep the Object, and a return."""
    return _doc(
        {
            "keep": KEEP,
            "run": {
                "kind": "composite",
                "inputs": {"plate": _port()},
                "outputs": {"plate": _port()},
                "body": {
                    "nodes": [
                        {
                            "id": "A",
                            "process": "keep",
                            "state": {"plate": {"from": "inputs.plate"}},
                        },
                        {"id": "B", "process": "keep", "state": {"plate": {"from": "A.plate"}}},
                    ],
                    "returns": {"plate": {"from": "B.plate"}},
                },
            },
        },
        "run",
    )


def _replaced() -> dict:
    """One node replaces the carrier part way along."""
    return _doc(
        {
            "keep": KEEP,
            "replace": REPLACE,
            "run": {
                "kind": "composite",
                "inputs": {"plate": _port()},
                "outputs": {"plate": _port()},
                "body": {
                    "nodes": [
                        {
                            "id": "A",
                            "process": "keep",
                            "state": {"plate": {"from": "inputs.plate"}},
                        },
                        {"id": "R", "process": "replace", "state": {"src": {"from": "A.plate"}}},
                        {"id": "B", "process": "keep", "state": {"plate": {"from": "R.dest"}}},
                    ],
                    "returns": {"plate": {"from": "B.plate"}},
                },
            },
        },
        "run",
    )


def _discarded() -> dict:
    return _doc(
        {
            "keep": KEEP,
            "discard": DISCARD,
            "run": {
                "kind": "composite",
                "inputs": {"plate": _port()},
                "outputs": {},
                "body": {
                    "nodes": [
                        {
                            "id": "A",
                            "process": "keep",
                            "state": {"plate": {"from": "inputs.plate"}},
                        },
                        {"id": "D", "process": "discard", "state": {"plate": {"from": "A.plate"}}},
                    ]
                },
            },
        },
        "run",
    )


def _read(doc: dict, pname: str = "run"):
    tracing = trace(doc)
    assert tracing.ok, [d.code for d in tracing.diagnostics if d.severity == "error"]
    body = tracing.body_of(pname)
    assert body is not None
    return tracing, body, body_node_skeletons(body, tracing.sigs, tracing.skeletons)


def _at(doc: dict, endpoint: Endpoint, pname: str = "run"):
    tracing, body, nsk = _read(doc, pname)
    return provenance_of(body, tracing.sigs[pname], nsk, endpoint)


def _same(doc: dict, frm: Endpoint, to: Endpoint, pname: str = "run"):
    tracing, body, nsk = _read(doc, pname)
    return same_object(body, tracing.sigs[pname], nsk, frm, to)


# --- the chain and its two ends (spec 12.4.5, 13.1) --------------------------


def test_a_chain_reads_in_the_bodys_order_from_boundary_to_boundary() -> None:
    found = _at(_kept(), Endpoint(None, "inputs", "plate"))
    assert found is not None
    assert found.before.ending == INPUTS and found.before.steps == ()
    assert found.after.ending == RETURNS and found.after.at == "plate"
    assert [s.node for s in found.after.steps] == ["A", "B"]


def test_a_chain_ends_where_a_node_consumes_it() -> None:
    """Not "nothing further is known": 13.1 gives the slot the fate `consume`,
    and the Object's life ends there."""
    found = _at(_discarded(), Endpoint(None, "inputs", "plate"))
    assert found is not None
    assert found.after.ending == CONSUMED and found.after.at == "D"


def test_a_chain_begins_where_a_node_creates_it() -> None:
    found = _at(_replaced(), Endpoint("R", "outputs", "dest"))
    assert found is not None
    assert found.before.ending == CREATED and found.before.at == "R"
    assert found.before.creation_point == "R"
    assert found.before.steps == ()


def test_walking_back_from_the_end_reaches_the_beginning() -> None:
    """The chain runs backwards because `phi` is injective and an input port
    has indegree one -- which is what the compartment layer cannot do."""
    found = _at(_kept(), Endpoint(None, "outputs", "plate"))
    assert found is not None
    assert found.before.ending == INPUTS and found.before.at == "plate"
    assert [s.node for s in found.before.steps] == ["A", "B"]


def test_a_nodes_input_port_names_the_value_bound_to_it() -> None:
    """A binding carries identity and is not a step of its own."""
    tracing, body, nsk = _read(_kept())
    assert resolve(body, Endpoint("B", "inputs", "plate"), tracing.sigs["run"], nsk) == (
        "A",
        "plate",
    )


def test_a_port_holding_no_object_is_not_an_answer() -> None:
    tracing, body, nsk = _read(_kept())
    assert resolve(body, Endpoint(None, "inputs", "nope"), tracing.sigs["run"], nsk) is None
    assert resolve(body, Endpoint("Z", "outputs", "plate"), tracing.sigs["run"], nsk) is None


# --- consume + create is not a continuation (spec 13.2) ----------------------


def test_consume_and_create_do_not_join_into_one_object() -> None:
    """Both sit outside `phi` by construction (12.4.1), so the chain has
    nowhere to go. The process declaring them is saying it replaced the
    carrier, which is why this is a statement and not a gap."""
    answer = _same(
        _replaced(), Endpoint(None, "inputs", "plate"), Endpoint(None, "outputs", "plate")
    )
    assert answer is not None and not answer.same


def test_the_two_layers_answer_the_same_pair_differently_and_both_are_right() -> None:
    """The Object ends and another begins; the content crosses well for well.
    This is the one example that needs both subcommands to be read."""
    doc = _replaced()
    objects = _same(
        doc, Endpoint(None, "inputs", "plate"), Endpoint(None, "outputs", "plate")
    )
    content = derive(doc).relations["run"][("plate", "plate")]
    assert objects is not None and not objects.same
    assert content == "identity"


# --- whether two ports hold one Object (spec 12.2) ---------------------------


def test_two_ports_on_one_chain_hold_one_object() -> None:
    answer = _same(
        _kept(), Endpoint(None, "inputs", "plate"), Endpoint("B", "outputs", "plate")
    )
    assert answer is not None and answer.same and answer.kind == "identity"
    assert [s.node for s in answer.steps] == ["A", "B"]


def test_sameness_is_symmetric() -> None:
    """Holding one Object is not directed, unlike content moving between two
    ports, so the answer does not depend on which way round it is asked."""
    doc = _kept()
    a, b = Endpoint(None, "inputs", "plate"), Endpoint("B", "outputs", "plate")
    forward, backward = _same(doc, a, b), _same(doc, b, a)
    assert forward is not None and backward is not None
    assert forward.same and backward.same
    assert forward.kind == backward.kind
    assert [s.node for s in forward.steps] == [s.node for s in backward.steps]


def test_a_port_holding_nothing_makes_the_question_unanswerable() -> None:
    answer = _same(
        _kept(), Endpoint(None, "inputs", "nope"), Endpoint(None, "outputs", "plate")
    )
    assert answer is None


# --- the document as a whole -------------------------------------------------


def test_an_invalid_document_is_not_traced() -> None:
    tracing = trace({"spec_version": "0.6", "processes": {}})
    assert not tracing.ok and tracing.skeletons == {}


@pytest.mark.parametrize("pname,expected", [("keep", {"plate": ("plate", "identity")})])
def test_an_atomic_process_has_a_skeleton_but_no_body(pname: str, expected: dict) -> None:
    tracing = trace(_kept())
    assert tracing.ok
    assert tracing.body_of(pname) is None
    assert tracing.skeletons[pname].phi == expected
