---
title: Server Connectivity Check
impact: HIGH
tags: connectivity, infrahubctl, server, info, offline, online
---

## Server Connectivity Check

Impact: HIGH

Most `infrahubctl` commands talk to a live server, so
running `infrahubctl info` first turns "is the server
reachable?" into a one-line yes/no instead of a
confusing failure ten steps into a workflow.

### Why it matters

`schema check`, `object load`, `generator`,
`transform`, and `render` all fail differently when
the server is down or misconfigured — sometimes with
a clean `ConnectionRefusedError`, sometimes with a
401 that looks like a permission bug, sometimes with
a hang. Each surfaces deep inside the command's
output, after partial work may have already been
attempted. A 2-second `infrahubctl info` up front
gives a clean diagnosis (SDK loaded, address
reachable) before any state-changing command runs,
which keeps recovery cheap.

**It does not confirm a token is present.** See
"What `info` does not tell you" below before treating
a green tick as clearance to write.

### Symptoms

- `ConnectionRefusedError` or `ConnectionError` when
  running `infrahubctl` commands
- Timeouts or hanging commands with no output
- `HTTPError 401 Unauthorized` or `403 Forbidden`
  responses
- Vague "failed to connect" messages during schema
  check, load, or transform execution

### Cause

The Infrahub server is not running, not reachable at
the configured address, or authentication credentials
are missing/invalid.

### Command Classification

| Command | Server | Notes |
| ------- | :----: | ----- |
| `infrahubctl info` | Yes | Connectivity test -- run first |
| `infrahubctl schema check` | Yes | Validates against server schema |
| `infrahubctl schema load` | Yes | Loads schema into server |
| `infrahubctl check` | Yes | Executes checks that query data |
| `infrahubctl transform` | Yes | Runs Python transforms |
| `infrahubctl render` | Yes | Renders Jinja2 transforms |
| `infrahubctl generator` | Yes | Runs generators |
| `infrahubctl object load` | Yes | Loads data objects |
| YAML linting / validation | No | Local file syntax checking |
| Python syntax check | No | `python -m py_compile file.py` |
| File structure review | No | Verify files exist at paths |

### Fix

#### Step 0: Detect the Python environment

`infrahubctl` runs inside the project's Python
environment — get the right prefix before issuing
any commands. See
[connectivity-python-environment.md](connectivity-python-environment.md)
for the full detection rule.

Quick reference -- use the first that succeeds:

```bash
uv run infrahubctl info      # Try first if [tool.uv]
poetry run infrahubctl info   # Try if [tool.poetry]
infrahubctl info              # Try last (direct PATH)
```

Once determined, prefix every `infrahubctl` command
below the same way (e.g.,
`uv run infrahubctl schema check`).

#### Step 1: Verify connectivity

```bash
infrahubctl info
```

Expected output includes the address, the connection
status, and both versions:

```text
 Address:            http://localhost:8000
 Connection Status:  ✅
 Python Version:     3.12.x
 SDK Version:        x.y.z
 Infrahub Version:   x.y.z
 Deployment ID:      <id>
```

`Connection Status` is the signal to read: when it
fails, `Infrahub Version` and `Deployment ID` come back
`N/A` while `SDK Version` still reports, since that one
needs no server.

#### What `info` does not tell you

`info` fetches server information anonymously, then
looks up the user **only if a token or username is
configured**. With neither set, the lookup is skipped
and the status is reported green regardless. So the
three outcomes are not symmetric:

| Token | `Connection Status` | `User:` line |
| ----- | ------------------- | ------------ |
| Valid | Green tick | Present |
| Invalid | Red cross, `Invalid token` | Absent |
| **Absent** | **Green tick**, full version readout | **Absent** |

The absent case is the dangerous one, because the
pre-flight passes on exactly the misconfiguration it
exists to catch. The only signal is that the `User:`
line is missing, and a missing line is not a warning.

Reads are served anonymously, so **a green result does
not prove write authorisation.** Every read succeeds
and every write fails, which reads as an intermittent
server problem rather than a configuration problem.

#### Step 2: Probe a write before you write

Listing branches is a read, so it proves nothing about
write access. Create and delete a throwaway branch
instead:

```bash
infrahubctl branch create preflight-probe-a1 --description "write probe" \
  && infrahubctl branch delete preflight-probe-a1
```

Two things about the name. It has to be **fixed within
the run**, not `$$` or any other per-shell value: the
delete has to name the branch the create made, and each
command may run in its own shell. And it has to be
**different between runs**: pick a fresh suffix each
time you write the pair. A name reused across runs
fails the create on branch-already-exists if an earlier
run died between the create and the delete, and two
agents or two CI jobs probing at once will delete each
other's branch.

Chain the two with `&&` so a failed create does not
leave a delete swinging at a branch that was never
created.

If the create fails on authentication, stop there and
fix credentials. If it fails on the branch already
existing, that is a name collision, not a credentials
problem: pick a fresh suffix and retry. Do **not**
delete the branch that is in the way. You cannot tell a
leftover from another agent's live probe by looking at
it, and deleting the live one takes that run's write
probe out from under it — the same mistake this rule
warns about two paragraphs up. Delete only a branch this
run's own create succeeded on.

#### The failure often surfaces one command later

An unauthenticated write fails, and the *next* command
fails on the consequence. Documentation that says to
run a branch create followed by an object load
produces this pair:

```text
Authentication failure: Authentication is required to perform this operation
infrahub_sdk.exceptions.BranchNotFoundError: The requested branch was not found on the server
```

The branch error is true and is a consequence, not a
cause. A reader who scans to the bottom of the output
goes looking at branches. When a command fails, read
the *first* error in the run, not the last.

#### Step 3: Check environment variables

```bash
# Server address (defaults to localhost:8000)
echo "$INFRAHUB_ADDRESS"

# API token: report whether it is set, never what it is
if [ -n "${INFRAHUB_API_TOKEN:-}" ]; then
  echo "INFRAHUB_API_TOKEN is set"
else
  echo "INFRAHUB_API_TOKEN is NOT set"
fi
```

Never `echo` the token itself, and check the expansion
you reach for actually holds to that. `${VAR:-fallback}`
prints the *value* whenever the variable is populated,
so pairing it with `${VAR:+…}` prints the token on
exactly the runs where the token exists. Both branches
above print a fixed string and neither can expand to the
value. The value otherwise lands in the terminal, the
shell history and, when this check gets automated, the
CI job log, which is retained.

Set them if missing. The user sets the token, not the
agent: never write a token value into a command, a
file or a reply, and never ask for it in the
conversation. Do not put a placeholder such as `<your new token>`
in a command either. If the user replaces it before running
the command, the shell can save the token in its history.

A variable the user exports in another
terminal does not reach the commands the agent runs,
so give the user one of these choices:

- Set both variables in a shell, then start the agent
  session from that same shell. In bash or zsh,
  `read -rs` takes the token without showing it and
  without saving it in the history. If the pasted block
  includes commands after `read`, wrap it in braces so
  the shell parses those commands before prompting.
  Otherwise `read` can take the next command as the token.

  ```bash
  {
    export INFRAHUB_ADDRESS="http://localhost:8000"
    printf 'Infrahub API token: '
    read -rs INFRAHUB_API_TOKEN && export INFRAHUB_API_TOKEN
  }
  ```

- Save the token in a file that the agent never
  opens, and let each command read it. For example, use
  `INFRAHUB_API_TOKEN="$(cat ~/.infrahub-token)" infrahubctl info`.
  For curl, read the file directly in the header:
  `curl -H "X-INFRAHUB-KEY: $(cat ~/.infrahub-token)" "$INFRAHUB_ADDRESS/api/schema"`.
  The shell expands the header before applying a variable
  assignment on the same command.

- For a CI job, keep the token in the secret store of
  the CI system.

- Run the commands themselves in their own terminal.

When the token is already exported, use
`curl -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" ...`.
A token the user pastes into the conversation is
stored in the transcript. Do not repeat it in a
command or a reply. Tell the user to create a new
token in the Infrahub UI, delete the pasted one, and
set the new one in one of the ways above.

#### Step 4: Troubleshoot connection failures

1. **Is the server running?** Check with `docker ps`
   or the relevant process manager
2. **Is the address correct?** Verify
   `INFRAHUB_ADDRESS` matches the actual server URL
3. **Is the token valid?** Regenerate the API token
   from the Infrahub UI if needed
4. **Is the network reachable?** In a browser on the
   same machine, open the server address that
   `INFRAHUB_ADDRESS` holds, followed by `/api/health`,
   for example `http://localhost:8000/api/health`. If the
   page loads but `infrahubctl info` fails, check the SDK
   configuration, the Python environment, and any proxy,
   DNS or TLS settings that apply to the command line but
   not to the browser

### Prevention

- Run `infrahubctl info` as the first step of any
  server-dependent workflow — it's the cheapest
  signal that the rest of the run has a chance of
  succeeding. It is not the last step: a green `info`
  with no token set is indistinguishable from a green
  `info` with a valid one, so before anything that
  writes, run the branch create/delete probe from
  Step 2 as well

- For offline work (no server available), limit to
  local validation:
  - YAML linting and structure checks
  - Python syntax verification (`python -m py_compile`)
  - File and directory structure review against
    `.infrahub.yml`
  - Schema YAML format checks (correct keys, naming
    conventions)

- Set `INFRAHUB_ADDRESS` and `INFRAHUB_API_TOKEN` in
  your shell profile for consistent config, and
  confirm both are actually exported before a write:

  ```bash
  : "${INFRAHUB_ADDRESS:?not set}" "${INFRAHUB_API_TOKEN:?not set}"
  ```

  `:` is the no-op command, so the `:?` expansions abort
  with a named error if either variable is unset and
  print nothing if both are set. Do not `echo` that same
  line: it would put the token in the log of every run.

  The SDK reads both from the environment by the same
  mechanism, and reads neither from a `.env` file on
  its own. A `.env` file only reaches `infrahubctl` if
  something loads it (docker compose, direnv, a task
  runner), so a value sitting in `.env` is not
  necessarily a value in your shell. This is the usual
  reason a project has a working address and a missing
  token: the compose stack reads the file, your shell
  does not.

- Wrap state-changing commands in a task runner that
  supplies credentials explicitly rather than relying
  on ambient configuration.
