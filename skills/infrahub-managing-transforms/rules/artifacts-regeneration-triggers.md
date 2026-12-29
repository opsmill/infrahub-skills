---
title: What triggers artifact regeneration
impact: HIGH
tags: artifacts, regeneration, stored query, proposed changes
---

## What triggers artifact regeneration

Put every input to a stored artifact in the transform's
stored query when possible. A Python transform can read
extra data through `self.client` and render correctly once,
then silently leave the old file in place when that data changes.

### What a proposed change tracks

In the Infrahub 1.11.4 and 1.12.6 source, field-level
selection compares node changes with the stored query.
It checks for changes to fields the query reads for
that artifact. In 1.12.6 this includes fields used only
in filters, since they can change which objects match.
A second query
inside `transform()` adds no tracked fields, even if a
helper makes the call.

Infrahub always renders a target that has no artifact yet.
Changing the stored query, the artifact definition, or a
tracked transform file re-renders all targets of the
definition. Infrahub can also fall back to processing all
targets when it cannot narrow the selection. A fresh file
after a code change does not prove that a later data
change will trigger a render.

### Keep related data in the stored query

Follow relationships to the fields the file uses. If a
check or another transform shares a query you cannot
change, register a separate query and set the Python
class's `query` to its name. Move existing lookups there
too. Filter each query root to one node. Start closer to
the data only if a depth limit blocks the traversal.
For example, filtering interfaces by device ID can return
several interfaces. Infrahub then renders every target
again when a field the query reads changes on any device.

Suppose a device label includes its rack's name.
This query leaves a rack rename untracked if Python
uses the ID to fetch the name through `self.client`.

```graphql
query device_inventory($device: String!) {
  DcimDevice(name__value: $device) {
    edges { node { rack { node { id } } } }
  }
}
```

Give the label transform its own query and read the
rack name from the returned data.

```graphql
query device_label($device: String!) {
  DcimDevice(name__value: $device) {
    edges { node { rack { node { name { value } } } } }
  }
}
```

### Regenerate on demand for inputs outside the query

If an input must come from another branch, the client can
still read it. Have the consumer compare fresh output with
the stored file or request generation with
`POST /api/artifact/generate/<definition id>?branch=<target branch>`.
For a new artifact, [poll until the content is ready](./artifacts-async-regen-polling.md).
An existing artifact stays `Ready` during the render.
To detect changed content, read its `checksum` before the
POST and poll until it changes. Set a timeout because an
identical render leaves the checksum unchanged.

The built-in event actions in these versions run generators
or manage groups. Neither action regenerates artifacts.
