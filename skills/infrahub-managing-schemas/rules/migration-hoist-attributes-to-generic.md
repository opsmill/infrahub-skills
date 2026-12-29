---
title: Moving Node Attributes onto a Generic
impact: MEDIUM
tags: migration, generic, inherit_from, inherited, refactor
---

## Moving Node Attributes onto a Generic

In [#264](https://github.com/opsmill/infrahub-skills/issues/264),
moving five attributes from two node kinds to a new generic
on Infrahub 1.12.5 succeeded and kept every value. Both
kinds kept their local copies (`inherited: false`). A fresh
instance loaded from the same files inherited the attributes.
The inheritance logic was unchanged in 1.12.6. Other schema
changes can fail validation.

### Why it matters

A load merges the file into the stored schema. An
attribute that the stored node has and the file no longer
lists stays on the node, and inheritance skips a generic
attribute when the node already has a local attribute with
that name. In that example, `inherit_from`
listed the generic on both instances, so the refactor
looked complete.

Later edits to the attribute on the generic (choices,
default, constraints) reach the nodes on a new instance
and not on an upgraded one. The two instances drift, and
the goal of managing the attribute in one place is not met
where the data lives.

### How to check

After the load, read each node schema back from the
instance and look at `inherited` on each moved attribute.
The attribute table in `infrahubctl schema show <Kind>`
omits `inherited`. Use the SDK,
`client.schema.get(kind=...)`, or `GET /api/schema/<kind>`.

**Incorrect: checks that cannot tell the outcomes apart:**

```python
from infrahub_sdk import InfrahubClientSync

client = InfrahubClientSync()  # reads INFRAHUB_ADDRESS and INFRAHUB_API_TOKEN
schema = client.schema.get(kind="DcimSwitch")
assert "DcimDevice" in schema.inherit_from          # true on both instances
assert "os_version" in {a.name for a in schema.attributes}  # true on both
```

**Correct: reads `inherited` on the node's attribute:**

```python
from infrahub_sdk import InfrahubClientSync

client = InfrahubClientSync()  # reads INFRAHUB_ADDRESS and INFRAHUB_API_TOKEN
for kind in ("DcimSwitch", "DcimRouter", "DcimFirewall"):
    schema = client.schema.get(kind=kind)
    for attr in schema.attributes:
        if attr.name in ("serial_number", "asset_tag", "os_version"):
            print(kind, attr.name, "inherited" if attr.inherited else "node-local")
```

Reading `inherited` on the generic's own attributes proves
nothing: they are never inherited.

### Options on an instance that already holds the nodes

Explain the choice and its outcome in the schema comments.
Keeping the same names on an existing instance leaves local
copies. Rebuilding or choosing new names lets the nodes
inherit the fields from the generic.

- Accept the node-local copies. On every upgraded
  instance, make each later edit on the generic and on
  each node.
- Rebuild the instance from the schema files and reload
  the data, so every node gets the inherited copy.
- In the first load, add the attribute to the generic under
  a new name with `optional: true`. Copy and verify the data
  on every node. In a later load, remove the old field with
  `state: absent`. Follow the rename steps in
  [migration-state-absent.md](migration-state-absent.md).

What happens when one load marks the node attribute
`state: absent` and adds a same-named attribute to the
generic has not been verified. Do not use that route.

### Related

- [migration-state-absent.md](migration-state-absent.md)
  — removal and rename steps.
- [generic-membership-is-a-published-interface.md](generic-membership-is-a-published-interface.md)
  — what joining a generic changes for its consumers.

Reference: [validation.md](../validation.md) for
`infrahubctl` commands and branch-based schema changes.
