"""The algebra of compartment kinds (spec 29.4, 29.5).

Intent: 29.4 gives six kinds and 29.5 gives three ways to put two of them
together. Every one of those is a lookup once a kind is read as what it is --
a pair of bounds and an extent -- so this module holds that reading and the
three operations, and nothing else reads a kind apart.

A kind is a triple:

* `origins` -- how many compartments of the `from` port one compartment of the
  `to` port may draw from;
* `targets` -- how many compartments of the `to` port one compartment of the
  `from` port may reach;
* `extent` -- which compartments the relation actually holds between, known
  exactly only where it is empty or the diagonal.

Bounds are `0`, `1` and `many`: 0 absorbs under multiplication, 1 is the unit,
and many absorbs everything but 0. The six kinds are every triple a document
can write::

    none        (0, 0, empty)      one_to_many  (1, many, full)
    identity    (1, 1, diagonal)   many_to_one  (many, 1, full)
    one_to_one  (1, 1, full)       opaque       (many, many, full)

`identity` and `one_to_one` differ only in the extent, which is why `identity`
survives composition with itself and nothing else does.

The three operations, each on one pair of ports:

* `compose` -- two relations in sequence, a path. Bounds multiply. `identity`
  is the unit and `none` the zero. **Every kind is idempotent**, which is what
  frees a structured node's result from its traversal length (29.8).
* `merge` -- two relations that *both* hold, two paths arriving at one pair.
  Bounds add, so 1 and 1 make many. `none` is the unit. The one exact case is
  two relations whose extents are both known: the union of the diagonal with
  itself is the diagonal, so `identity` merges with `identity` to give
  `identity`, and every other merge adds.
* `join` -- two relations of which only *one* holds, the arms of a `branch`.
  Bounds are taken at their maximum and extents are unioned, which makes it the
  least upper bound.

`join` is below `merge` for every pair, so a branch is never described more
weakly than a confluence of the same two relations. Taking one for the other is
unsound in one direction and merely imprecise in the other (29.5), and that
ordering is what says which is which.

Nothing here does index arithmetic or constraint solving: the whole computation
is a lookup in a three-valued table, which is what keeps it inside 12.4.8.
"""

from __future__ import annotations

# --- Kinds (spec 29.4) -----------------------------------------------------
NONE = "none"
IDENTITY = "identity"
ONE_TO_ONE = "one_to_one"
ONE_TO_MANY = "one_to_many"
MANY_TO_ONE = "many_to_one"
OPAQUE = "opaque"

# --- Bounds, ordered -------------------------------------------------------
#: No compartment. The zero of composition and the unit of the merge.
ZERO = "0"
#: At most one.
ONE = "1"
#: No claim.
MANY = "many"

_BOUNDS = (ZERO, ONE, MANY)

# --- Extents, ordered ------------------------------------------------------
#: The relation holds between nothing.
EMPTY = "empty"
#: Compartment i to compartment i, and no other.
DIAGONAL = "diagonal"
#: Not known more narrowly than the ports themselves.
FULL = "full"

_EXTENTS = (EMPTY, DIAGONAL, FULL)

#: Each kind as (origins, targets, extent). This table *is* 29.4.
_TRIPLE: dict[str, tuple[str, str, str]] = {
    NONE: (ZERO, ZERO, EMPTY),
    IDENTITY: (ONE, ONE, DIAGONAL),
    ONE_TO_ONE: (ONE, ONE, FULL),
    ONE_TO_MANY: (ONE, MANY, FULL),
    MANY_TO_ONE: (MANY, ONE, FULL),
    OPAQUE: (MANY, MANY, FULL),
}

_BY_TRIPLE: dict[tuple[str, str, str], str] = {v: k for k, v in _TRIPLE.items()}

#: The six names a `kind` may take (29.4). `compartments` reads this rather than
#: keeping a second list.
KINDS: frozenset[str] = frozenset(_TRIPLE)

#: What an entry with no `kind` means (29.3), and what a process that declares
#: nothing relates every pair of its Object ports by (29.6).
DEFAULT = OPAQUE


def origins(kind: str) -> str:
    """How many compartments one compartment of the `to` port may draw from."""
    return _TRIPLE[kind][0]


def targets(kind: str) -> str:
    """How many compartments one compartment of the `from` port may reach."""
    return _TRIPLE[kind][1]


def extent(kind: str) -> str:
    """Where the relation holds, as narrowly as a kind can say it."""
    return _TRIPLE[kind][2]


def _times(a: str, b: str) -> str:
    """0 absorbs, 1 is the unit, many absorbs everything but 0."""
    if a == ZERO or b == ZERO:
        return ZERO
    if a == ONE:
        return b
    if b == ONE:
        return a
    return MANY


def _plus(a: str, b: str) -> str:
    """0 is the unit; anything else twice is many."""
    if a == ZERO:
        return b
    if b == ZERO:
        return a
    return MANY


def _max_bound(a: str, b: str) -> str:
    return max(a, b, key=_BOUNDS.index)


def _max_extent(a: str, b: str) -> str:
    return max(a, b, key=_EXTENTS.index)


def compose(first: str, second: str) -> str:
    """Two relations in sequence: `first` then `second` (29.5).

    Bounds multiply. The diagonal survives only where both steps kept it, so
    `identity` after `identity` is `identity` and every other composition keeps
    the bounds alone. `none` anywhere in a path makes the path `none`: content
    that does not cross one step does not arrive at the end of it.
    """
    o = _times(origins(first), origins(second))
    t = _times(targets(first), targets(second))
    if EMPTY in (extent(first), extent(second)):
        return NONE
    e = DIAGONAL if extent(first) == extent(second) == DIAGONAL else FULL
    return _BY_TRIPLE[(o, t, e)]


def merge(a: str, b: str) -> str:
    """Two relations that both hold, on one pair of ports (29.5).

    Bounds add. The exception is where both extents are known exactly -- empty
    or the diagonal -- because then the union is known exactly too, and the
    union of the diagonal with itself is the diagonal rather than twice it.
    Content that reaches a port by two routes is `opaque` unless both routes
    left it where it was.
    """
    ea, eb = extent(a), extent(b)
    if ea != FULL and eb != FULL:
        return {EMPTY: NONE, DIAGONAL: IDENTITY}[_max_extent(ea, eb)]
    o = _plus(origins(a), origins(b))
    t = _plus(targets(a), targets(b))
    return _BY_TRIPLE[(o, t, FULL)]


def join(a: str, b: str) -> str:
    """Two relations of which only one holds: the arms of a `branch` (29.5).

    The maximum of each bound and the union of the extents, which is the least
    upper bound of the two. Joining `identity` with `none` gives `identity`,
    which is what a `fold` needs for a traversal that may be empty (29.8).
    """
    return _BY_TRIPLE[
        (
            _max_bound(origins(a), origins(b)),
            _max_bound(targets(a), targets(b)),
            _max_extent(extent(a), extent(b)),
        )
    ]


def saturate(kind: str, *, origins_too: bool = False, targets_too: bool = False) -> str:
    """A bound raised to `many` because a structured node holds L paths (29.8).

    Where the unrolled body holds one path per invocation, the paths merge, and
    which bound that saturates is decided by the shape of the confluence rather
    than by the kind: L `each` compartments arriving at one carry compartment
    saturate its origins, one carry compartment read by L invocations saturates
    its targets, and content that may enter a second carry at any invocation
    saturates both (29.8). v0 does not know L and 92 frees it from inferring
    one, so this is unconditional.

    `none` is left alone. No path means no path at any traversal length, and
    saturating it would both invent a crossing and lose what 29.8 keeps a `none`
    for -- that the later port's content has no origin at the earlier one.

    Saturating costs the extent, so `identity` from an `each` port becomes
    `many_to_one` rather than staying on a diagonal it no longer sits on.
    """
    if kind == NONE:
        return NONE
    o = MANY if origins_too else origins(kind)
    t = MANY if targets_too else targets(kind)
    return _BY_TRIPLE[(o, t, FULL)]


def at_most_one(bound: str) -> bool:
    """Whether a bound says `at most one`, which is what a reader asks of it."""
    return bound in (ZERO, ONE)
