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

INVALID = 'spec_version: "0.6"\nprocesses: {}\n'


@pytest.fixture
def document(tmp_path: Path) -> str:
    path = tmp_path / "qc.workflow.yaml"
    path.write_text(DOCUMENT, encoding="utf-8")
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
