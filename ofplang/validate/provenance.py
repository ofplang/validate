"""What a question to `ofp-provenance` names: one port of one process.

Intent: both layers are asked about with the same address, so the address is
neither layer's. 13.1 gives every output Object slot a *provenance* and 29.2
says what a compartment indexes is *content*; a reader asks about a port, and
which of the two they get is the subcommand, not the syntax.
"""

from __future__ import annotations

from dataclasses import dataclass

#: What a body reference names a composite input port by, and where a `returns`
#: entry sends a value. Neither can collide with a node id (11).
INPUTS = "inputs"
OUTPUTS = "outputs"
RETURNS = "returns"

#: A body value: the node that produced it and the port it left by, or
#: (`inputs`, port) for one the composite was given.
Value = tuple[str, str]


@dataclass(frozen=True)
class Endpoint:
    """A port named in a question: `[<node>.]inputs|outputs.<port>`.

    29.3 gives a *declaration* one input port and one output port, because an
    atomic process has no interior in which one thing is earlier than another. A
    question has a body to be earlier in, so it takes any two ports and the
    body decides how they stand to each other (29.8).
    """

    node: str | None
    side: str
    port: str

    def __str__(self) -> str:
        return ".".join(part for part in (self.node, self.side, self.port) if part)


def parse_endpoint(text: str) -> Endpoint | None:
    """Read `inputs.plate`, `P1.outputs.tube`; `None` for anything else."""
    parts = text.split(".")
    if len(parts) == 2 and parts[0] in (INPUTS, OUTPUTS):
        return Endpoint(None, parts[0], parts[1])
    if len(parts) == 3 and parts[1] in (INPUTS, OUTPUTS):
        return Endpoint(parts[0], parts[1], parts[2])
    return None
