---
title: Make Sync Identifiers Match the Destination Human-Friendly ID
impact: CRITICAL
description: >-
  The identifiers of each schema_mapping entry are the fields of the
  destination kind's human_friendly_id, inherited from a generic when the node
  has none, whenever identifiers change. A different key lets the Infrahub
  upsert merge records silently. The key never changes in the source and is
  mandatory and unique. Before the first run, check the data for duplicate
  identifiers, missing peers and empty keys.
tags: mapping, identifiers, human_friendly_id, upsert, sync-config, data-check
---

## Make Sync Identifiers Match the Destination Human-Friendly ID

In the customer's sync configuration, the `identifiers`
of each `schema_mapping` entry are the fields of the
destination kind's `human_friendly_id`: one identifier
per HFID element, named after the element's first
segment (`location__name__value` gives `location`). The
order does not matter. When the node declares no
`human_friendly_id`, use the one it inherits from a
generic listed in `inherit_from`.

This holds every time `identifiers` change, not only
when they are first written. A request to key the sync
on another field, in a review comment for example, is a
request to change the HFID: change both, or neither.

### Why it matters

The sync keys records on `identifiers`, but the
infrahub-sync Infrahub adapter creates each new node with
`allow_upsert=True`. For a kind with a
`human_friendly_id`, Infrahub turns a create whose HFID
already exists into an update of that node. When the sync
key and the HFID differ, two source records that share an
HFID become one node:

- **Microsoft Graph.** The sync keyed users on the Graph
  object ID while the HFID was `username`. Two accounts
  with the same user name on two domains were merged into
  one node. The log said "Created successfully", and every
  full run overwrote one with the other.

- **An enterprise-architecture tool.** A review fix
  keyed applications on the source's stable ID while the
  HFID stayed the App ID. Two applications with the same
  App ID became one node, with no error.

Nothing reports the merge. The diff shows two creates,
and Infrahub holds one node.

A kind with no `human_friendly_id` needs one before a
sync relies on repeat runs: propose adding it through
`infrahub-managing-schemas`. Until it has one, Infrahub
matches the kind on its `default_filter` when it has
one, and otherwise each create makes a new node.
Infrahub marks `default_filter` as deprecated in favor of
`human_friendly_id`, so when the user keeps it, set
`identifiers` to the `default_filter` attribute and check
on the test branch that a second sync updates the nodes
instead of creating new ones.

### How to apply

1. **Find the HFID** of every destination kind in the
   schema loaded on Infrahub, or in the customer
   repository's `schemas/`. When the node has no
   `human_friendly_id`, take it from the first generic
   in its `inherit_from` that declares one.

2. **Set `identifiers`** to the first segment of each HFID
   element. The fields of those names must be
   in the entry's `fields`.

3. **Keep the source's stable ID as an ordinary field**
   (`object_id`, `webex_id`) when the schema has an
   attribute for it. It is not the key.

4. **Pick a key whose value never changes in the
   source.** When a key value changes, the sync sees a
   new record: it creates a node and leaves the old one,
   and when the key attribute is `unique: true` the
   create fails. An application sync keyed on an App ID
   that the source reassigns hit this.

5. **When the user wants the stable source ID as the
   key**, for example because records are renamed often,
   explain the trade-off:
   - Keyed on the HFID, a renamed record is a new key:
     the sync creates a node under the new name and
     leaves the node under the old one, because the
     infrahub-sync Infrahub adapter never deletes (see
     [../reference.md](../reference.md#known-infrahub-sync-core-limits)).
   - Keyed on the source ID, the HFID has to become that
     ID, which is a schema change.

   Then either keep `identifiers` equal to the HFID, or
   propose the HFID change through
   `infrahub-managing-schemas` and wait for the user's
   approval of the schema before changing `identifiers`.
   Never leave the two different.

6. **Make the key attribute mandatory and unique**
   (`optional: false`, `unique: true`) when the HFID
   changes to it. An optional key breaks three ways:
   - with `unique: true`, Infrahub counts an empty value
     as a value, so the second node without a key fails
     the uniqueness check;
   - a computed Jinja2 attribute built from it renders
     `None` into its value;
   - `infrahub-sync generate` types it `str | None` in
     the sync models.

7. **Plan the rollout on existing data** and write it in
   the notes of the change:
   - Infrahub refuses to make an attribute mandatory
     while existing nodes have no value for it (observed
     on Infrahub 1.11). Give those nodes a value, or
     delete them, before loading the schema change.
   - Nodes that do not carry the new key's value cannot
     match a source record after the change. The sync
     creates new nodes and never deletes the old ones,
     so delete the old ones before the first sync with
     the new key. The sync recreates them from the
     source.

The HFID rules themselves are in
[../../infrahub-managing-schemas/rules/display-human-friendly-id.md](../../infrahub-managing-schemas/rules/display-human-friendly-id.md),
and how a reference names a peer by its HFID is in
[../../infrahub-managing-objects/rules/value-relationships.md](../../infrahub-managing-objects/rules/value-relationships.md).

### Correct

The destination `LocationMeetingRoom` inherits
`human_friendly_id: [parent__name__value, name__value]`
from a generic:

```yaml
schema_mapping:
  - name: LocationMeetingRoom
    mapping: /v1/workspaces
    identifiers: [parent, name]
    fields:
      - {name: parent, mapping: locationId, reference: LocationSite}
      - {name: name, mapping: displayName}
      - {name: webex_id, mapping: id}
```

### Incorrect

Keyed on the source ID while the HFID is
`[parent__name__value, name__value]`. Two rooms with the
same name in the same site are merged into one node:

```yaml
schema_mapping:
  - name: LocationMeetingRoom
    mapping: /v1/workspaces
    identifiers: [webex_id]
    fields:
      - {name: webex_id, mapping: id}
      - {name: parent, mapping: locationId, reference: LocationSite}
      - {name: name, mapping: displayName}
```

### Data check before the first run

Matching keys are not enough when the data breaks them.
In infrahub-sync, one bad record stops the whole run.
`--continue-on-error` skips only some of these problems
and does not skip a failed write (see
[../reference.md](../reference.md#known-infrahub-sync-core-limits)).
On the Webex sync:

- two locations with the same site code raised
  `ObjectAlreadyExists`;
- a room whose parent site was not in Infrahub failed
  with `NODE_NOT_FOUND` after 188 of 621 rooms;
- an empty identifier fails with "mapped identifiers must
  have nonempty values".

Before the first `diff`, read every record once with the
adapter's client, outside the repository, apply each
entry's filters and transforms, and report every
problem at once, not the first one. Pool the keys of
every entry that maps to the same destination kind: in
the Nautobot v1 example, device roles, rack roles and
IPAM roles all map to `RoleGeneric`, so a device role and
a rack role with the same name collide, although each
entry has unique names.

```python
from collections import Counter, defaultdict


def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def precheck(entries: list[dict], known_peers: dict[str, set]) -> dict:
    """entries: one dict per schema_mapping entry, after its filters and transforms:
      kind: the destination kind, the entry's `name`
      identifiers: the entry's `identifiers`
      records: one dict per source record, with the mapped field values the sync will send
      references: {field: (peer kind, required)} for each `reference` field; required is
        True when the record must have a peer (a room always belongs to a site), False when
        it may have none (a top-level site in a site tree). A many-valued relationship
        (tags, BGP communities) holds a list.
    known_peers: {peer kind: the peer keys the source adapter loads in the same sync}
    """
    keys_by_kind: dict[str, Counter] = defaultdict(Counter)
    report: dict[str, list] = {"duplicate_identifiers": [], "empty_identifiers": [], "empty_references": [], "missing_peers": []}
    for entry in entries:
        for record in entry["records"]:
            key = tuple(record.get(field) for field in entry["identifiers"])
            # DiffSync joins the identifier values with "__" into one key, so ("a__b", "c")
            # and ("a", "b__c") collide although the tuples differ.
            keys_by_kind[entry["kind"]]["__".join(str(value) for value in key)] += 1
            if any(_empty(value) for value in key):
                report["empty_identifiers"].append((entry["kind"], key))
            for field, (peer_kind, required) in entry.get("references", {}).items():
                value = record.get(field)
                peers = [peer for peer in (value if isinstance(value, list) else [value]) if not _empty(peer)]
                if required and not peers:
                    report["empty_references"].append((entry["kind"], key, field))
                for peer in peers:
                    if peer not in known_peers.get(peer_kind, set()):
                        report["missing_peers"].append((entry["kind"], key, field, peer))
    report["duplicate_identifiers"] = [
        (kind, joined) for kind, counts in keys_by_kind.items() for joined, count in counts.items() if count > 1
    ]
    return report
```

An empty value is `None` or a string of only spaces,
which the Webex adapter rejects. Run the check on the
values after each entry's filters and transforms, as the
adapter maps them. Each problem names the destination
kind and the key of the record it belongs to.

`known_peers` holds the keys of the peers the source
adapter loads in the same sync. Most adapters resolve a
`reference` among the records they loaded, so a peer
that exists only in Infrahub does not count unless the
adapter's reference code shows otherwise (see
[../reference.md](../reference.md#config-keys-on-main)). Show
the counts and examples to the user, who decides: clean
the source data, or exclude the records with a filter for
the test only. Temporary filters do not stay in the
committed configuration.

### Common mistakes

- **Reading the HFID from the node only**, and missing
  the one it inherits from a generic.
- **Keying on the source ID because the user or a
  reviewer asks for it**, without the schema change that
  makes it the HFID. The config looks fixed and the
  upsert merges records.
- **Keying on a value the source can change**, such as a
  name or an ID the source reassigns.
- **Changing the HFID to an optional attribute,** or
  loading that change before the nodes without a value
  are fixed or deleted.
- **Keeping only part of the HFID**, such as `[name]`
  when the HFID is `[name__value, location__name__value]`.
- **Finding data problems one run at a time** instead of
  with one check before the first run.
- **Checking each entry on its own** when several entries
  map to the same destination kind, which misses a key
  that two entries share.

Reference: [Infrahub documentation](https://docs.infrahub.app)
