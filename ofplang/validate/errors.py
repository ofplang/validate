"""Canonical ofplang v0 validation error codes.

This module is the single source of truth for the error-code vocabulary used by
conformance test fixtures. Every ``code`` listed in a ``*.expected.yaml`` file
must be a member of :data:`ERROR_CODES`; the conformance runner rejects unknown
codes so the fixtures cannot drift from this catalog.

Codes are grouped by the specification area they come from (see SPECIFICATION.md
section references in the comments). The string values are stable identifiers
and MUST NOT be renamed casually -- fixtures reference them by value.
"""

from __future__ import annotations

# --- Document shape / YAML strictness (spec 2.3, 2.4) ---------------------
UNKNOWN_KEY = "unknown_key"
DUPLICATE_KEY = "duplicate_key"
NULL_VALUE = "null_value"
RESERVED_DOLLAR_KEY = "reserved_dollar_key"
MISSING_REQUIRED_KEY = "missing_required_key"
WRONG_VALUE_KIND = "wrong_value_kind"
SECTION_NOT_VALID_FOR_KIND = "section_not_valid_for_kind"
OBJECTS_ON_COMPOSITE = "objects_on_composite"
# A `kind` naming something v0 does not define (spec 10, 21, 26). Split by where
# it sits, following the same house rule as `unknown_transform_kind`: the fix
# is in a different place for each. Not accepted in
# extension-tolerant mode either -- an implementation-defined kind makes the
# document an extended dialect rather than portable v0 (spec 26).
UNKNOWN_PROCESS_KIND = "unknown_process_kind"
UNKNOWN_NODE_KIND = "unknown_node_kind"

# --- Reserved metadata (spec 2.1, 2.7) ------------------------------------
MALFORMED_SPEC_VERSION = "malformed_spec_version"
# A well-formed `spec_version` naming a revision this implementation does not
# implement (spec 2.1): a later MINOR of the same MAJOR, or any other MAJOR.
# An earlier MINOR is accepted -- a revision within one MAJOR is an edit of the
# same language, and a document using something it removed gets the error naming
# that construct, which says more than a version mismatch would.
UNSUPPORTED_SPEC_VERSION = "unsupported_spec_version"
# `description` present but not a string scalar (spec 2.7). A null value is
# reported by the universal null scan instead, to avoid double-reporting.
MALFORMED_DESCRIPTION = "malformed_description"

# --- Identifiers and reserved names (spec 2.4) ----------------------------
INVALID_IDENTIFIER = "invalid_identifier"
DOT_IN_IDENTIFIER = "dot_in_identifier"
RESERVED_NAME = "reserved_name"
DUPLICATE_PORT_NAME = "duplicate_port_name"
# Two nodes of one composite body with the same `id` (spec 2.4, 27 rule 10a).
# Separate from `duplicate_key` and `duplicate_port_name`, which report a
# repeated *mapping key*: `nodes` is a sequence, so a repeated id is not one.
# Without this, `<node_id>.<output>` names no one value and a reference to it
# resolves to whichever node the implementation happens to reach first.
DUPLICATE_NODE_ID = "duplicate_node_id"

# --- Type expressions (spec 2.5, 7.1) -------------------------------------
UNKNOWN_TYPE = "unknown_type"
MALFORMED_TYPE_EXPR = "malformed_type_expr"
# `Array` given other than exactly one type argument, e.g. `Array<>` or
# `Array<Int, Sample>` (spec 2.5). Distinct from the general malformed_type_expr.
ARRAY_ARITY = "array_arity"
REDECLARE_BUILTIN = "redeclare_builtin"
TYPE_PARAM_SHADOW = "type_param_shadow"
TYPE_FIELD_NOT_STRING = "type_field_not_string"

# --- Units (spec 28, the `units` feature) ---------------------------------
# A unit suffix is part of the type (28), so a mismatch is reported where the
# types are compared -- but with its own code, because the fix is different from
# a base-type mismatch: one converts, the other rewires. `matching` knows which
# it saw, and is the only place that does.
UNIT_MISMATCH = "unit_mismatch"
CONTRACT_UNIT_MISMATCH = "contract_unit_mismatch"
# A suffix that parses but sits on a type that cannot carry one (28.2). The
# grammar admits `TypeAtom UnitSuffix?`, so `Cup[s]` is well-formed and wrong,
# while `Array<Int>[s]` and `Float [s]` are not in the grammar at all and are
# reported as `malformed_type_expr`.
UNIT_SUFFIX_NOT_NUMERIC = "unit_suffix_not_numeric"
# A suffix whose *unit* expression is malformed -- whitespace inside the
# brackets, a zero or leading-zero exponent, `1` in a product (28.2). Separate
# from `malformed_type_expr` for the reason `array_arity` is: the reader is
# looking at a different part of what they wrote.
MALFORMED_UNIT_EXPR = "malformed_unit_expr"
UNDECLARED_UNIT_ATOM = "undeclared_unit_atom"
# A `units` key that is not a `UnitIdent` (28.1, 28.2). A YAML integer key such
# as `1:` arrives here rather than as a key-kind error: every key is carried as
# text, and `1` simply fails the identifier grammar.
MALFORMED_UNIT_ATOM = "malformed_unit_atom"
DUPLICATE_UNIT_ATOM = "duplicate_unit_atom"
# In v0 the only valid declaration body is an empty mapping (28.1).
INVALID_UNIT_DECLARATION = "invalid_unit_declaration"

# --- Structural imports (spec 3) ------------------------------------------
IMPORT_CYCLE = "import_cycle"
DUPLICATE_KEY_AFTER_IMPORT = "duplicate_key_after_import"
INVALID_IMPORT_SHAPE = "invalid_import_shape"
UNREADABLE_IMPORT = "unreadable_import"
MULTIDOC_IMPORT = "multidoc_import"
URI_FRAGMENT_IMPORT = "uri_fragment_import"
EMPTY_IMPORT = "empty_import"
NON_STRING_IMPORT_PATH = "non_string_import_path"

# --- Feature model (spec 4) -----------------------------------------------
UNKNOWN_FEATURE = "unknown_feature"
MISSING_REQUIRED_FEATURE = "missing_required_feature"

# --- Phases (spec 6) ------------------------------------------------------
OBJECT_GRAPH_PHASE = "object_graph_phase"
INVALID_PHASE_FLOW = "invalid_phase_flow"

# --- Traits (spec 7.3) ----------------------------------------------------
UNKNOWN_TRAIT = "unknown_trait"
# A `behavior` entry naming a marker v0 does not define (spec 15). Separate from
# `unknown_trait`: a type trait is a predicate on a type declared in the
# top-level `traits` section, and a behavior marker is a statement about a
# process. They are different vocabularies, and the fix is in a different place.
UNKNOWN_BEHAVIOR = "unknown_behavior"
IMPLEMENTS_NUMERIC = "implements_numeric"
REDECLARE_NUMERIC = "redeclare_numeric"

# --- Views (spec 7.4) -----------------------------------------------------
OBJECT_BEARING_VIEW_FIELD = "object_bearing_view_field"
INVALID_VIEW_FIELD_TYPE = "invalid_view_field_type"
STATIC_VALUE_TYPE_MISMATCH = "static_value_type_mismatch"
NULL_STATIC_VALUE = "null_static_value"

# --- Contracts (spec 9) ---------------------------------------------------
CONTRACT_PARSE_ERROR = "contract_parse_error"
CONTRACT_TYPE_ERROR = "contract_type_error"
UNKNOWN_VIEW_FIELD = "unknown_view_field"
CONTRACT_STATIC_FALSE = "contract_static_false"
CONTRACT_INVALID_REFERENCE = "contract_invalid_reference"
CONTRACT_REFERENCE_SCOPE = "contract_reference_scope"
COMPARISON_CHAIN = "comparison_chain"

# --- Generic constraints and instantiation (spec 8) -----------------------
TYPE_PARAM_NOT_IN_INPUT = "type_param_not_in_input"
UNINFERABLE_TYPE_PARAM = "uninferable_type_param"
CONFLICTING_INFERENCE = "conflicting_inference"
MALFORMED_CONSTRAINT = "malformed_constraint"
CONSTRAINT_ON_CONCRETE = "constraint_on_concrete"
CONSTRAINT_NOT_SATISFIED = "constraint_not_satisfied"
MISSING_TYPE_PARAM_DOMAIN = "missing_type_param_domain"
BAD_TYPE_PARAM_DOMAIN = "bad_type_param_domain"

# --- Object tracking / linearity (spec 12, 13) ----------------------------
OBJECT_OUTPUT_UNUSED = "object_output_unused"
OBJECT_FANOUT = "object_fanout"
OBJECT_INPUT_NO_SOURCE = "object_input_no_source"
OBJECT_INPUT_MULTI_SOURCE = "object_input_multi_source"
# A missing fate (input) or provenance (output) -- i.e. an implicit Object
# discard or creation (spec 13.1) -- is reported with the single
# `incomplete_objects` code (the spec's §4.4 error name); there are no separate
# implicit_create / implicit_discard codes.
INCOMPLETE_OBJECTS = "incomplete_objects"
MULTIPLE_FATES = "multiple_fates"
MULTIPLE_PROVENANCES = "multiple_provenances"
# An `objects.map` entry whose source and target ports have different resolved
# types (spec 14.1). Distinct from `binding_type_mismatch`, which is a value
# bound to a port: this is a process's own claim that one of its ports carries
# the identity of another, between ports whose Object slots do not correspond.
OBJECTS_MAP_TYPE_MISMATCH = "objects_map_type_mismatch"
OBJECTS_PATH_NOT_FOUND = "objects_path_not_found"
# An `objects` path naming a Pure Data port (spec 14). All four declarations
# are defined over Object slots and a Pure Data port has none, so the entry
# says nothing and completeness never reaches it. Renamed from
# `pure_data_in_transform` in 0.2, when the rule stopped being a transform rule:
# 14.4.1 stated it only of `transform`, and `map` / `consume` / `create` passed
# such a path in silence.
PURE_DATA_IN_OBJECTS = "pure_data_in_objects"
DATA_INDEGREE = "data_indegree"
OBJECT_VIA_BIND = "object_via_bind"
# The counterpart of `object_via_bind` (spec 11, added in revision 0.4): a Pure
# Data input port bound under `state`, by a reference or by a literal. Until 0.4
# only the `bind` direction was a rule, so such a binding was valid -- and a tool
# that read the section as the kind treated information as material.
DATA_VIA_STATE = "data_via_state"

# --- Transforms (spec 14.4) -----------------------------------------------
UNKNOWN_TRANSFORM_KIND = "unknown_transform_kind"
INVALID_TRANSFORM_ROLES = "invalid_transform_roles"
TRANSFORM_ROLE_TYPE_MISMATCH = "transform_role_type_mismatch"

# --- Structured nodes (spec 16-21) ----------------------------------------
CARRY_OUTPUT_MISSING = "carry_output_missing"
# A carry output exists but does not match the carried input port's type or
# phase, violating structured carry compatibility (spec 16): the value threaded
# across iterations must be same-name, same-type, and same-phase.
CARRY_TYPE_MISMATCH = "carry_type_mismatch"
CARRY_PHASE_MISMATCH = "carry_phase_mismatch"
CARRY_OUTPUT_NOT_CARRY_MODE = "carry_output_not_carry_mode"
# An Object-bearing carry whose target relates the carried input port to the
# same-name output port in neither of the two ways spec 16 permits. Balanced
# Object accounting is not enough: the node's own Object correspondence would
# have to name a position within a collection, which v0 cannot express.
CARRY_NOT_THREADED = "carry_not_threaded"
# `map` / `fold` with no `each` source (spec 17, 18). Their shape is the body L
# times and L is the common length of the each sources, so there is no L to
# index it by. An absent `each` and an empty one are the same error.
MISSING_EACH_SOURCE = "missing_each_source"
ONE_SIDED_OBJECT_OUTPUT = "one_sided_object_output"
# The two arms of a `branch` have unequal Object skeletons (spec 20.2, 12.4.7).
# Renamed from `branch_not_identity_equivalent` in 0.1, when what the check
# compares stopped being a pair of `objects` declarations and became the
# skeleton the arms derive -- from a body graph as readily as from a section.
BRANCH_SKELETON_MISMATCH = "branch_skeleton_mismatch"
BRANCH_COMMON_TYPE_MISMATCH = "branch_common_type_mismatch"
OUTPUT_NOT_LISTED = "output_not_listed"
INVALID_OUTPUT_MODE = "invalid_output_mode"
OBJECT_OUTPUT_BAD_MODE = "object_output_bad_mode"
NONCARRY_OBJECT_OUTPUT_UNLISTED = "noncarry_object_output_unlisted"
# A `do_while` node's `outputs` listing the reserved `exhausted` output (spec
# 19.3). That section shapes the target process's outputs, and `exhausted` is
# the node's own, so there is nothing for a mode to say about it.
RESERVED_OUTPUT_LISTED = "reserved_output_listed"
ZIP_MISMATCH = "zip_mismatch"
MISSING_MAX_ITERATIONS = "missing_max_iterations"
# `max_iterations` present but not an integer of at least 1 (spec 19,
# requirement 5). A do_while invokes its target at least once, so a bound below
# one contradicts the node's own semantics.
INVALID_MAX_ITERATIONS = "invalid_max_iterations"
BAD_CONDITION_OUTPUT = "bad_condition_output"
NONCARRY_OBJECT_OUTPUT_IN_DO_WHILE = "noncarry_object_output_in_do_while"

# --- Script processes (spec 22) -------------------------------------------
SCRIPT_OBJECT_PORT = "script_object_port"
SCRIPT_HAS_OBJECTS = "script_has_objects"
UNSUPPORTED_SCRIPT_LANGUAGE = "unsupported_script_language"

# --- Entry process (spec 10.3) --------------------------------------------
NO_ENTRY_PROCESS = "no_entry_process"
UNKNOWN_ENTRY_PROCESS = "unknown_entry_process"
RECURSIVE_PROCESS_DEPENDENCY = "recursive_process_dependency"
# A cycle in the *node* dependency graph of one composite body (spec 10.2,
# 27 rule 21b). A different graph from the one `recursive_process_dependency`
# reports: that one is about which process invokes which, this one about the
# order of nodes within one body. An edge runs from one node to another where a
# `from` in a binding or control section (spec 21.0) of the second names an
# output of the first -- `branch.condition` and `do_while.max_iterations` are
# control sections that carry one.
NODE_DEPENDENCY_CYCLE = "node_dependency_cycle"

# --- References (spec 2.6) ------------------------------------------------
# Spec 2.6 separates three reference failures: a malformed one, one whose target
# does not exist, and one "not valid in its syntactic context" (an invalid
# reference scope). The first two have codes below; the third has none, because
# at v0's reference grammar there is nothing left for it to name. A body
# dataflow reference is `inputs.<port>` or `<node>.<output>`, so a
# wrongly-scoped one such as `outputs.a` still parses as `<node>.<output>` and
# is reported by its real defect -- no node named `outputs` -- as an unknown
# reference. Anything that does not parse at all is malformed_reference.
MALFORMED_REFERENCE = "malformed_reference"
UNKNOWN_REFERENCE = "unknown_reference"
# A reference to an output the node's target has but the node does not expose
# (spec 18-21): one its `outputs` section drops, or one the kind's default drops
# -- a non-carry Data output of a fold or do_while, a Data output of a branch.
# Not `unknown_reference`: the name exists, and the fix is to expose it.
OUTPUT_NOT_EXPOSED = "output_not_exposed"
BINDING_SOURCE_ARITY = "binding_source_arity"
# The other direction of the degree rules: a binding entry that names no input
# port of the target process (spec 11). `data_indegree` and the Object input
# codes report a port nothing binds; this reports a binding with no port. For a
# `branch` the correspondence holds against each arm, so an argument naming a
# port only one arm declares is reported here.
BINDING_PORT_NOT_FOUND = "binding_port_not_found"
# The same correspondence at a composite's other end (spec 12.3, revision 0.5): its
# `returns` entries and its output ports, one to one, Pure Data outputs included. An
# output with no entry gives no value -- a node binding it reads nothing -- and an
# entry naming no output is returned nowhere (most often a misspelled name). Named
# after the input-side pair: `binding_port_not_found` has `return_port_not_found`.
OUTPUT_NOT_RETURNED = "output_not_returned"
RETURN_PORT_NOT_FOUND = "return_port_not_found"

# --- Binding type compatibility (spec 11.1) -------------------------------
# A bound value's resolved type must match the port it is bound to. The three
# codes split by *what* was bound, following the same house rule as the degree
# codes (`data_indegree` vs `object_input_no_source`): the fix differs per site.
BINDING_TYPE_MISMATCH = "binding_type_mismatch"
RETURN_TYPE_MISMATCH = "return_type_mismatch"
LITERAL_TYPE_MISMATCH = "literal_type_mismatch"
# A literal is Pure Data and cannot introduce an Object identity (spec 11.1.1, 13),
# so it may not be bound to an Object-bearing port. Distinct from
# `literal_type_mismatch`: the literal is not the wrong *type*, it is the wrong
# *kind of thing* for that port, and no literal would be right.
LITERAL_ON_OBJECT_PORT = "literal_on_object_port"

# --- Constant slots (spec 11.2) -------------------------------------------
# A constant slot is Pure Data, so an Object-bearing value must not fill one
# (spec 11.2). Distinct from `literal_on_object_port`, which is the mirror
# case -- a literal bound to an Object-bearing *port*. A slot's other
# conditions need no code of their own: it is treated as an input port, so its
# phase is `invalid_phase_flow`, its type `binding_type_mismatch`, and an
# unresolvable `from` `unknown_reference`.
OBJECT_IN_CONSTANT_SLOT = "object_in_constant_slot"
# An `each` source is traversed element-wise, so it must be an Array (spec 11.1,
# 17, 18). Separate from `binding_type_mismatch`, which is what an Array of the
# wrong element type gets: this one is not the wrong element type, it is not a
# collection at all, so there is nothing to traverse.
EACH_SOURCE_NOT_ARRAY = "each_source_not_array"
# A branch argument must correspond to a same-name, same-type input port of each
# arm (spec 20 requirement 2) -- so this fires both when the bound value is wrong
# and when the two arms disagree about the port it feeds.
ARG_TYPE_MISMATCH = "arg_type_mismatch"
# `branch.condition.from` must be a Boolean Data value (spec 20). Distinct from
# `bad_condition_output`, which is do_while's condition naming a target output.
BAD_CONDITION_TYPE = "bad_condition_type"


# --- Advisory codes (spec 1.1) --------------------------------------------
# A warning reports something the specification states as a *condition* rather
# than as a rule, so a document that draws one is still portable v0.
#
# An atomic process's `Array` output port whose length nothing in the document
# relates to its inputs. Spec 1.1 makes the resource bound conditional on every
# such port having a length that is derivable -- from `objects.map` (14.1),
# `objects.transform` (14.4), or the `object_identity_map` inference (15) -- or
# bounded by something v0 does not check. This code reports the ports that meet
# neither, which is exactly the condition failing: a document that draws none is
# one whose Object count has an upper bound computable once the run phase
# arguments are given.
#
# It is not an error. v0 cannot see into an atomic process (14.1), so whether
# such a port is bounded in fact is not something validation can decide.
ARRAY_OUTPUT_LENGTH_NOT_DERIVABLE = "array_output_length_not_derivable"

# --- Compartments (spec 29) ------------------------------------------------
# An experimental feature (spec 4.5). Every code here reports a declaration a
# process or type wrote; none of them reports a derived relation, because
# nothing in 29.9 asks validation to derive one.

#: `compartments` on a type whose `domain` is not `object` (spec 29.9 check 1).
COMPARTMENTS_ON_DATA_TYPE = "compartments_on_data_type"

#: A `compartments` mapping with anything in it (spec 29.9 check 2). v0 states
#: no number of compartments and gives no way to name one, so the mapping is
#: empty; a non-empty one is left to a later revision.
COMPARTMENTS_NOT_EMPTY = "compartments_not_empty"

#: A `from` or `to` that does not name an Object-bearing port of the process,
#: or names one on the wrong side (spec 29.9 check 3). An entry runs from an
#: input port to an output port: those are the two sides a relation has, since
#: an atomic process has no interior in which one thing is earlier than another.
COMPARTMENT_PATH_INVALID = "compartment_path_invalid"

#: A `kind` outside the six of spec 29.4 (check 4).
UNKNOWN_COMPARTMENT_KIND = "unknown_compartment_kind"

#: `kind: identity` between ports whose resolved types differ (spec 29.9
#: check 5). The diagonal is meaningless between two coordinate systems that
#: are not the same one.
COMPARTMENT_IDENTITY_TYPE_MISMATCH = "compartment_identity_type_mismatch"

#: A cross-carrier (input port, output port) pair that nothing accounts for
#: (spec 29.9 check 6). A same-carrier pair left out is `identity`; across two
#: carriers an omission would claim that nothing crossed, and `none` is the zero
#: of composition, so a forgotten crossing is cut rather than weakened.
COMPARTMENT_PAIR_UNACCOUNTED = "compartment_pair_unaccounted"

#: `compartment_map` on a process that is not atomic (spec 29.9 check 7). A
#: composite derives its relation from its body and never declares one.
COMPARTMENTS_ON_NON_ATOMIC = "compartments_on_non_atomic"

#: A written `compartment_map` that disagrees with the
#: `compartment_identity_map` marker the same process carries (spec 29.9
#: check 8).
COMPARTMENT_MARKER_DISAGREES = "compartment_marker_disagrees"

#: Advisory (spec 29.4): a `kind` other than `none` written between two ports
#: that each have exactly one compartment says no more than any other of the
#: five, since they all coincide there. Hygiene, not soundness.
COMPARTMENT_KIND_VACUOUS = "compartment_kind_vacuous"

#: Advisory codes. A warning never makes a document invalid.
WARNING_CODES: frozenset[str] = frozenset(
    {ARRAY_OUTPUT_LENGTH_NOT_DERIVABLE, COMPARTMENT_KIND_VACUOUS}
)


def _collect_codes() -> frozenset[str]:
    codes = set()
    for name, value in globals().items():
        if name.isupper() and isinstance(value, str) and not name.startswith("_"):
            codes.add(value)
    return frozenset(codes)


#: Every error code known to the specification vocabulary. Conformance
#: fixtures may only reference codes in this set.
ERROR_CODES: frozenset[str] = _collect_codes() - WARNING_CODES

#: Errors and warnings together -- what a fixture may name at all.
ALL_CODES: frozenset[str] = ERROR_CODES | WARNING_CODES
