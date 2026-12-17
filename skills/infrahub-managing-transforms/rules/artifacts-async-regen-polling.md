---
title: Programmatic Artifact Regeneration Is Fire-and-Forget
impact: HIGH
tags: artifacts, regenerate, async, polling, CoreArtifact
---

## Programmatic Artifact Regeneration Is Fire-and-Forget

**Impact:** HIGH

``POST /api/artifact/generate/<def-id>?branch=<branch>`` returns
HTTP 200 as soon as the regen request is **queued**, not when
regen is **finished**. The async server-side regen can run
seconds later, and on a busy system can even run before a
recent generator's group-membership write is visible on the
read replica — at which point the regen sees the wrong target
set and silently produces nothing.

Any caller that triggers regen programmatically (catalog page,
CI job, generator orchestration) **must poll** ``CoreArtifact``
until every expected artifact is **body-ready**, with a hard
timeout that surfaces a warning instead of silently shipping
zero artifacts.

Counting nodes is not enough. Infrahub creates the
``CoreArtifact`` node with ``status`` ``Pending`` and no
``storage_id``, then fills both in only once the transform has
rendered and the content is in the object store. A poll that
stops at the count therefore returns artifacts whose content
fetch still 404s.

### Required shape of a programmatic regen helper

Every function that triggers regen MUST contain all four:

1. **A POST** to ``/api/artifact/generate/<def-id>?branch=<branch>``.
   Use whichever HTTP entry point fits — public methods like
   ``client.post(...)``, ``httpx.post(...)``, ``requests.post(...)``,
   ``aiohttp.ClientSession().post(...)``, or the infrahub_sdk's own
   private helper ``client._post(url=..., payload={}, params=...)``.
   The URL must contain the literal string
   ``/api/artifact/generate``.
2. **A loop** (``while``, ``for``, or ``async for``) that waits
   for completion. A function that POSTs and returns is the bug.
3. **A read** of ``CoreArtifact`` inside the loop —
   ``client.filters(kind="CoreArtifact", ...)`` or equivalent —
   to see what regen has produced so far.
4. **An acceptance predicate that requires a body**, not merely
   a node: ``status`` equal to ``"Ready"``, or a present
   ``storage_id``. Push it into the query
   (``status__value="Ready"``) or apply it to the fetched
   artifacts before counting them — either is fine, so long as
   a bodyless artifact cannot satisfy the count.

If any of the four is missing, you have written the bug. Refer
to "Correct pattern" below.

### Selecting one target: `nodes` takes artifact IDs

The request body's ``nodes`` list narrows the regeneration. It
holds the IDs of **existing artifacts**, not the IDs of target
nodes. The server matches each target's existing artifact ID
against the list and skips every target whose artifact is not in
it. A target node's ID matches no artifact, so the request returns
HTTP 200 and renders nothing.

To regenerate one target:

1. Look up its artifact with ``CoreArtifact`` filtered by
   ``definition__ids=[def_id]`` and ``object__ids=[target_id]``.
2. Send ``{"nodes": [artifact.id]}``.
3. Send ``{"nodes": []}`` only when the target has no artifact
   yet. An empty list renders the whole definition, because a
   target without an artifact cannot be selected by ID.
4. If no artifact appears after that, the target is probably not
   a member of the definition's target group.

``CoreArtifactDefinition.generate(nodes=...)`` in the SDK sends
the same field. Its docstring says "The IDs of target nodes",
which is wrong on this point: pass artifact IDs. It also sends no
``branch``, so it always targets the default branch.

Two more facts change how a single-target wait reads the result:

- An artifact that already exists keeps ``status`` ``Ready``
  during its re-render. Infrahub sets ``Pending`` only on an
  artifact it creates, so a ``status__value="Ready"`` filter
  returns the old artifact at once.
- When the new content has the same checksum as the stored
  content, Infrahub writes nothing: ``status``, ``checksum`` and
  ``storage_id`` all stay as they were. "Already up to date" and
  "not rendered yet" then look the same, so the wait has to end
  on a time bound, not only on a change.

Record ``storage_id`` before the request and treat a different
``storage_id`` as the new render. Refer to "One target" under
"Correct pattern".

### Anti-pattern

```python
async def regenerate(client, def_id, branch):
    # WRONG — fire-and-forget; "success" doesn't mean anything finished
    await client._post(
        url=f"/api/artifact/generate/{def_id}", payload={}, params={"branch": branch}
    )
    return "regenerated"
```

The second wrong shape does poll, but accepts a bare node:

```python
async def regenerate_and_wait(client, def_id, expected_count, branch):
    await client._post(
        url=f"/api/artifact/generate/{def_id}", payload={}, params={"branch": branch}
    )

    deadline = asyncio.get_event_loop().time() + 60
    while asyncio.get_event_loop().time() < deadline:
        artifacts = await client.filters(
            kind="CoreArtifact", definition__ids=[def_id], branch=branch
        )
        # WRONG — the node exists before its body does, so these
        # artifacts can still 404 on a content fetch
        if len(artifacts) >= expected_count:
            return artifacts
        await asyncio.sleep(2)

    raise TimeoutError(f"Artifact regen for {def_id} timed out")
```

### Correct pattern

```python
import asyncio

POLL_INTERVAL_SECONDS = 2
TIMEOUT_SECONDS = 60


async def regenerate_and_wait(client, def_id, expected_count, branch):
    """Trigger regen, poll until every artifact body is retrievable."""
    await client._post(
        url=f"/api/artifact/generate/{def_id}", payload={}, params={"branch": branch}
    )

    deadline = asyncio.get_event_loop().time() + TIMEOUT_SECONDS
    reposted = False
    while asyncio.get_event_loop().time() < deadline:
        artifacts = await client.filters(
            kind="CoreArtifact",
            definition__ids=[def_id],
            branch=branch,
            # Only artifacts whose rendered body is in storage.
            # Without this the count converges on Pending nodes.
            status__value="Ready",
        )
        if len(artifacts) >= expected_count:
            return artifacts
        if not reposted:
            # Re-POST once: covers the read-replica visibility gap
            await client._post(
                url=f"/api/artifact/generate/{def_id}",
                payload={},
                params={"branch": branch},
            )
            reposted = True
        await asyncio.sleep(POLL_INTERVAL_SECONDS)

    raise TimeoutError(
        f"Artifact regen for {def_id} did not converge to {expected_count} "
        f"retrievable artifacts within {TIMEOUT_SECONDS}s"
    )
```

Filtering in the query is one option. Narrowing the fetched
list works the same way, and suits a caller that wants to log
how many are still pending:

```python
ready = [a for a in artifacts if a.storage_id.value]
if len(ready) >= expected_count:
    return ready
```

The ``Ready`` filter above proves a body exists. It proves a new
render only for artifacts created by this request. For an
artifact that already existed, compare ``storage_id`` with the
value read before the request.

#### One target

Start the grace period after the regeneration POST returns.

```python
import asyncio

POLL_INTERVAL_SECONDS = 2
TIMEOUT_SECONDS = 60
# How long to wait before accepting unchanged content or reporting Error.
GRACE_SECONDS = 20


async def regenerate_target_and_wait(client, def_id, target_id, branch):
    """Regenerate one target's artifact and wait for the new render."""
    artifact = await client.get(
        kind="CoreArtifact",
        definition__ids=[def_id],
        object__ids=[target_id],
        branch=branch,
        raise_when_missing=False,
    )
    before = artifact.storage_id.value if artifact else None

    # `nodes` takes artifact IDs, never the target's ID. With no
    # artifact yet, [] renders the whole definition once.
    await client._post(
        url=f"{client.address}/api/artifact/generate/{def_id}?branch={branch}",
        payload={"nodes": [artifact.id] if artifact else []},
    )

    loop = asyncio.get_event_loop()
    start = loop.time()
    while loop.time() - start < TIMEOUT_SECONDS:
        current = await client.get(
            kind="CoreArtifact",
            definition__ids=[def_id],
            object__ids=[target_id],
            branch=branch,
            raise_when_missing=False,
        )
        if current:
            grace_elapsed = loop.time() - start >= GRACE_SECONDS
            if current.status.value == "Ready":
                if current.storage_id.value != before:
                    return current  # a new render was stored
                if grace_elapsed:
                    return current  # same content: already up to date
            if current.status.value == "Error" and grace_elapsed:
                raise RuntimeError(f"Artifact for {target_id} has status Error after regeneration")
        await asyncio.sleep(POLL_INTERVAL_SECONDS)

    raise TimeoutError(
        f"Artifact for {target_id} was not regenerated within {TIMEOUT_SECONDS}s"
    )
```

Infrahub can leave a pre-existing ``Error`` status set after a
successful re-render with the same checksum. This helper raises
if the artifact still reports ``Error`` after the grace period.
Report the observed status and say that this request's outcome
is unconfirmed. The artifact state alone cannot distinguish a
failed re-render from a successful same-checksum re-render that
left the old status in place.

### When this matters

- **Catalog/UI pages** that trigger regen on user action — the
  user clicks "deploy" and walks away; silent failure is the
  worst outcome.
- **CI jobs** that gate a deploy on regen success.
- **Orchestrators** that chain generator → regen → assertion.

Manual regen in the Infrahub UI doesn't need this — the UI
polls on its own.

Two separate visibility gaps sit behind the pattern, and each
element covers one. The single re-POST covers the read-replica
gap: a recent group-membership write may not be visible when
regen runs, so the first regen sees the wrong target set. The
readiness predicate covers the other: the ``CoreArtifact`` node
materialises before its rendered body does. Neither fixes the
other.

**Scope.** Readiness catches an artifact that has no body yet.
It does not catch a *stale* body on re-generation: an artifact
that already existed keeps ``status`` ``Ready`` and its previous
``storage_id`` for the whole re-render window, and keeps both
for good when the content did not change. A caller that must see
changed content compares ``storage_id`` (or ``checksum``) with
the value it read before the POST, and bounds the wait in time,
as "One target" shows.

Reference:
[Infrahub artifacts docs](https://docs.infrahub.app)
