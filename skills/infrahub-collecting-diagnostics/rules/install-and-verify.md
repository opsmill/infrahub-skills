---
title: Verify the binary; if it is missing, the user installs it
impact: HIGH
tags: install, verify, binary
---

## Verify the binary; if it is missing, the user installs it

Impact: HIGH

Always check whether `infrahub-collect` is already
on the user's `PATH` before going further. If it is
missing, stop and send the user to the
[install page](https://docs.infrahub.app/backup/collect/install).
Never download the binary, make it executable, or
give its download URL yourself.

### Why it matters

Users who already have the tool installed (for
example, provided by their platform team) need no
install step, and checking first surfaces the
installed version up front, which is useful context
for the expert reviewing the bundle later.

When it is missing, the user installs it. An agent
that downloads a binary and runs it runs code that
nobody reviewed, and the Claude plugin directory
refuses a plugin that tells it to. The install page
also owns the current release and the list of
supported platforms, so the skill does not hold a
second copy that goes stale.

### What to do

Run the version check first:

```bash
infrahub-collect version
```

or `infrahub-collect --help` if `version` isn't
available in an older build.

If the command is not found:

1. Tell the user that `infrahub-collect` is not
   installed.
2. Link the install page,
   <https://docs.infrahub.app/backup/collect/install>,
   and ask them to install it for their platform.
3. Stop until they say it is installed, then run
   `infrahub-collect version` again and continue
   with environment detection.

When writing a plan, include the pause explicitly.
Ask the user to tell you once they have installed
the tool. Put the post-installation version recheck
and all later commands under a heading such as
"After you confirm installation". A local version
check alone cannot tell you that the user is ready
to continue.

**Airgapped environments.** If the user's network
cannot reach the install page's downloads, they need
to obtain the binary through their own channel
(internal mirror, artifact repository, manual
transfer) before continuing. Don't fall back to
hand-rolling the collection with `docker`/`kubectl`
commands instead.

### Compliant

```text
$ infrahub-collect version
infrahub-collect version 0.3.1
```

or, when missing:

```text
$ infrahub-collect version
command not found: infrahub-collect
```

> `infrahub-collect` is not installed. Install it
> for your platform from
> [the install page](https://docs.infrahub.app/backup/collect/install),
> then tell me and I will check it again.

### Non-compliant

```text
$ infrahub-collect version
command not found: infrahub-collect
```

> `infrahub-collect` is missing, so I will download
> the Linux x86_64 build, make it executable, and
> run it.

Downloading the binary and running it, instead of
sending the user to the install page.

### Common mistakes

- Assuming the binary exists (or assuming it's
  missing) without running `infrahub-collect
  version` first.
- Downloading the binary, running `chmod +x` on it,
  or writing out its download URL, instead of
  linking the install page.
- Treating a missing binary as a dead end and
  hand-rolling `docker`/`kubectl` collection instead
  of asking the user to install it.

Reference: [Install infrahub-collect](https://docs.infrahub.app/backup/collect/install)
