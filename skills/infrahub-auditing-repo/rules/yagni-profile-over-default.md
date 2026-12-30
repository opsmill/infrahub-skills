---
title: yagni-profile-over-default
impact: MEDIUM
ladder_step: 2
tags: audit, yagni, profile, defaults
---

# Rule: yagni-profile-over-default

**Severity**: MEDIUM
**Category**: YAGNI / Cost-to-Fix
**Ladder step**: 2 — a cheaper built-in already covers this

## What It Checks

A Profile (a node or generic whose `generate_profile` is true
or missing, since it defaults to true, plus a Profile instance
in `objects/`) that carries a **single, fixed value set
that never varies per object**. If every object assigned the
Profile would get the exact same value, and there is no second
Profile offering a different value for the same attribute, the
Profile is doing the job of an attribute `default_value` — at the
cost of an extra node kind, a relationship, and priority
resolution.

## Why it matters

`default_value` on the attribute gives the same constant to every
object for free, in the schema, visible at the point of
definition. A Profile that only ever holds one value adds moving
parts (a Profile instance to create, assign, and keep in
existence) with no benefit: nothing varies, nothing needs central
re-tuning across competing value sets.

Reserve Profiles for values that genuinely vary across objects or
that operators re-tune centrally. One constant value is a
`default_value`.

## Checks

1. A node or generic generates a Profile kind
   (`generate_profile` true or missing) and exactly one Profile
   instance exists for it in `objects/`.

2. That Profile sets a value for an attribute that is otherwise
   identical to what a plain `default_value` would produce — no
   other Profile instance offers a competing value for the same
   attribute.

3. No object assigned the Profile depends on it being swapped for
   a different Profile later (no evidence of per-object or
   per-fleet variation in the data).

4. For a Profile of a generic, the `default_value` goes on the
   attribute of the generic. It gives every object the value the
   Profile gives it today only when both of these hold:
   - No node that inherits from the generic defines the
     attribute itself. A node inherits an attribute of a generic,
     with its default value, only when the node does not define
     an attribute of the same name
     ([`inherit_from_interface`][inherit-from-interface]), so a
     default on the generic does not reach that node.
   - Every object of every inheriting node is assigned the
     Profile. A Profile gives its value only to the objects it is
     assigned to. A default value applies to the objects of every
     node that inherits the attribute, assigned or not. An object
     left without the Profile may depend on having no value or
     another value.

   When the repository shows that one of them fails, do not
   report the Profile. When the repository does not show them,
   for example because an inheriting node's schema or its object
   files are missing, report the Profile and name in the finding
   what the author must check. For missing object files, include
   `verify_all` in the finding. Map each missing kind to the
   Profile name the author must confirm on every object before
   replacing the Profile, e.g. `{"DcimSensor": "poll-fast"}`.

[inherit-from-interface]: https://github.com/opsmill/infrahub/blob/infrahub-v1.12.7/backend/infrahub/core/schema/node_inheritance_handler.py#L42-L46

## What NOT to flag

- Nodes or generics with **two or more** Profiles offering different values
  for the same attribute (real central tuning).
- Profiles whose values operators are expected to change over
  time across a fleet (the "edit one place" benefit is real).
- `default_value` already in use — nothing to migrate.
- A Profile of a generic when the repository shows that a node
  that inherits from the generic defines the attribute itself, or
  that objects of an inheriting node are not assigned the Profile
  (check 4).

## Common Issues

- A single `ProfileDcimDevice` instance pinning `timezone: UTC`
  for every device that uses it, with no second profile and no
  per-device override anywhere in the data. Replace the Profile
  with `default_value: "UTC"` on the `timezone` attribute and drop
  the Profile instance and its assignment relationship.
- A single `ProfileDcimSensor` instance on the generic
  `DcimSensor` (no `generate_profile` key) pinning
  `poll_interval: 60`, assigned to every object of the two nodes
  that inherit from it, `DcimTemperatureSensor` and
  `DcimHumiditySensor`, neither of which defines `poll_interval`
  itself. Report it: set `default_value: 60` on the
  `poll_interval` attribute of the generic `DcimSensor` and drop
  the Profile instance and its assignments.
- A single `ProfileDcimPowerFeed` instance on the generic
  `DcimPowerFeed` pinning `voltage: 230`, assigned to every object
  of the inheriting node `DcimAcPowerFeed`, while the objects of
  the other inheriting node, `DcimDcPowerFeed`, have no Profile
  and no `voltage` value. Do not report it: a default on the
  generic would also give 230 to every `DcimDcPowerFeed` object.
- A "defaults" Profile created early in a project's life that was
  never joined by a second variant — the fixed value should have
  been a schema default from the start.

## Finding shape

Emit one finding per over-modeled Profile:
`{ "rule": "yagni-profile-over-default", "severity": "MEDIUM", "ladder_step": 2, "file": "<schema or profile file>", "line": "<n>", "default_on": "<Kind.attribute>", "default_value": "<value>", "replacement": "<default_value on the node or generic, and the Profile to drop>" }`

Put the full kind and attribute in `default_on` and the proposed
schema value in `default_value`. The `replacement` tells the author to
load that default on the node or generic before deleting the
Profile. The schema load that adds a `default_value`
runs no data migration, because its
[update mode is `allowed`][default-value-update], so it rewrites
no stored value. An object that stores no value for the attribute
[reads the new default][attribute-default] after the load,
including objects that existed before it.

On Infrahub 1.12.7, [deleting the Profile][profile-delete]
schedules a refresh of its assigned objects. When no other
Profile supplies the attribute, the refresh [restores the schema
default][profile-reset] for a value supplied by the removed
Profile. Only on versions where this behavior is unverified,
ask the author to confirm it on a test instance first.

[profile-delete]: https://github.com/opsmill/infrahub/blob/infrahub-v1.12.7/backend/infrahub/graphql/mutations/profile.py#L187-L201
[profile-reset]: https://github.com/opsmill/infrahub/blob/infrahub-v1.12.7/backend/infrahub/profiles/node_applier.py#L110-L114

[default-value-update]: https://github.com/opsmill/infrahub/blob/infrahub-v1.12.7/backend/infrahub/core/schema/generated/attribute_schema.py#L109-L111
[attribute-default]: https://github.com/opsmill/infrahub/blob/infrahub-v1.12.7/backend/infrahub/core/attribute.py#L198-L201
