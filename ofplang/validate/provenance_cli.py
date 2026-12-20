"""Command line for reading provenance out of a workflow document.

Intent: a thin presentation layer, as `cli` is for the validator. Everything it
prints comes from :mod:`ofplang.validate.compartment_relation`, so the library
and the command cannot drift.

Two layers of provenance are worth asking about, and the specification names
both. 13.1 gives every output Object slot a *provenance*, which is the Object
layer; 29.2 says what a compartment indexes is *content*, which is the other.
This command answers for content:

    ofp-provenance content doc.yaml --from P1.inputs.src --to P5.outputs.dst

`object`, for following one Object through a body, is not implemented here yet.
The subcommand is why this takes one: adding a second mode later must not change
how the first is spelled.

Exit codes:
    0  the question was answered
    1  the document did not validate
    2  usage / input error (a bad argument, a port the body does not have)
"""

from __future__ import annotations

import argparse
import json
import sys

from ofplang.validate import compartment_relation as relation
from ofplang.validate.compartment_relation import Endpoint, parse_endpoint
from ofplang.validate.validator import ERROR, EXTENSION_TOLERANT, STRICT
from ofplang.validate.version import SPEC_VERSION

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2


def _package_version() -> str:
    """This package's version, or a placeholder when it is not installed."""
    try:
        from importlib.metadata import PackageNotFoundError, version
    except ImportError:  # pragma: no cover
        return "unknown"
    try:
        return version("ofplang-validate")
    except PackageNotFoundError:  # pragma: no cover
        return "unknown"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ofp-provenance",
        description="read where content comes from in an ofplang v0 workflow",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"ofp-provenance {_package_version()} (specification {SPEC_VERSION})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    content = sub.add_parser(
        "content",
        help="compartment provenance: how content moves between ports (spec 29)",
    )
    content.add_argument("path", metavar="FILE", help="the workflow document")
    content.add_argument(
        "--process",
        metavar="NAME",
        help="the process to read inside (default: the document's entry)",
    )
    content.add_argument(
        "--from",
        dest="frm",
        metavar="PORT",
        help="where the content starts: [NODE.]inputs|outputs.PORT",
    )
    content.add_argument(
        "--to",
        metavar="PORT",
        help="where to read it: [NODE.]inputs|outputs.PORT",
    )
    content.add_argument(
        "--derive",
        action="store_true",
        help="print the process's whole relation, as a `compartment_map` is written",
    )
    content.add_argument(
        "--why",
        action="store_true",
        help="also print every value the content reaches on the way",
    )
    content.add_argument(
        "--mode",
        choices=[STRICT, EXTENSION_TOLERANT],
        default=STRICT,
        help="validation mode for the document (default: strict)",
    )
    content.add_argument(
        "--format", choices=["text", "json"], default="text", help="output format"
    )
    return parser


def _fail(message: str) -> int:
    print(f"ofp-provenance: {message}", file=sys.stderr)
    return EXIT_USAGE


def _report_invalid(derived: relation.Derivation, as_json: bool) -> int:
    errors = [d for d in derived.diagnostics if d.severity == ERROR]
    if as_json:
        print(json.dumps({"valid": False, "errors": [d.code for d in errors]}, indent=2))
    else:
        print("the document did not validate, so nothing is derived:", file=sys.stderr)
        for d in errors[:10]:
            where = f" {d.path}" if d.path else ""
            print(f"  {d.code}{where}", file=sys.stderr)
        if len(errors) > 10:
            print(f"  ... and {len(errors) - 10} more", file=sys.stderr)
    return EXIT_INVALID


def _print_derived(pname: str, rel: relation.Relation, as_json: bool) -> None:
    if as_json:
        print(
            json.dumps(
                {
                    "process": pname,
                    "compartment_map": [
                        {"from": f"inputs.{i}", "to": f"outputs.{o}", "kind": k}
                        for (i, o), k in sorted(rel.items())
                    ],
                },
                indent=2,
            )
        )
        return
    print(f"# {pname}, derived (spec 29.8)")
    if not rel:
        print("compartment_map: []  # no Object-bearing pair at this process's ports")
        return
    print("compartment_map:")
    for (i, o), k in sorted(rel.items()):
        print(f"  - {{ from: inputs.{i}, to: outputs.{o}, kind: {k} }}")


def _print_touching(
    endpoint: Endpoint, rel: relation.Relation, as_json: bool
) -> None:
    pairs = relation.pairs_touching(rel, endpoint.side, endpoint.port)
    if as_json:
        print(
            json.dumps(
                {
                    "port": str(endpoint),
                    "pairs": [
                        {"from": f"inputs.{i}", "to": f"outputs.{o}", "kind": k}
                        for i, o, k in pairs
                    ],
                },
                indent=2,
            )
        )
        return
    if not pairs:
        print(f"{endpoint}: no pair of this process's relation touches it")
        return
    print(f"every pair {endpoint} takes part in:")
    width = max(len(i) for i, _o, _k in pairs)
    for i, o, k in pairs:
        print(f"  inputs.{i:<{width}} -> outputs.{o:<{width}}  {k}")
    print()
    print("a kind bounds a pair, not a port (29.5); the pairs 29.6 fills in by")
    print("default are not written in the document and are listed here too")


def _print_answer(
    frm: Endpoint, to: Endpoint, answer: relation.Answer, why: bool, as_json: bool
) -> None:
    if as_json:
        print(
            json.dumps(
                {
                    "from": str(frm),
                    "to": str(to),
                    "kind": answer.kind,
                    "out_of_order": answer.out_of_order,
                    "reached": [
                        {"value": f"{owner}.{port}", "kind": k}
                        for (owner, port), k in answer.reached
                    ],
                },
                indent=2,
            )
        )
        return
    if answer.out_of_order:
        print(f"{frm} is not before {to} in this body, so the pair has no reading")
        print("(29.8 reads a pair in the body's dependency order)")
        return
    print(answer.kind)
    if why:
        print()
        if not answer.reached:
            print(f"{frm} reaches nothing: it is where content originates")
            return
        print(f"what {frm} reaches, in the body's order:")
        labels = [f"{owner}.{port}" for (owner, port), _k in answer.reached]
        width = max(len(label) for label in labels)
        for label, (value, k) in zip(labels, answer.reached, strict=True):
            mark = f"  <- {to}" if value == answer.asked else ""
            print(f"  {label:<{width}}  {k}{mark}")


def _content(args: argparse.Namespace) -> int:
    derived = relation.derive(args.path, mode=args.mode)
    as_json = args.format == "json"
    if not derived.ok:
        return _report_invalid(derived, as_json)

    pname = args.process or derived.entry
    if pname is None or pname not in derived.relations:
        return _fail(f"no process named {pname!r} in this document")
    rel = derived.relations[pname]

    if args.derive or (args.frm is None and args.to is None):
        _print_derived(pname, rel, as_json)
        return EXIT_OK

    named = [(flag, text) for flag, text in (("--from", args.frm), ("--to", args.to)) if text]
    endpoints: dict[str, Endpoint] = {}
    for flag, text in named:
        parsed = parse_endpoint(text)
        if parsed is None:
            return _fail(f"{flag} {text!r} is not [NODE.]inputs|outputs.PORT")
        endpoints[flag] = parsed

    if len(endpoints) == 1:
        (flag, endpoint), = endpoints.items()
        if endpoint.node is not None:
            return _fail(f"{flag} alone must name one of {pname}'s own ports")
        _print_touching(endpoint, rel, as_json)
        return EXIT_OK

    frm, to = endpoints["--from"], endpoints["--to"]
    body = derived.body_of(pname)
    if body is None:
        if frm.node is not None or to.node is not None:
            return _fail(f"{pname} is atomic, so it has no nodes to name")
        if (frm.port, to.port) not in rel:
            return _fail(f"{pname} has no pair {frm} -> {to}")
        _print_answer(
            frm, to, relation.Answer(rel[(frm.port, to.port)]), args.why, as_json
        )
        return EXIT_OK

    sig = derived.sigs.get(pname)
    if sig is None:
        return _fail(f"no signature for {pname!r}")
    node_relations = relation.body_node_relations(body, derived.sigs, derived.relations)
    answer = relation.relate(body, sig, node_relations, frm, to)
    if answer is None:
        return _fail(f"{pname} has no port for one of --from {frm} / --to {to}")
    _print_answer(frm, to, answer, args.why, as_json)
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    # `content` is the only mode today. The subcommand is there so that adding
    # `object` does not change how this one is spelled.
    return _content(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
