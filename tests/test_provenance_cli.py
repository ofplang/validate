"""Tests for the `ofp-provenance` command line.

Intent: the command is a presentation layer over
:mod:`ofplang.validate.compartment_relation`, so what is pinned here is the
contract a caller sees -- exit codes, the shape of each mode's output, and that
an invalid document gets a refusal rather than a derived answer. What the
relation itself says is pinned in `test_compartment_relation`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ofplang.validate.provenance_cli import EXIT_INVALID, EXIT_OK, EXIT_USAGE, main
from ofplang.validate.version import SPEC_VERSION

DOCUMENT = """\
spec_version: "0.6"

features:
  - compartments

types:
  Plate96:
    domain: object
    compartments: {}
  Tube:
    domain: object

processes:

  pool_column:
    kind: atomic
    inputs:
      plate: { type: Plate96, phase: data }
      tube:  { type: Tube,    phase: data }
    outputs:
      plate: { type: Plate96, phase: data }
      tube:  { type: Tube,    phase: data }
    objects:
      map:
        outputs.plate: inputs.plate
        outputs.tube:  inputs.tube
    compartment_map:
      - { from: inputs.plate, to: outputs.tube,  kind: many_to_one }
      - { from: inputs.tube,  to: outputs.plate, kind: none }

  seal:
    kind: atomic
    inputs:
      plate: { type: Plate96, phase: data }
    outputs:
      plate: { type: Plate96, phase: data }
    behavior:
      - compartment_identity_map
    objects:
      map:
        outputs.plate: inputs.plate

  qc:
    kind: composite
    inputs:
      plate: { type: Plate96, phase: data }
      tube:  { type: Tube,    phase: data }
    outputs:
      plate: { type: Plate96, phase: data }
      tube:  { type: Tube,    phase: data }
    body:
      nodes:
        - id: Pool
          process: pool_column
          state:
            plate: { from: inputs.plate }
            tube:  { from: inputs.tube }
        - id: Close
          process: seal
          state:
            plate: { from: Pool.plate }
      returns:
        plate: { from: Close.plate }
        tube:  { from: Pool.tube }

entry: qc
"""

REPLACING = """\
spec_version: "0.6"

features:
  - compartments

types:
  Plate96:
    domain: object
    compartments: {}

processes:

  repack:
    kind: atomic
    description: |
      Pours each well into the well that answers to it on a fresh plate and
      discards the old one. The content keeps its compartment; the carrier does
      not keep its identity (13.2).
    inputs:
      src: { type: Plate96, phase: data }
    outputs:
      dest: { type: Plate96, phase: data }
    objects:
      consume: [inputs.src]
      create:  [outputs.dest]
    compartment_map:
      - { from: inputs.src, to: outputs.dest, kind: identity }

  stage:
    kind: composite
    inputs:
      plate: { type: Plate96, phase: data }
    outputs:
      plate: { type: Plate96, phase: data }
    body:
      nodes:
        - id: Fresh
          process: repack
          state:
            src: { from: inputs.plate }
      returns:
        plate: { from: Fresh.dest }

entry: stage
"""

CREATING = """\
spec_version: "0.6"

features:
  - compartments

types:
  Plate96:
    domain: object
    compartments: {}

processes:

  load_plate:
    kind: atomic
    description: |
      Brings in an empty plate. No Object input, so its relation has no pair,
      and its output is where content begins (29.8).
    outputs:
      plate: { type: Plate96, phase: data }
    objects:
      create: [outputs.plate]

  seal:
    kind: atomic
    inputs:
      plate: { type: Plate96, phase: data }
    outputs:
      plate: { type: Plate96, phase: data }
    behavior:
      - compartment_identity_map
    objects:
      map:
        outputs.plate: inputs.plate

  discard_plate:
    kind: atomic
    description: No Object output, so no pair either.
    inputs:
      plate: { type: Plate96, phase: data }
    objects:
      consume: [inputs.plate]

  run:
    kind: composite
    outputs:
      plate: { type: Plate96, phase: data }
    body:
      nodes:
        - id: Load1
          process: load_plate
        - id: Seal1
          process: seal
          state:
            plate: { from: Load1.plate }
        - id: Discard1
          process: discard_plate
          state:
            plate: { from: Seal1.plate }
        - id: Load2
          process: load_plate
        - id: Seal2
          process: seal
          state:
            plate: { from: Load2.plate }
      returns:
        plate: { from: Seal2.plate }

entry: run
"""

INVALID = 'spec_version: "0.6"\nprocesses: {}\n'


@pytest.fixture
def document(tmp_path: Path) -> str:
    path = tmp_path / "qc.workflow.yaml"
    path.write_text(DOCUMENT, encoding="utf-8")
    return str(path)


@pytest.fixture
def replacing(tmp_path: Path) -> str:
    path = tmp_path / "stage.workflow.yaml"
    path.write_text(REPLACING, encoding="utf-8")
    return str(path)


@pytest.fixture
def creating(tmp_path: Path) -> str:
    path = tmp_path / "run.workflow.yaml"
    path.write_text(CREATING, encoding="utf-8")
    return str(path)


@pytest.fixture
def broken(tmp_path: Path) -> str:
    path = tmp_path / "broken.workflow.yaml"
    path.write_text(INVALID, encoding="utf-8")
    return str(path)


def test_with_no_question_it_prints_the_whole_relation(document: str, capsys) -> None:
    """Which is the document's `entry`, and written as a `compartment_map` is."""
    assert main(["content", document]) == EXIT_OK
    out = capsys.readouterr().out
    assert "{ from: inputs.plate, to: outputs.tube, kind: many_to_one }" in out
    assert "{ from: inputs.plate, to: outputs.plate, kind: identity }" in out


def test_a_pair_of_endpoints_prints_one_kind(document: str, capsys) -> None:
    assert main(["content", document, "--from", "inputs.plate", "--to", "outputs.tube"]) == EXIT_OK
    assert capsys.readouterr().out.strip() == "many_to_one"


def test_why_prints_what_the_content_reaches(document: str, capsys) -> None:
    assert (
        main(
            ["content", document, "--from", "inputs.plate", "--to", "outputs.plate", "--why"]
        )
        == EXIT_OK
    )
    out = capsys.readouterr().out
    assert "Pool.plate" in out and "Close.plate" in out


def test_one_endpoint_lists_every_pair_it_takes_part_in(document: str, capsys) -> None:
    """A kind bounds a pair, not a port, so a port alone is answered with all
    of them rather than with a number that collapses them."""
    assert main(["content", document, "--to", "outputs.tube"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "many_to_one" in out and "identity" in out


def test_a_node_port_may_be_named(document: str, capsys) -> None:
    assert (
        main(["content", document, "--from", "Pool.inputs.plate", "--to", "Pool.outputs.tube"])
        == EXIT_OK
    )
    assert capsys.readouterr().out.strip() == "many_to_one"


def test_a_node_port_reads_through_the_nodes_after_it(document: str, capsys) -> None:
    """The plate is sealed after it is pooled from, and sealing moves nothing."""
    assert (
        main(["content", document, "--from", "Pool.inputs.plate", "--to", "Close.outputs.plate"])
        == EXIT_OK
    )
    assert capsys.readouterr().out.strip() == "identity"


def test_a_question_asked_backwards_says_so(document: str, capsys) -> None:
    assert (
        main(["content", document, "--from", "Close.outputs.plate", "--to", "Pool.inputs.plate"])
        == EXIT_OK
    )
    assert "not before" in capsys.readouterr().out


@pytest.mark.parametrize(
    "frm,to,expected",
    [
        # From a node with no Object input: the plate it creates, onwards.
        ("Load1.outputs.plate", "Seal1.outputs.plate", "identity"),
        ("Load1.outputs.plate", "outputs.plate", "none"),
        # To a node with no Object output: what it consumes.
        ("Load1.outputs.plate", "Discard1.inputs.plate", "identity"),
        ("Load2.outputs.plate", "Discard1.inputs.plate", "none"),
        # To a created output: nothing before it reaches it.
        ("Seal1.outputs.plate", "Load2.outputs.plate", "none"),
    ],
)
def test_a_port_of_a_node_with_nothing_to_pair_it_with_may_be_named(
    creating: str, frm: str, to: str, expected: str, capsys
) -> None:
    """A node's ports are its target's, not the pairs of its relation. A
    `create`-only node has no pair, and its output is where content begins --
    the most natural place to ask from (29.8)."""
    assert main(["content", creating, "--from", frm, "--to", to]) == EXIT_OK
    assert capsys.readouterr().out.strip() == expected


def test_why_reads_from_a_created_output(creating: str, capsys) -> None:
    argv = ["content", creating, "--from", "Load2.outputs.plate", "--to", "outputs.plate"]
    assert main([*argv, "--why"]) == EXIT_OK
    out = capsys.readouterr().out
    assert out.startswith("identity")
    assert "Seal2.plate" in out and "Seal1.plate" not in out


def test_a_created_output_asked_backwards_says_so(creating: str, capsys) -> None:
    argv = ["content", creating, "--from", "Seal1.outputs.plate", "--to", "Load1.outputs.plate"]
    assert main(argv) == EXIT_OK
    assert "not before" in capsys.readouterr().out


def test_a_port_a_create_only_node_does_not_have_is_a_usage_error(
    creating: str, capsys
) -> None:
    for frm, to in (
        ("Load1.outputs.nope", "Seal1.outputs.plate"),
        ("Load1.inputs.plate", "Seal1.outputs.plate"),
        ("Load1.outputs.plate", "Discard1.outputs.plate"),
    ):
        assert main(["content", creating, "--from", frm, "--to", to]) == EXIT_USAGE
    assert "has no port" in capsys.readouterr().err


def test_json_is_structured(document: str, capsys) -> None:
    assert (
        main(
            [
                "content",
                document,
                "--from",
                "inputs.plate",
                "--to",
                "outputs.tube",
                "--format",
                "json",
            ]
        )
        == EXIT_OK
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["kind"] == "many_to_one"
    assert payload["out_of_order"] is False


def test_an_invalid_document_exits_one(broken: str, capsys) -> None:
    assert main(["content", broken]) == EXIT_INVALID
    assert "did not validate" in capsys.readouterr().err


@pytest.mark.parametrize("sub", ["content", "object"])
def test_a_missing_file_is_a_usage_error(sub: str, tmp_path: Path, capsys) -> None:
    # Not an invalid document: a path that is not there is the caller's
    # mistake, and both subcommands say so the way `ofp-validate` does.
    # Reading it as `unreadable_import` would exit 1 and blame the document.
    gone = str(tmp_path / "no-such-file.yaml")
    assert main([sub, gone, "--from", "inputs.a", "--to", "outputs.b"]) == EXIT_USAGE
    err = capsys.readouterr().err
    assert "no such file" in err
    assert "did not validate" not in err


def test_an_unparsable_endpoint_is_a_usage_error(document: str, capsys) -> None:
    assert main(["content", document, "--from", "plate", "--to", "outputs.tube"]) == EXIT_USAGE
    assert "inputs|outputs" in capsys.readouterr().err


def test_a_port_the_process_does_not_have_is_a_usage_error(document: str, capsys) -> None:
    argv = ["content", document, "--from", "inputs.nope", "--to", "outputs.tube"]
    assert main(argv) == EXIT_USAGE


def test_an_unknown_process_is_a_usage_error(document: str, capsys) -> None:
    assert main(["content", document, "--process", "nope"]) == EXIT_USAGE


def test_an_atomic_process_can_be_read_directly(document: str, capsys) -> None:
    argv = ["content", document, "--process", "pool_column"]
    assert main([*argv, "--from", "inputs.plate", "--to", "outputs.tube"]) == EXIT_OK
    assert capsys.readouterr().out.strip() == "many_to_one"


def test_an_atomic_process_has_no_nodes_to_name(document: str, capsys) -> None:
    assert (
        main(
            [
                "content",
                document,
                "--process",
                "pool_column",
                "--from",
                "N.inputs.plate",
                "--to",
                "outputs.tube",
            ]
        )
        == EXIT_USAGE
    )
    assert "atomic" in capsys.readouterr().err


def test_version_reports_both_the_package_and_the_specification(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert out.startswith("ofp-provenance ")
    assert f"(specification {SPEC_VERSION})" in out


# --- the object subcommand ---------------------------------------------------


def test_at_prints_the_chain_with_both_ends_named(document: str, capsys) -> None:
    assert main(["object", document, "--at", "inputs.plate"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "entered the process as inputs.plate" in out
    assert "leaves the process as outputs.plate" in out
    assert ">> inputs.plate" in out


def test_a_consumed_object_says_where_its_life_ends(document: str, capsys) -> None:
    assert main(["object", document, "--at", "inputs.tube"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "leaves the process as outputs.tube" in out


def test_a_created_object_says_where_it_began(replacing: str, capsys) -> None:
    assert main(["object", replacing, "--at", "Fresh.outputs.dest"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "created by Fresh" in out


def test_from_and_to_say_whether_one_object_is_held(document: str, capsys) -> None:
    argv = ["object", document, "--from", "inputs.plate", "--to", "Close.outputs.plate"]
    assert main(argv) == EXIT_OK
    assert capsys.readouterr().out.splitlines()[0] == "identity"


def test_consume_and_create_are_two_objects(replacing: str, capsys) -> None:
    """And the same pair is `identity` to the content subcommand. Both are
    right, which is why they share a command."""
    argv = ["object", replacing, "--from", "inputs.plate", "--to", "outputs.plate"]
    assert main(argv) == EXIT_OK
    assert "different objects" in capsys.readouterr().out

    argv = ["content", replacing, "--from", "inputs.plate", "--to", "outputs.plate"]
    assert main(argv) == EXIT_OK
    assert capsys.readouterr().out.strip() == "identity"


def test_object_json_is_structured(replacing: str, capsys) -> None:
    assert (
        main(["object", replacing, "--at", "Fresh.outputs.dest", "--format", "json"])
        == EXIT_OK
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["origin"]["ending"] == "created"
    assert payload["fate"]["ending"] == "returns"


def test_an_atomic_process_is_read_as_its_one_row(replacing: str, capsys) -> None:
    argv = ["object", replacing, "--process", "repack", "--at", "outputs.dest"]
    assert main(argv) == EXIT_OK
    assert capsys.readouterr().out.strip() == "created"


def test_object_needs_at_or_both_endpoints(document: str, capsys) -> None:
    assert main(["object", document]) == EXIT_USAGE
    assert "--at" in capsys.readouterr().err


def test_object_rejects_an_unparsable_endpoint(document: str, capsys) -> None:
    assert main(["object", document, "--at", "plate"]) == EXIT_USAGE
    assert "inputs|outputs" in capsys.readouterr().err


def test_object_on_an_invalid_document_exits_one(broken: str, capsys) -> None:
    assert main(["object", broken, "--at", "inputs.plate"]) == EXIT_INVALID
    assert "did not validate" in capsys.readouterr().err
