---
title: Count a Generator's HTTP responses
impact: LOW
tags: testing, performance, custom_recorder
---

## Count a Generator's HTTP responses

Impact: LOW

On infrahub-sdk 1.25.0, install a counter on a dedicated
client's `config.custom_recorder` **before constructing
the Generator**. On other versions, check that the hook
exists and the clone shares its recorder before relying
on the count.

### Why order matters

The constructor clones the client. The clone has a separate
configuration that points to the same recorder object.
Changing the parent's recorder later leaves the clone
recording elsewhere. Resetting the shared counter in place
works for both clients.

Wrap the existing recorder. The SDK calls `record(response)`
synchronously, so use a plain `def`. Count once and forward
that response once. Leave the private `_init_client` alone.
Patching httpx affects other clients, and `Config.requester`
replaces the sender.

### Measure one target twice

Use an isolated fixture because a Generator can write and
delete data. Replace the `generators.site_inventory` import
with your project's helper and `ams-01` with your test site.
The helper `build_generator(client, site)` must construct
your Generator with that client, your registered query,
the site parameters and the test branch.

**Incorrect.** This clone keeps the previous recorder.

```python
client = InfrahubClient()
counter = RequestCounter(client.config.custom_recorder, client.config.address)
generator = build_generator(client, site)
client.config.custom_recorder = counter
```

**Correct.** Count from before construction through
`collect_data()` and `run()`. Save the first result before
resetting. Build a fresh Generator for the unchanged rerun.

```python
import asyncio
from urllib.parse import urlsplit

from infrahub_sdk import InfrahubClient

from generators.site_inventory import build_generator


class RequestCounter:
    def __init__(self, previous, address):
        self.previous = previous
        self.base = urlsplit(address).path.rstrip("/")
        self.reset()

    def reset(self):
        self.total = self.schema = self.graphql = 0

    def record(self, response):
        self.total += 1
        request = response.request
        path = urlsplit(str(request.url)).path
        if request.method == "GET" and path == self.base + "/api/schema":
            self.schema += 1
        graphql = self.base + "/graphql"
        parent, _, branch = path.rpartition("/")
        if request.method == "POST" and (path == graphql or (parent == graphql and branch)):
            self.graphql += 1
        self.previous.record(response)

    def counts(self):
        return dict(total=self.total, schema_gets=self.schema, graphql_posts=self.graphql)


async def main():
    site = "ams-01"
    client = InfrahubClient()
    counter = RequestCounter(client.config.custom_recorder, client.config.address)
    client.config.custom_recorder = counter

    generator = build_generator(client, site)
    data = await generator.collect_data()
    await generator.run(identifier=site, data=data)
    first = counter.counts()

    counter.reset()
    generator = build_generator(client, site)
    data = await generator.collect_data()
    await generator.run(identifier=site, data=data)
    rerun = counter.counts()

    print("Recorded HTTP responses (schema cold)", {"first": first, "rerun": rerun})


if __name__ == "__main__":
    asyncio.run(main())
```

Keep runs sequential. To use a new counter instead, wrap
the original recorder before each new build and retire the
previous Generator first.

### Read the counts

Report **recorded HTTP responses**. Include pagination and
reads after allocations. Adding SDK method calls would
double count work.

- Count GraphQL POSTs under the configured base path at
  `/graphql` or `/graphql/<branch>` as a subset. Ignore
  query parameters. The stored query from `collect_data()`
  posts to `/api/query/<name>` with `update_group=true`.
  It contributes only to the total.
- Both fresh clones start with an empty schema cache.
  Include GETs to `/api/schema` and show them separately.
  Subtracting them gives a non-schema subtotal. Report a
  warm run separately only if its schema was already cached.
- Some wire attempts stay hidden. HTTP 429 retries default
  on independently of `retry_on_failure`, which defaults
  off. After rate-limit, transport or transient HTTP retries,
  only the response returned by the handlers counts. With
  transient retries enabled, a GraphQL error can trigger a
  new POST, so each returned POST response counts. A send
  that raises without returning a response and a streaming
  download add nothing.

### Compare like runs

Compare script to script with the same fixture, target,
version and cache state. Restore the fixture before each
first run. An `infrahubctl generator` invocation pays startup
and import costs once and can loop over several targets.
Its separate synchronous client sends the local query,
which the async client's recorder misses.

Compare counts first. For elapsed time, alternate versions
of the Generator for at least three runs per side and
report medians. If a low count still takes too long,
check client work and use
[infrahub-diagnosing-performance](../../infrahub-diagnosing-performance/SKILL.md)
to investigate server time. Counts alone cannot locate a delay.
