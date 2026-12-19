"""Compartments: declaration checks (spec 29).

An experimental feature (spec 4.5). A carrier holds content in places it
provides and does not move -- a plate's wells, a rack's positions -- and spec 29
lets an Object type say it has such an interior coordinate system and a process
say how content moves between the compartments of its ports.

**This pass checks declarations only.** Every one of the eight checks in 29.9
reads what a type or a process wrote; none of them needs the relation a
composite body derives (29.8). That derivation is what a consumer of the IR
does with a valid document, and no validation rule depends on it, so the
validator does not build it. The one place a reader might expect otherwise is
29.8 itself, which is normative about what a structured node and a composite
*mean*, not about what makes a document invalid.

Two things are deliberately left to a later pass, and both are named in 29.9:

* Checks 5 and 6 are made after generic instantiation. Check 6 needs only which
  ports bear Objects, which a type parameter's declared `domain` settles at the
  definition (spec 8), so it runs here for a generic process as for any other.
  Check 5 compares resolved types, and at a definition a type parameter has no
  resolved type -- two distinct flexible parameters may still be instantiated
  with one type -- so an `identity` entry touching a parameter is skipped here
  rather than guessed at. A generic process whose two `identity` ports name the
  same parameter is checked, because those are the same type however the
  invocation resolves them.
* 29.9 check 7 reports a `compartment_map` on a non-atomic process. The key is
  admitted by the composite key set in `shape` so that this pass can report it
  with its reason, rather than have it come back as an unknown key.
"""

from __future__ import annotations

from dataclasses import dataclass

from ofplang.validate import errors
from ofplang.validate.diagnostics import Diagnostics
from ofplang.validate.objects import (
    COMPARTMENT_IDENTITY_MAP,
    OBJECT_IDENTITY_MAP,
    ProcSig,
    PortSig,
)

# Private in `objects`, but the one parser for `inputs.X` / `outputs.X` in the
# codebase. An entry's `from` and `to` take exactly the paths an `objects`
# section takes (spec 29.3), so reading them any other way would be a second
# grammar for one thing.
from ofplang.validate.objects import _parse_path as parse_port_path
from ofplang.validate.shape import check_closed_map
from ofplang.validate.types import Atom, ArrayT, TypeEnv, TypeExpr, process_type_params
from ofplang.validate.yamlnode import YMap, YNode, YScalar, YSeq

#: The six kinds (spec 29.4), each an upper bound given by how many compartments
#: one may draw from and how many one may reach.
KINDS = frozenset(
    {"none", "identity", "one_to_one", "one_to_many", "many_to_one", "opaque"}
)

#: The keys an entry may carry (spec 29.3). `from` and `to` are required; a
#: `kind` is optional and bounds the entry further.
_ENTRY_KEYS = frozenset({"from", "to", "kind"})

#: What an entry with no `kind` says: that content may move, and nothing more
#: (spec 29.3). That is `opaque` -- the weakest of the six, and the bound a
#: process that declares nothing at all already carries (29.6).
_UNBOUNDED = "opaque"


@dataclass(frozen=True)
class _Entry:
    """One parsed `compartment_map` entry that named two usable ports."""

    src: str  # input port name
    dst: str  # output port name
    kind: str | None  # as written; None when the entry carries no `kind`
    node: YNode

    @property
    def effective(self) -> str:
        return self.kind if self.kind is not None else _UNBOUNDED


def _has_behavior(proc: YMap, marker: str) -> bool:
    section = proc.get("behavior")
    return isinstance(section, YSeq) and any(
        isinstance(item, YScalar) and item.text == marker for item in section.items
    )


def _mentions_param(expr: TypeExpr | None, params: set[str]) -> bool:
    """Whether a parsed type names any of the process's type parameters."""
    if isinstance(expr, ArrayT):
        return _mentions_param(expr.elem, params)
    return isinstance(expr, Atom) and expr.name in params


def _single_compartment(
    port: PortSig, compartmented: set[str], params: set[str]
) -> bool:
    """Whether the port has exactly one compartment (spec 29.1, 29.2).

    True only for a bare Object atom whose type declares no `compartments`: such
    a type has one, and one slot of it contributes one to the port. An Array
    port is a family of slots and so a family of compartments however its
    element type is declared, which is why the element is not looked through.

    A type parameter is not one, whatever it is named: a definition has no
    resolved type for it, and the invocation may give it a type that declares
    compartments. Deferred for the same reason check 5 is.
    """
    expr = port.type_expr
    if not isinstance(expr, Atom) or expr.name in params:
        return False
    return expr.name not in compartmented


def _same_carrier_pairs(proc: YMap, sig: ProcSig) -> set[tuple[str, str]]:
    """The (input port, output port) pairs `objects.map` relates (spec 29.6).

    Two ports are on one carrier when the Object layer maps one to the other.
    Where `objects` is omitted and the process carries `object_identity_map`,
    spec 15 infers that map over same-name, same-type, same-phase ports, and the
    inference is read here so that a marker-only process is accounted the same
    way a written one is.
    """
    pairs: set[tuple[str, str]] = set()
    objects = proc.get("objects")

    if objects is None:
        if _has_behavior(proc, OBJECT_IDENTITY_MAP):
            for name, inp in sig.inputs.items():
                out = sig.outputs.get(name)
                if (
                    inp.object_bearing
                    and out is not None
                    and out.object_bearing
                    and out.type_expr == inp.type_expr
                    and out.phase == inp.phase
                ):
                    pairs.add((name, name))
        return pairs

    if not isinstance(objects, YMap):
        return pairs
    mapping = objects.get("map")
    if not isinstance(mapping, YMap):
        return pairs
    for key in mapping.keys():
        dst = parse_port_path(key)
        value = mapping.get(key)
        if dst is None or dst[0] != "outputs" or not isinstance(value, YScalar):
            continue
        src = parse_port_path(value.text)
        if src is None or src[0] != "inputs":
            continue
        pairs.add((src[1], dst[1]))
    return pairs


def _parse_entries(
    section: YSeq,
    path: str,
    sig: ProcSig,
    diags: Diagnostics,
    mode: str,
) -> list[_Entry]:
    """Read the entries, reporting checks 3 and 4 as it goes (spec 29.9).

    An entry that does not name two usable ports is dropped rather than carried
    forward with a hole in it: every later check is about a pair of ports, and
    there is no pair here to be about.
    """
    out: list[_Entry] = []
    for i, item in enumerate(section.items):
        at = f"{path}[{i}]"
        if not isinstance(item, YMap):
            diags.add(errors.WRONG_VALUE_KIND, "entry must be a mapping", at, at=item)
            continue
        check_closed_map(diags, item, _ENTRY_KEYS, at, mode)

        ends: dict[str, str | None] = {}
        for side, want, ports in (
            ("from", "inputs", sig.inputs),
            ("to", "outputs", sig.outputs),
        ):
            node = item.get(side)
            ends[side] = None
            if not isinstance(node, YScalar) or not node.is_str:
                diags.add(
                    errors.COMPARTMENT_PATH_INVALID,
                    f"{side} must name a port of this process",
                    f"{at}.{side}",
                    at=node if node is not None else item,
                )
                continue
            parsed = parse_port_path(node.text)
            if parsed is None:
                diags.add(
                    errors.COMPARTMENT_PATH_INVALID,
                    f"{node.text!r} is not a port path",
                    f"{at}.{side}",
                    at=node,
                )
                continue
            got_side, name = parsed
            if got_side != want:
                diags.add(
                    errors.COMPARTMENT_PATH_INVALID,
                    f"{side} must name an {want[:-1]} port, and {node.text!r} is not one: "
                    "content moves from before a process to after it, so an entry runs "
                    "from an input port to an output port (29.3)",
                    f"{at}.{side}",
                    at=node,
                )
                continue
            port = ports.get(name)
            if port is None:
                diags.add(
                    errors.COMPARTMENT_PATH_INVALID,
                    f"no {want[:-1]} port named {name!r}",
                    f"{at}.{side}",
                    at=node,
                )
                continue
            if not port.object_bearing:
                # A type that did not resolve is already reported by the type
                # pass and is not Object-bearing here, so saying it again would
                # be a second diagnostic for one fault.
                if port.resolved:
                    diags.add(
                        errors.COMPARTMENT_PATH_INVALID,
                        f"{node.text} is Pure Data and has no compartments",
                        f"{at}.{side}",
                        at=node,
                    )
                continue
            ends[side] = name

        kind: str | None = None
        knode = item.get("kind")
        if knode is not None:
            if not isinstance(knode, YScalar) or not knode.is_str:
                diags.add(
                    errors.UNKNOWN_COMPARTMENT_KIND, "kind must be a string",
                    f"{at}.kind", at=knode,
                )
            elif knode.text not in KINDS:
                diags.add(
                    errors.UNKNOWN_COMPARTMENT_KIND,
                    f"unknown kind {knode.text!r}; one of "
                    + ", ".join(sorted(KINDS)),
                    f"{at}.kind",
                    at=knode,
                )
            else:
                kind = knode.text

        if ends["from"] is not None and ends["to"] is not None:
            out.append(_Entry(ends["from"], ends["to"], kind, item))
    return out


def _check_types(doc: YMap, diags: Diagnostics) -> set[str]:
    """Checks 1 and 2, and collect the types that declare compartments."""
    compartmented: set[str] = set()
    types = doc.get("types")
    if not isinstance(types, YMap):
        return compartmented
    for tname in types.keys():
        decl = types.get(tname)
        if not isinstance(decl, YMap):
            continue
        section = decl.get("compartments")
        if section is None:
            continue
        path = f"types.{tname}.compartments"

        domain = decl.get("domain")
        is_object = isinstance(domain, YScalar) and domain.text == "object"
        if not is_object:
            diags.add(
                errors.COMPARTMENTS_ON_DATA_TYPE,
                "compartments is allowed only where domain is object: a Data value "
                "holds no content and has no interior to address (29.1)",
                path,
                at=section,
            )
        if not isinstance(section, YMap) or section.entries:
            diags.add(
                errors.COMPARTMENTS_NOT_EMPTY,
                "compartments must be an empty mapping: v0 states no number of "
                "compartments and gives no way to name one (29.1)",
                path,
                at=section,
            )
        if is_object:
            compartmented.add(tname)
    return compartmented


def _check_process(
    pname: str,
    proc: YMap,
    sig: ProcSig,
    compartmented: set[str],
    diags: Diagnostics,
    mode: str,
) -> None:
    section = proc.get("compartment_map")
    marker = _has_behavior(proc, COMPARTMENT_IDENTITY_MAP)
    if section is None and not marker:
        return

    path = f"processes.{pname}.compartment_map"
    kind_node = proc.get("kind")
    pkind = kind_node.text if isinstance(kind_node, YScalar) else None

    # Check 7. A composite's relation is derived from its body and from its
    # `returns` (29.8); there is nothing for it to declare.
    if section is not None and pkind is not None and pkind != "atomic":
        diags.add(
            errors.COMPARTMENTS_ON_NON_ATOMIC,
            f"a {pkind} process derives its compartment relation from its body "
            "and does not declare one (29.8)",
            path,
            at=section,
        )
        return

    entries: list[_Entry] = []
    if section is not None:
        if not isinstance(section, YSeq):
            diags.add(
                errors.WRONG_VALUE_KIND, "compartment_map must be a sequence", path,
                at=section,
            )
            return
        entries = _parse_entries(section, path, sig, diags, mode)

    obj_in = [n for n, p in sig.inputs.items() if p.object_bearing]
    obj_out = [n for n, p in sig.outputs.items() if p.object_bearing]
    same = _same_carrier_pairs(proc, sig)
    params = set(process_type_params(proc))

    for entry in entries:
        src = sig.inputs[entry.src]
        dst = sig.outputs[entry.dst]

        # Check 5. Skipped where either side names a type parameter: a
        # definition has no resolved type for one, and two distinct flexible
        # parameters may yet be instantiated with the same type (8.1).
        if entry.kind == "identity":
            deferred = _mentions_param(src.type_expr, params) or _mentions_param(
                dst.type_expr, params
            )
            if (
                not deferred
                and src.resolved
                and dst.resolved
                and src.type_expr != dst.type_expr
            ):
                diags.add(
                    errors.COMPARTMENT_IDENTITY_TYPE_MISMATCH,
                    "identity requires both ports to resolve to the same type: the "
                    "diagonal is meaningless between two coordinate systems that are "
                    "not the same one (29.4)",
                    path,
                    at=entry.node,
                )

        # Advisory (29.4). Where both ports have one compartment the five kinds
        # other than `none` coincide, so writing one of them says nothing.
        if (
            entry.kind is not None
            and entry.kind != "none"
            and _single_compartment(src, compartmented, params)
            and _single_compartment(dst, compartmented, params)
        ):
            diags.warning(
                errors.COMPARTMENT_KIND_VACUOUS,
                f"{entry.kind} says no more than any other kind but none here: both "
                "ports have exactly one compartment, where the five coincide (29.4)",
                path,
                at=entry.node,
            )

        # Check 8. The marker states that the map on compartments is the
        # identity: `identity` on one carrier and `none` across two (29.7).
        if marker:
            expected = "identity" if (entry.src, entry.dst) in same else "none"
            if entry.effective != expected:
                diags.add(
                    errors.COMPARTMENT_MARKER_DISAGREES,
                    f"compartment_identity_map makes this pair {expected}, and the "
                    f"entry makes it {entry.effective}",
                    path,
                    at=entry.node,
                )

    # Check 6. The marker accounts for every pair on its own, so a process
    # carrying it owes no entry however many carriers it holds (29.7).
    if marker:
        return
    mentioned = {(e.src, e.dst) for e in entries}
    missing = [
        (i, o)
        for i in obj_in
        for o in obj_out
        if (i, o) not in same and (i, o) not in mentioned
    ]
    if missing:
        listed = ", ".join(f"inputs.{i} -> outputs.{o}" for i, o in missing)
        diags.add(
            errors.COMPARTMENT_PAIR_UNACCOUNTED,
            "a process that declares a compartment_map accounts for every pair of "
            "its Object ports across two carriers; write none where nothing crosses. "
            f"Unaccounted: {listed}",
            path,
            at=section,
        )


def check_compartments(
    doc: YMap,
    diags: Diagnostics,
    env: TypeEnv,
    sigs: dict[str, ProcSig],
    mode: str,
) -> None:
    """Run the declaration checks of spec 29.9."""
    compartmented = _check_types(doc, diags)

    processes = doc.get("processes")
    if not isinstance(processes, YMap):
        return
    for pname in processes.keys():
        proc = processes.get(pname)
        sig = sigs.get(pname)
        if isinstance(proc, YMap) and sig is not None:
            _check_process(pname, proc, sig, compartmented, diags, mode)
