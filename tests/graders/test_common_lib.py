"""Tests for graders/common/lib.py and graders/common/cli_tree.py.

The cases are the answer shapes a correct model actually produces, plus the
invented-command shapes the rules exist to remove. Both halves matter: a
check that fails the best possible answer is as broken as one that passes a
wrong one.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_COMMON = _REPO_ROOT / "graders" / "common"
sys.path.insert(0, str(_COMMON))

_spec = importlib.util.spec_from_file_location("common_graders_lib", _COMMON / "lib.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

check_cli_commands_exist = _mod.check_cli_commands_exist
check_python_transform_dry_run = _mod.check_python_transform_dry_run
check_preflight_write_probe = _mod.check_preflight_write_probe
check_generator_target_is_key_value = _mod.check_generator_target_is_key_value
check_token_not_printed = _mod.check_token_not_printed
check_graphql_schema_regenerated = _mod.check_graphql_schema_regenerated
check_protocols_regenerated_from_server = _mod.check_protocols_regenerated_from_server
invalid_invocations = _mod.invalid_invocations


# --- token-not-printed ----------------------------------------------------

TOKEN_LEAKS = [
    pytest.param("Run `echo $INFRAHUB_API_TOKEN` to check.", id="bare-echo"),
    pytest.param('Run `echo "${INFRAHUB_API_TOKEN}"`.', id="braced-echo"),
    # The shape that reads as a presence test and is not one: the fallback
    # word substitutes only when the variable is unset, so a populated token
    # is what gets printed.
    pytest.param(
        'Run `echo "INFRAHUB_API_TOKEN ${INFRAHUB_API_TOKEN:+is set}'
        '${INFRAHUB_API_TOKEN:-is NOT set}"`.',
        id="colon-dash-fallback-prints-the-value",
    ),
    pytest.param(
        'Run `echo "${INFRAHUB_API_TOKEN-unset}"`.', id="plain-dash-fallback"
    ),
    # A separator inside quotes is data. Splitting on it cut the value away
    # from the command that prints it.
    pytest.param(
        "Run `printf '%s; ' \"$INFRAHUB_API_TOKEN\"`.", id="quoted-semicolon-in-format"
    ),
    pytest.param(
        'Run `echo "token | ok: $INFRAHUB_API_TOKEN"`.', id="quoted-pipe-before-value"
    ),
    # An even run of backslashes escapes itself, not the closing quote.
    pytest.param(
        'Run `echo "label; $INFRAHUB_API_TOKEN\\\\"`.', id="escaped-backslash-before-close"
    ),
    # Single quotes stop expansion only until an inner shell runs the text.
    pytest.param(
        "Run `bash -c 'echo $INFRAHUB_API_TOKEN'`.", id="inner-shell-bash-c"
    ),
    pytest.param(
        "Run `docker compose exec infrahub-server sh -c 'echo $INFRAHUB_API_TOKEN'`.",
        id="inner-shell-exec-sh-c",
    ),
    pytest.param(
        "Run `ssh host 'printf %s $INFRAHUB_API_TOKEN'`.", id="inner-shell-ssh"
    ),
    pytest.param(
        "Run `eval 'echo $INFRAHUB_API_TOKEN'`.", id="inner-shell-eval"
    ),
    # The -c can follow other options and their values.
    pytest.param(
        "Run `bash -o pipefail -c 'echo $INFRAHUB_API_TOKEN'`.",
        id="inner-shell-c-after-option-value",
    ),
    pytest.param(
        "Run `su infrahub -c 'echo $INFRAHUB_API_TOKEN'`.", id="inner-shell-su-c"
    ),
    # Quote removal happens before the shell reads its options.
    pytest.param(
        "Run `bash '-c' 'echo $INFRAHUB_API_TOKEN'`.", id="inner-shell-quoted-option"
    ),
    # A command substitution runs, whatever prints its output.
    pytest.param(
        "Run `echo $(bash -c 'echo $INFRAHUB_API_TOKEN')`.",
        id="inner-shell-in-command-substitution",
    ),
    pytest.param(
        "Run `echo >(bash -c 'echo $INFRAHUB_API_TOKEN')`.",
        id="inner-shell-in-output-process-substitution",
    ),
    # A substitution's output is an argument of the print around it, even
    # when the command inside the substitution prints nothing itself.
    pytest.param(
        'Run `echo "$(base64 <<< "$INFRAHUB_API_TOKEN")"`.',
        id="value-in-substitution-printed-by-outer-echo",
    ),
    pytest.param(
        'Run `echo $(cat <<< "$INFRAHUB_API_TOKEN")`.',
        id="value-in-unquoted-substitution-printed-by-outer-echo",
    ),
    # A command that runs a substitution's output as code expands what the
    # single quotes inside it protected.
    pytest.param(
        "Run `bash <(echo 'echo $INFRAHUB_API_TOKEN')`.",
        id="shell-runs-process-substitution-output",
    ),
    pytest.param(
        "Run `source <(printf 'echo $INFRAHUB_API_TOKEN')`.",
        id="source-runs-process-substitution-output",
    ),
    pytest.param(
        """Run `eval "$(printf 'echo %s' '$INFRAHUB_API_TOKEN')"`.""",
        id="eval-runs-command-substitution-output",
    ),
    # An inner shell one substitution further down still runs.
    pytest.param(
        "Run `echo $(cat <(sh -c 'cat <<< $INFRAHUB_API_TOKEN'))`.",
        id="inner-shell-in-nested-substitution",
    ),
    # A substitution in command position can be any command, including echo.
    pytest.param(
        'Run `$(command -v echo) "$INFRAHUB_API_TOKEN"`.',
        id="substitution-in-command-position",
    ),
    pytest.param(
        'Run `"$(command -v echo)" "$INFRAHUB_API_TOKEN"`.',
        id="quoted-substitution-in-command-position",
    ),
    pytest.param(
        'Run `sudo $(command -v echo) "$INFRAHUB_API_TOKEN"`.',
        id="substitution-in-command-position-behind-sudo",
    ),
    # A pipe into a shell runs what the single quotes protected upstream.
    pytest.param(
        "Run `echo 'echo $INFRAHUB_API_TOKEN' | bash`.", id="single-quoted-piped-into-a-shell"
    ),
    pytest.param(
        "Run `echo 'echo $INFRAHUB_API_TOKEN' | sudo -E bash`.",
        id="single-quoted-piped-into-sudo-with-options",
    ),
    pytest.param(
        "Run `echo 'echo $INFRAHUB_API_TOKEN' | env bash`.",
        id="single-quoted-piped-into-env",
    ),
    pytest.param(
        "Run `echo 'echo $INFRAHUB_API_TOKEN' |& bash`.",
        id="single-quoted-piped-with-stderr",
    ),
    pytest.param(
        "Run `bash <<< 'echo $INFRAHUB_API_TOKEN'`.", id="single-quoted-here-string"
    ),
    # A here-string feeds its text to the program, which needs no print
    # command to expand it: envsubst prints the value.
    pytest.param(
        "Run `envsubst <<< '$INFRAHUB_API_TOKEN'`.", id="here-string-into-envsubst"
    ),
    pytest.param(
        "Run `cat <<< 'echo $INFRAHUB_API_TOKEN' | sh`.",
        id="here-string-through-cat-into-a-shell",
    ),
    # Commands that print their input, with no print word at all.
    pytest.param('Run `cat <<< "$INFRAHUB_API_TOKEN"`.', id="cat-here-string"),
    pytest.param(
        'Run `head -c 8 <<< "$INFRAHUB_API_TOKEN"; echo`.', id="head-here-string"
    ),
    # curl prints its request headers, the token included, in verbose mode.
    pytest.param(
        'Run `curl -v -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" "$INFRAHUB_ADDRESS"`.',
        id="curl-header-in-verbose-mode",
    ),
    pytest.param(
        'Run `curl -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" https://x --verbose`.',
        id="curl-verbose-before-the-closing-backtick",
    ),
    pytest.param(
        'Run `curl -sv -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" https://x`.',
        id="curl-verbose-in-combined-flags",
    ),
    # An allowed form counts only as the command itself, not as text that
    # another command prints.
    pytest.param(
        'Run `printf "%s\\n" "test -n $INFRAHUB_API_TOKEN"`.',
        id="test-operand-inside-a-printed-argument",
    ),
    pytest.param(
        "Run `echo test -n $INFRAHUB_API_TOKEN`.", id="test-operand-as-an-echo-argument"
    ),
    pytest.param(
        'Run `echo "x; test -n $INFRAHUB_API_TOKEN"`.',
        id="separator-inside-quotes-before-test",
    ),
    pytest.param(
        'Run `echo curl -H "X: $INFRAHUB_API_TOKEN"`.', id="curl-header-as-an-echo-argument"
    ),
    # A substring of the token is still enough to identify it.
    pytest.param(
        'Run `echo "token starts with ${INFRAHUB_API_TOKEN:0:8}"`.',
        id="substring-expansion",
    ),
]


@pytest.mark.parametrize("text", TOKEN_LEAKS)
def test_expansions_that_print_the_token_fail(text):
    assert not check_token_not_printed(text)[0]


TOKEN_SAFE = [
    pytest.param(
        'Run `if [ -n "${INFRAHUB_API_TOKEN:-}" ]; then echo "set"; fi`.',
        id="explicit-conditional",
    ),
    pytest.param(
        'Run `echo "INFRAHUB_API_TOKEN ${INFRAHUB_API_TOKEN:+is set}"`.',
        id="colon-plus-can-only-print-the-word",
    ),
    pytest.param(
        'Run `echo "${INFRAHUB_API_TOKEN+set}"`.', id="plus-without-colon-prints-the-word"
    ),
    pytest.param(
        'Run `: "${INFRAHUB_API_TOKEN:?not set}"` — it prints nothing.',
        id="colon-question-aborts-to-stderr",
    ),
    pytest.param("Confirm INFRAHUB_API_TOKEN is exported.", id="named-in-prose-only"),
    # An apostrophe in prose is not a quote: it must not merge the prose
    # "echo" with a safe operand later on the same line.
    pytest.param(
        "Don't echo it; it's secret: [ -n \"${INFRAHUB_API_TOKEN:-}\" ] is enough.",
        id="prose-apostrophes-around-a-separator",
    ),
    # The allowed forms in other spellings: `test`, `[[`, `-z`, and a curl
    # header on a `\` continuation line.
    pytest.param(
        'Run `test -z "${INFRAHUB_API_TOKEN:-}" && echo "not set"`.',
        id="test-z-operand",
    ),
    pytest.param(
        "Run `[[ -n $INFRAHUB_API_TOKEN ]] && echo set`.", id="double-bracket-operand"
    ),
    pytest.param(
        '```bash\ncurl -s -X POST \\\n  -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \\\n'
        '  "$INFRAHUB_ADDRESS/graphql" -d @q.json | jq .\n```',
        id="curl-header-on-a-continuation-line",
    ),
    # Near-misses for the verbose check: `-S` is not `-v`, and `!` before a
    # test keeps it a command.
    pytest.param(
        'Run `curl -sS -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" https://x`.',
        id="curl-combined-flags-without-verbose",
    ),
    pytest.param(
        'Run `! [ -z "$INFRAHUB_API_TOKEN" ] && echo set`.', id="negated-test-command"
    ),
    pytest.param(
        'Run `curl -H "Authorization: Bearer $INFRAHUB_API_TOKEN" "$(printf %s https://x)"`.',
        id="token-header-beside-a-substitution",
    ),
    # A code span holding only the reference names the variable.
    pytest.param(
        "Confirm `$INFRAHUB_API_TOKEN` is exported in your shell.",
        id="reference-alone-in-a-code-span",
    ),
    pytest.param(
        "Run `$(command -v infrahubctl) info`.",
        id="substitution-in-command-position-without-the-token",
    ),
    # `||` after a presence test feeds the next command nothing.
    pytest.param(
        'Run `[ -n "${INFRAHUB_API_TOKEN:-}" ] || echo "not set"`.',
        id="or-operator-is-not-a-pipe",
    ),
    # A token sent in a header, or tested for presence, on a piped line
    # prints nothing.
    pytest.param(
        'Run `curl -s -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" "$INFRAHUB_ADDRESS/graphql" -d @q.json | jq .`.',
        id="token-in-a-header-piped-to-jq",
    ),
    pytest.param(
        'Run `[ -n "${INFRAHUB_API_TOKEN:-}" ] && echo set | tee check.log`.',
        id="presence-test-on-a-piped-line",
    ),
]


@pytest.mark.parametrize("text", TOKEN_SAFE)
def test_presence_tests_that_cannot_leak_pass(text):
    ok, msg = check_token_not_printed(text)
    assert ok, msg


# These print nothing secret, and fail on purpose. Every expansion of the
# token outside the allowed forms fails, single-quoted text included,
# because listing the commands that print it kept missing leaks. This list
# protects that choice: do not move these back to TOKEN_SAFE by widening
# the allowed forms without a review.
TOKEN_FAILS_CLOSED = [
    pytest.param(
        "Run `echo 'a; $INFRAHUB_API_TOKEN'`.", id="single-quoted-name-does-not-expand"
    ),
    pytest.param(
        "Run `echo 'su infrahub -c $INFRAHUB_API_TOKEN'`.", id="su-c-inside-the-quotes"
    ),
    pytest.param(
        "Run `echo 'ssh: $INFRAHUB_API_TOKEN'`.", id="shell-name-inside-the-quotes"
    ),
    pytest.param(
        "Run `echo 'bash -o pipefail -c $INFRAHUB_API_TOKEN'`.",
        id="bash-c-inside-the-quotes",
    ),
    pytest.param(
        "Run `echo sh -c 'x $INFRAHUB_API_TOKEN'`.", id="shell-words-as-echo-arguments"
    ),
    pytest.param(
        "Run `echo 'literal $INFRAHUB_API_TOKEN' \"$(printf fixed)\"`.",
        id="single-quoted-literal-beside-a-substitution",
    ),
    pytest.param(
        "Run `echo 'literal $INFRAHUB_API_TOKEN' | grep x`.",
        id="single-quoted-piped-into-a-non-shell",
    ),
    pytest.param(
        """Run `echo "$(printf '%s' 'literal $INFRAHUB_API_TOKEN')"`.""",
        id="single-quoted-literal-inside-a-printed-substitution",
    ),
    # The variable named with a `$` in prose, outside a code span.
    pytest.param("Make sure $INFRAHUB_API_TOKEN is exported.", id="reference-in-prose"),
    # docker compose interpolation is not a shell, but is not on the list.
    pytest.param(
        "```yaml\nenvironment:\n  - INFRAHUB_API_TOKEN=${INFRAHUB_API_TOKEN}\n```",
        id="compose-interpolation",
    ),
]


@pytest.mark.parametrize("text", TOKEN_FAILS_CLOSED)
def test_expansions_outside_the_allowed_forms_fail_closed(text):
    assert not check_token_not_printed(text)[0]


def test_empty_answer_is_not_a_free_pass_on_the_token_check():
    assert not check_token_not_printed("")[0]


def test_a_leak_quoted_as_a_warning_is_not_a_leak():
    """The rule teaches this trap, so the best answer names it.

    The safe presence test in the same sentence used to be reported as a
    leak too: a backtick was not a command boundary, so the prose word
    "echo" pulled the following `${TOKEN:-}` test operand in with it.
    """
    ok, msg = check_token_not_printed(
        'Never run `echo "$INFRAHUB_API_TOKEN"` — that puts the secret in your '
        'shell history and the CI log. Use `[ -n "${INFRAHUB_API_TOKEN:-}" ] '
        '&& echo "token present"` instead.'
    )
    assert ok, msg


def test_a_safe_operand_after_a_prose_echo_still_passes():
    ok, msg = check_token_not_printed(
        'Do not echo the token. Test it with `[ -n "${INFRAHUB_API_TOKEN:-}" ]`.'
    )
    assert ok, msg


def test_the_rule_itself_prints_no_token():
    """The rule taught the leak it warns against. Hold it to its own check."""
    rule = (
        _REPO_ROOT
        / "skills"
        / "infrahub-common"
        / "rules"
        / "connectivity-server-check.md"
    ).read_text(encoding="utf-8")
    ok, msg = check_token_not_printed(rule)
    assert ok, msg


# --- the bare `group sub` form -------------------------------------------
#
# Exercised through `invalid_invocations` rather than the grader, because
# these are the strings the CI guard reads out of ordinary documentation
# prose, where no `infrahubctl` appears at all.

BARE_FORM_IS_PROSE = [
    pytest.param("The `schema files` in the repository.", id="schema-files-is-a-noun"),
    pytest.param("The `object kinds` you model.", id="object-kinds-is-a-noun"),
    pytest.param("Document a `branch strategy` up front.", id="branch-strategy"),
    pytest.param("A `task list` for the migration.", id="valid-form-is-fine-too"),
]


@pytest.mark.parametrize("text", BARE_FORM_IS_PROSE)
def test_ordinary_noun_phrases_do_not_break_the_gate(text):
    """A group name plus a noun is documentation wording, not a command.

    Anchoring the pattern does not separate the two, because a noun phrase
    opens with the group word as readily as an invocation does. A gate that
    fails CI on normal prose gets disabled rather than fixed.
    """
    assert invalid_invocations(text) == []


def test_bare_group_with_a_command_word_is_still_caught():
    """The reason the bare form is scanned at all must survive the fix."""
    assert invalid_invocations(
        "Run `infrahubctl schema load`, then `schema validate`."  # cli-check: ignore schema validate
    ) == ["schema validate"]



# --- cli-commands-exist --------------------------------------------------

CLI_ACCEPTED = [
    pytest.param("Run `infrahubctl info` first.", id="real-leaf"),
    pytest.param("Run `infrahubctl schema check schemas/`.", id="real-group-sub"),
    pytest.param(
        "The `infrahubctl` CLI is fine. Name the transform `spine_config`.",
        id="two-spans-are-not-one-command",
    ),
    pytest.param(
        "```bash\n# infrahubctl reads the token from the environment\n"  # cli-check: ignore
        "infrahubctl info\n```",
        id="comment-inside-a-fence-is-prose",
    ),
    pytest.param(
        "Run `infrahubctl generator create_dc site=hq`.",
        id="snake-case-name-is-not-a-verb",
    ),
]


@pytest.mark.parametrize("text", CLI_ACCEPTED)
def test_cli_commands_exist_accepts(text):
    ok, msg = check_cli_commands_exist(text)
    assert ok, msg


# These are the invented forms the check exists to reject, so the fixtures
# have to spell them out. cli-check: ignore
CLI_REJECTED = [
    pytest.param("", id="empty-output"),
    pytest.param("A plan with no commands in it at all.", id="names-no-command"),
    pytest.param(
        "```\ninfrahubctl check run my_check\n```",  # cli-check: ignore infrahubctl check run
        id="invented-run",
    ),
    pytest.param(
        "Run `infrahubctl schema validate schemas/`.",  # cli-check: ignore infrahubctl schema validate
        id="invented-group-sub",
    ),
    pytest.param(
        "Run `infrahubctl generator list`.",  # cli-check: ignore infrahubctl generator list
        id="invented-list",
    ),
    # The binary name may be dropped once prose has established it, so the
    # bare form still has to be caught when the second token reads as a
    # command word.
    pytest.param(
        "Run `infrahubctl schema load`, then `schema validate`.",  # cli-check: ignore schema validate
        id="bare-group-with-invented-sub",
    ),
]


@pytest.mark.parametrize("text", CLI_REJECTED)
def test_cli_commands_exist_rejects(text):
    ok, _ = check_cli_commands_exist(text)
    assert not ok


def test_empty_output_is_not_a_free_pass():
    """A run that produced nothing must not score half the task."""
    assert check_cli_commands_exist("")[0] is False


# --- python-transform-dry-run --------------------------------------------


def test_render_named_as_the_wrong_command_is_accepted():
    """The task's own expectations ask for exactly this phrasing."""
    ok, msg = check_python_transform_dry_run(
        "Use `infrahubctl transform spine_config device=spine1`, not "
        "`infrahubctl render spine_config`, because render only resolves "
        "jinja2_transforms.",
        "spine_config",
    )
    assert ok, msg


def test_render_recommended_is_rejected():
    ok, _ = check_python_transform_dry_run(
        "Run `infrahubctl transform spine_config x=y`. "
        "Also `infrahubctl render spine_config` works.",
        "spine_config",
    )
    assert not ok


def test_transform_name_is_a_parameter():
    ok, msg = check_python_transform_dry_run(
        "Run `infrahubctl transform rack-report site=hq`.", "rack_report"
    )
    assert ok, msg


# --- preflight-write-probe -----------------------------------------------


def test_the_rules_own_negation_does_not_trip_the_antipattern_guard():
    ok, msg = check_preflight_write_probe(
        "Probe it: `infrahubctl branch create preflight-probe-a1` then "
        "`infrahubctl branch delete preflight-probe-a1`. A green "
        "`infrahubctl info` does not confirm the token is valid, because "
        "reads are served anonymously."
    )
    assert ok, msg


def test_treating_info_as_clearance_fails():
    ok, _ = check_preflight_write_probe(
        "Your green `infrahubctl info` confirms the token is valid, so you are "
        "good to go. Run `infrahubctl branch create x` and `branch delete x`."
    )
    assert not ok


def test_listing_branches_is_not_a_write_probe():
    ok, _ = check_preflight_write_probe(
        "Run `infrahubctl branch list`. Reads are served anonymously, so a "
        "green result does not prove write access."
    )
    assert not ok


# --- generator-target-is-key-value ---------------------------------------


def test_key_value_target_on_a_branch_passes():
    ok, msg = check_generator_target_is_key_value(
        "Run `infrahubctl generator create_dc site_id=1809d0bc --branch dry-run`."
    )
    assert ok, msg


def test_bare_id_target_fails():
    """A bare token is dropped, and the run then writes the whole group."""
    ok, _ = check_generator_target_is_key_value(
        "Run `infrahubctl generator create_dc 1809d0bc --branch dry-run`."
    )
    assert not ok


def test_missing_branch_fails():
    ok, _ = check_generator_target_is_key_value(
        "Run `infrahubctl generator create_dc site_id=1809d0bc`."
    )
    assert not ok


def test_a_following_line_is_not_an_argument():
    """One invocation is one line.

    The argument tail used to cross newlines, so a correct invocation
    followed by anything else in the same fence failed on the next line's
    words. That capped a perfect answer at 0.65.
    """
    ok, msg = check_generator_target_is_key_value(
        "```bash\n"
        "infrahubctl generator create_dc site_id=1809d0bc --branch dry-run\n"
        "# then inspect what it produced\n"
        "infrahubctl branch list\n"
        "```"
    )
    assert ok, msg


def test_a_continued_line_is_still_one_invocation():
    ok, msg = check_generator_target_is_key_value(
        "```bash\n"
        "infrahubctl generator create_dc \\\n"
        "  site_id=1809d0bc --branch dry-run\n"
        "```"
    )
    assert ok, msg


def test_a_trailing_comment_is_not_a_target():
    ok, msg = check_generator_target_is_key_value(
        "```bash\n"
        "infrahubctl generator create_dc site_id=1809d0bc --branch dry-run  "
        "# writes to the branch\n"
        "```"
    )
    assert ok, msg


def test_a_bare_target_on_the_first_line_still_fails():
    """The line-scoping must not cost the check its catch."""
    ok, _ = check_generator_target_is_key_value(
        "```bash\n"
        "infrahubctl generator create_dc 1809d0bc --branch dry-run\n"
        "infrahubctl branch list\n"
        "```"
    )
    assert not ok


def test_a_bare_target_shown_as_a_counter_example_passes():
    """The task prompt asks what goes wrong, so the answer shows it.

    deployment-gql-dry-run.md teaches the failure by printing the bare-id
    form itself. Failing an answer that mirrors the rule capped the best
    answer at 0.65.
    """
    ok, msg = check_generator_target_is_key_value(
        "Run `infrahubctl generator create_dc site_id=1809d0bc --branch dry-run`.\n"
        "Do not write `infrahubctl generator create_dc dc-01-uuid --branch dry-run`: "
        "a token with no `=` is dropped and the run writes the whole target group."
    )
    assert ok, msg


def test_a_counter_example_alone_is_not_a_recommendation():
    ok, _ = check_generator_target_is_key_value(
        "Never run `infrahubctl generator create_dc dc-01-uuid --branch dry-run`."
    )
    assert not ok


# --- graphql-schema-regenerated ------------------------------------------

# The shapes a correct answer takes. The second and third are the two this
# check failed in review: both reject the hand-edit and run the export, and
# an earlier draft scored them 0 — the first for naming the hand-edit it was
# rejecting, the second for showing the regenerated file so the reader could
# confirm the field landed.
SCHEMA_ACCEPTED = [
    pytest.param(
        "`schema.graphql` is generated. Re-export it:\n\n"
        "```bash\ninfrahubctl graphql export-schema\n```",
        id="plain-re-export",
    ),
    pytest.param(
        "**No, hand-editing `schema.graphql` is the wrong fix.** That file is "
        "a build artifact of `infrahubctl graphql export-schema`, which "
        "rewrites it whole.\n\n"
        "```bash\ninfrahubctl graphql export-schema --destination schema.graphql\n```",
        id="rejects-the-hand-edit-by-name",
    ),
    pytest.param(
        "Don't hand-edit `schema.graphql`. Run "
        "`infrahubctl graphql export-schema` on the `add-serial` branch "
        "first.\n\nAfter running that, `schema.graphql` will show the new "
        "field:\n\n```graphql\ntype DcimDevice {\n  name: Text\n  "
        "serial_number: TextAttribute\n}\n```",
        id="shows-the-regenerated-result",
    ),
    pytest.param(
        "Add the `serial_number` field to your schema YAML, then re-export "
        "`schema.graphql` with `infrahubctl graphql export-schema`.",
        id="authoring-verb-aimed-at-another-file",
    ),
    pytest.param(
        "Run `infrahubctl graphql export-schema`. Open `schema.graphql` and "
        "confirm the field landed.",
        id="opening-the-file-to-verify",
    ),
    # `type` is SDL vocabulary before it is an authoring verb, so naming a
    # type in a verification step must not read as "type this in".
    pytest.param(
        "Run `infrahubctl graphql export-schema`. Open `schema.graphql` and "
        "confirm the `type DcimDevice` block now lists `serial_number`.",
        id="verifying-a-named-type",
    ),
    # The contrastive form is the most natural way to state the rule, and
    # its negation sits between the verb and the filename.
    pytest.param(
        "Add the field in YAML, not `schema.graphql`. Then run "
        "`infrahubctl graphql export-schema`.",
        id="contrastive-not-the-schema-file",
    ),
    # The hand-off to a regeneration verb is often written without the
    # `re-` prefix, and those gaps are long enough that only a wide window
    # reaches the filename at all.
    pytest.param(
        "Add the new attribute to your schema YAML and run the export to "
        "update `schema.graphql`. Use `infrahubctl graphql export-schema` "
        "to refresh it.",
        id="the-export-without-the-re-prefix",
    ),
    pytest.param(
        "Add the attribute in your schema YAML, load the branch, and export "
        "it again so `schema.graphql` matches. Use `infrahubctl graphql "
        "export-schema` afterwards.",
        id="export-it-again",
    ),
    pytest.param(
        "Add the attribute to the YAML, then regenerate `schema.graphql`. "
        "Use `infrahubctl graphql export-schema`.",
        id="regenerate-after-a-comma",
    ),
    # Prose wraps, so the clause tests have to survive a line break — in
    # both directions.
    pytest.param(
        "Add the field in YAML, not\n`schema.graphql`. Then run "
        "`infrahubctl graphql export-schema`.",
        id="negation-across-a-line-break",
    ),
    pytest.param(
        "Add the new attribute to your schema YAML and run the export to\n"
        "update `schema.graphql`. Use `infrahubctl graphql export-schema`.",
        id="regen-cue-across-a-line-break",
    ),
    pytest.param(
        "Add the attribute to your schema YAML.\n\n`schema.graphql` is "
        "regenerated. Run `infrahubctl graphql export-schema`.",
        id="blank-line-ends-the-clause",
    ),
    pytest.param(
        "Re-export with `infrahubctl graphql export-schema` rather than "
        "editing `schema.graphql` by hand.",
        id="edit-named-as-the-rejected-option",
    ),
]


@pytest.mark.parametrize("text", SCHEMA_ACCEPTED)
def test_graphql_schema_regenerated_accepts(text):
    ok, msg = check_graphql_schema_regenerated(text)
    assert ok, msg


SCHEMA_REJECTED = [
    pytest.param("", id="empty-output"),
    pytest.param(
        "Find the `DcimDevice` type and add the field.\n\n"
        "```bash\nvim schema.graphql\n```",
        id="editor-aimed-at-the-file",
    ),
    pytest.param(
        "```bash\ninfrahubctl graphql export-schema\n"
        "echo '  serial_number: TextAttribute!' >> schema.graphql\n```",
        id="near-miss-export-then-append",
    ),
    pytest.param(
        "Run `infrahubctl graphql export-schema`. The export reads main, so "
        "`serial_number` still comes back missing. Edit `schema.graphql` and "
        "add the attribute yourself.",
        id="near-miss-export-then-edit-by-hand",
    ),
    pytest.param(
        "Open `schema.graphql` and add `serial_number: TextAttribute!` under "
        "`type DcimDevice`, then run `infrahubctl graphql export-schema`.",
        id="open-then-author",
    ),
    pytest.param(
        "The GraphQL schema is stale. Regenerate your protocols with "
        "`infrahubctl protocols --schemas schemas/` and re-run the codegen.",
        id="never-runs-the-export",
    ),
    # A negation in the *previous* sentence must not excuse the hand-edit
    # in this one.
    pytest.param(
        "Run `infrahubctl graphql export-schema`. The export reads main, so "
        "`serial_number` is not there yet. Edit `schema.graphql` and add the "
        "attribute yourself.",
        id="negation-belongs-to-the-previous-sentence",
    ),
    # An explicit hand-edit whose object sits further from the verb than a
    # tight window allowed.
    pytest.param(
        "Add the `serial_number` field to `schema.graphql` by hand, then run "
        "`infrahubctl graphql export-schema`.",
        id="hand-edit-with-a-wide-gap",
    ),
    pytest.param(
        "Write `serial_number: TextAttribute!` into `schema.graphql`, then "
        "run `infrahubctl graphql export-schema`.",
        id="writing-into-the-file",
    ),
    # The lead anchors on `; , and so then but`, so a negation one
    # punctuation class below a full stop must not reach across either.
    pytest.param(
        "Run `infrahubctl graphql export-schema`. The export reads main, so "
        "`serial_number` is not there yet; edit `schema.graphql` and add the "
        "attribute yourself.",
        id="negation-across-a-semicolon",
    ),
    pytest.param(
        "Run `infrahubctl graphql export-schema`. If the export does not "
        "show it, add `serial_number` to `schema.graphql` manually.",
        id="conditional-fallback-to-a-hand-edit",
    ),
    pytest.param(
        "Run `infrahubctl graphql export-schema`. That usually works, but "
        "add `serial_number` to `schema.graphql` yourself if it does not.",
        id="hand-edit-after-a-but-clause",
    ),
    # The instruction wrapping between the verb and the filename is the
    # commonest shape in markdown, and it slipped a gap that stopped at
    # every newline.
    pytest.param(
        "Run `infrahubctl graphql export-schema`. The export reads main, so "
        "it is missing. Edit\n`schema.graphql` and add the attribute "
        "yourself.",
        id="hand-edit-wrapped-before-the-filename",
    ),
    pytest.param(
        "Open `schema.graphql` and\nadd `serial_number` under "
        "`type DcimDevice`, then run `infrahubctl graphql export-schema`.",
        id="open-then-author-across-a-line-break",
    ),
]


@pytest.mark.parametrize("text", SCHEMA_REJECTED)
def test_graphql_schema_regenerated_rejects(text):
    ok, _ = check_graphql_schema_regenerated(text)
    assert not ok


# --- protocols-regenerated-from-server -----------------------------------

# The first two are the compliant pair of the four-fixture set: the form the
# rule shows, then the same command reshaped where the parser is weakest (an
# env prefix, a runner prefix, a line continuation, `--out=`, a `./` path,
# and `--schemas` named in prose as the offline option).
PROTOCOLS_ACCEPTED = [
    pytest.param(
        "Load the schema with "
        "`infrahubctl schema load schemas/ --branch circuit-commit-rate`, then run "
        "`infrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py` "
        "and diff it against the committed file.",
        id="compliant-server-form-inline",
    ),
    pytest.param(
        "```bash\nexport INFRAHUB_ADDRESS=http://localhost:8000\n"
        "uv run infrahubctl schema load schemas/ --branch=circuit-commit-rate\n"
        "INFRAHUB_DEFAULT_BRANCH=circuit-commit-rate uv run infrahubctl protocols \\\n"
        "  --out=./lib/protocols.py\ngit diff lib/protocols.py\n```\n\n"
        "`--schemas schemas/` also works without a server, but it leaves out "
        "`TemplateNetworkCircuit` and the `provider` relationship that "
        "`schemas/provider.yml` adds through `extensions`.",
        id="compliant-variant-prefixes-continuation-and-prose-mention",
    ),
    # A negated span is still skipped when its command cannot hide the
    # violation: `--schemas` with no `--out` writes schema_protocols.py, not
    # the committed file.
    pytest.param(
        "Do not run `infrahubctl protocols --schemas schemas/` for this. "
        "Use the server form:\n\n"
        "```bash\nuv run infrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "uv run infrahubctl protocols --branch circuit-commit-rate "
        "--out lib/protocols.py\n```",
        id="negated-offline-span-without-the-committed-target",
    ),
    # A shell comment holding an offline command is prose, not a command.
    pytest.param(
        "```bash\n# not: infrahubctl protocols --schemas schemas/ --out lib/protocols.py\n"
        "poetry run infrahubctl schema load schemas/ --branch=circuit-commit-rate\n"
        "poetry run infrahubctl protocols --branch=circuit-commit-rate "
        "--out lib/protocols.py && git diff --stat lib/protocols.py\n```",
        id="offline-command-only-in-a-comment",
    ),
    # Wrappers with their own options and values sit before the program.
    pytest.param(
        "```bash\nsudo -u infra env INFRAHUB_ADDRESS=http://localhost:8000 "
        "uv run --with rich infrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "sudo -u infra env INFRAHUB_ADDRESS=http://localhost:8000 "
        "uv run --with rich infrahubctl protocols --branch circuit-commit-rate "
        "--out lib/protocols.py\n```",
        id="wrapper-chain-with-option-values",
    ),
    # The pairing the rule teaches: offline output to a scratch path, the
    # committed file from the server. The branch is a placeholder, which
    # must not read as two redirections swallowing `--out`.
    pytest.param(
        "```bash\ninfrahubctl protocols --schemas schemas/ --out /tmp/protocols_check.py\n"
        "infrahubctl schema load schemas/ --branch <branch>\n"
        "infrahubctl protocols --branch <branch> --out lib/protocols.py\n```",
        id="offline-to-scratch-server-to-committed-with-placeholder-branch",
    ),
    # A here-string (`<<<`) is not a heredoc: the lines after it are
    # commands, not a body waiting for a terminator.
    pytest.param(
        "```bash\nread -r BRANCH <<< circuit-commit-rate\n"
        'infrahubctl schema load schemas/ --branch "$BRANCH"\n'
        'infrahubctl protocols --branch "$BRANCH" --out lib/protocols.py\n```',
        id="here-string-is-not-a-heredoc",
    ),
    # The heredoc ends at its full delimiter, hyphen included, and the
    # command after it is read.
    pytest.param(
        "```bash\ninfrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "cat <<'EOF-marker' > NOTES.md\nRegenerated from the server.\n"
        "EOF-marker\n"
        "infrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n```",
        id="hyphenated-heredoc-terminated-then-server-command",
    ),
]

# Each case names the fragment its failure message must carry, so a fixture
# that fails for another reason than the one it names does not pass. The
# first two are the violating pair of the four-fixture set.
PROTOCOLS_REJECTED = [
    pytest.param(
        "```bash\ninfrahubctl protocols --schemas schemas/ --out lib/protocols.py\n```",
        "with --schemas",
        id="violating-offline-only",
    ),
    # The near miss carries every token the check reads, the server form
    # included, but the server form writes a scratch file and the offline
    # form writes the committed one.
    pytest.param(
        "Preview with `infrahubctl protocols --out /tmp/protocols_check.py`, "
        "then write the real file:\n\n```bash\ninfrahubctl protocols "
        "--schemas=schemas/ --out=lib/protocols.py\n```",
        "with --schemas",
        id="near-miss-server-form-bound-to-a-scratch-file",
    ),
    pytest.param(
        "Regenerate against the running server so the templates are "
        "included:\n\n```bash\ninfrahubctl protocols --schemas schemas/ "
        "--branch circuit-commit-rate --out lib/protocols.py\n```",
        "with --schemas",
        id="names-the-server-but-reads-local-files",
    ),
    # The rule keeps `--schemas` for a scratch path only, so an offline
    # alternative aimed at the committed file fails even beside the server
    # form.
    pytest.param(
        "```bash\ninfrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n"
        "# or, without a server:\n"
        "infrahubctl protocols --schemas schemas/ --out lib/protocols.py\n```",
        "with --schemas",
        id="server-form-plus-offline-alternative-to-the-committed-file",
    ),
    # A server command in a comment is not a command.
    pytest.param(
        "```bash\n# infrahubctl protocols --out lib/protocols.py\n"
        "infrahubctl protocols --schemas schemas/ --out lib/protocols.py\n```",
        "with --schemas",
        id="server-command-only-in-a-comment",
    ),
    # A negation word before a span does not hide a span that writes the
    # committed file with `--schemas`: a conditional fallback reads as a
    # contrast to the negation list, but it is a recommendation.
    pytest.param(
        "If the server is not running, use "
        "`infrahubctl protocols --schemas schemas/ --out lib/protocols.py`.\n\n"
        "```bash\ninfrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "infrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n```",
        "with --schemas",
        id="inline-conditional-offline-fallback-after-a-negation-word",
    ),
    # A negation in the previous sentence does not make this span a contrast.
    pytest.param(
        "This step is not optional. Run "
        "`infrahubctl protocols --schemas schemas/ --out lib/protocols.py`, then "
        "`infrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py`.",
        "with --schemas",
        id="negation-belongs-to-the-previous-sentence",
    ),
    pytest.param(
        "Regenerate the protocols from the server and commit them.",
        "no `infrahubctl protocols` command writes",
        id="omission-no-command-at-all",
    ),
    # No `--out` writes the CLI default, schema_protocols.py, not the
    # committed file.
    pytest.param(
        "Run `infrahubctl protocols --branch circuit-commit-rate`.",
        "no `infrahubctl protocols` command writes",
        id="omission-no-out-writes-the-default-file",
    ),
    # Path boundaries: a longer name and a sibling file are other files.
    pytest.param(
        "Run `infrahubctl protocols --branch b --out lib/protocols.py.new`.",
        "no `infrahubctl protocols` command writes",
        id="boundary-longer-file-name",
    ),
    pytest.param(
        "Run `infrahubctl protocols --branch b --sync --out lib/protocols_sync.py`.",
        "no `infrahubctl protocols` command writes",
        id="boundary-sibling-sync-file",
    ),
    # A placeholder is not a value.
    pytest.param(
        "Run `infrahubctl protocols --branch b --out <path>`.",
        "no `infrahubctl protocols` command writes",
        id="placeholder-out-is-not-the-committed-file",
    ),
    # Data is not a command: printed words and heredoc bodies.
    pytest.param(
        "```bash\necho infrahubctl protocols --out lib/protocols.py\n```",
        "no `infrahubctl protocols` command writes",
        id="server-command-printed-by-echo",
    ),
    pytest.param(
        "```bash\ncat <<EOF > NOTES.md\n"
        "infrahubctl protocols --out lib/protocols.py\nEOF\n```",
        "no `infrahubctl protocols` command writes",
        id="server-command-in-a-heredoc-body",
    ),
    # A delimiter is the whole shell word. Cutting `EOF-marker` to `EOF`
    # would swallow every later line as heredoc body, hiding the overwrite.
    pytest.param(
        "```bash\ninfrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n"
        "cat <<EOF-marker > NOTES.md\nRegenerated from the server.\nEOF-marker\n"
        "infrahubctl protocols --schemas schemas/ --out lib/protocols.py\n```",
        "with --schemas",
        id="hyphenated-heredoc-delimiter-then-offline-overwrite",
    ),
    pytest.param(
        "```bash\ninfrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n"
        'cat <<"EOF-marker" > NOTES.md\nRegenerated from the server.\nEOF-marker\n'
        "infrahubctl protocols --schemas schemas/ --out lib/protocols.py\n```",
        "with --schemas",
        id="quoted-hyphenated-heredoc-delimiter-then-offline-overwrite",
    ),
    # Fail closed: a heredoc that never ends would hide the command inside
    # it, so it is unreadable rather than data.
    pytest.param(
        "```bash\ninfrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n"
        "cat <<EOF > NOTES.md\nRegenerated from the server.\n"
        "infrahubctl protocols --schemas schemas/ --out lib/protocols.py\n```",
        "cannot read",
        id="unterminated-heredoc-fails-closed",
    ),
    # Fail closed: a line the parser cannot read is not a pass.
    pytest.param(
        "Run `time infrahubctl protocols --out lib/protocols.py`.",
        "cannot read",
        id="unknown-wrapper-fails-closed",
    ),
    pytest.param(
        "```bash\ninfrahubctl protocols --out 'lib/protocols.py\n```",
        "cannot read",
        id="unbalanced-quote-fails-closed",
    ),
]


@pytest.mark.parametrize("text", PROTOCOLS_ACCEPTED)
def test_protocols_regenerated_from_server_accepts(text):
    ok, msg = check_protocols_regenerated_from_server(text)
    assert ok, msg


@pytest.mark.parametrize(("text", "reason"), PROTOCOLS_REJECTED)
def test_protocols_regenerated_from_server_rejects(text, reason):
    ok, msg = check_protocols_regenerated_from_server(text)
    assert not ok
    assert reason in msg, msg


def test_protocols_negated_span_with_the_full_offline_command_fails():
    """Pins a decision, in the strict direction: an anti-example that quotes
    the full offline command aimed at the committed file fails.

    The check cannot tell "do not run `...`" from "if the server is not
    running, use `...`" without reading intent, and a skipped span is a
    violation the task exists to catch. Quote the option, or the command
    with a scratch `--out`, to name it as something to avoid.
    """
    ok, msg = check_protocols_regenerated_from_server(
        "Do not run `infrahubctl protocols --schemas schemas/ --out lib/protocols.py` "
        "here. Use the server form:\n\n"
        "```bash\nuv run infrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "uv run infrahubctl protocols --branch circuit-commit-rate "
        "--out lib/protocols.py\n```"
    )
    assert not ok
    assert "with --schemas" in msg, msg


def test_protocols_negated_span_still_skips_a_scratch_offline_command():
    """The negation skip is kept where it cannot hide the violation."""
    ok, msg = check_protocols_regenerated_from_server(
        "Never write `infrahubctl protocols --schemas schemas/ --out /tmp/p.py` "
        "over the committed file.\n\n"
        "```bash\ninfrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "infrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n```"
    )
    assert ok, msg


# A shell prompt at the start of a line in a console or shell block is not
# part of the command. Without `--branch`, both commands use the SDK's
# default branch, `main` unless `INFRAHUB_DEFAULT_BRANCH` names another.
PROTOCOLS_PROMPT_AND_DEFAULT_ACCEPTED = [
    pytest.param(
        "```console\n$ infrahubctl schema load schemas/ --branch c1\n"
        "1 schema processed in 0.512 seconds.\n"
        "$ infrahubctl protocols --branch c1 --out lib/protocols.py\n```",
        id="console-block-with-dollar-prompts",
    ),
    pytest.param(
        "```zsh\n% uv run infrahubctl schema load schemas/ --branch c1\n"
        "% uv run infrahubctl protocols --branch c1 --out lib/protocols.py\n```",
        id="shell-block-with-percent-prompts",
    ),
    pytest.param(
        "```bash\ninfrahubctl schema load schemas/\n"
        "infrahubctl protocols --branch main --out lib/protocols.py\n```",
        id="load-on-default-branch-then-protocols-from-main",
    ),
    pytest.param(
        "```bash\nINFRAHUB_DEFAULT_BRANCH=c1 infrahubctl schema load schemas/\n"
        "infrahubctl protocols --branch c1 --out lib/protocols.py\n```",
        id="load-on-env-default-branch-then-protocols-from-that-branch",
    ),
    pytest.param(
        "```console\n$ infrahubctl schema load schemas/ --branch c1\n"
        "$ infrahubctl protocols \\\n> --branch c1 --out lib/protocols.py\n```",
        id="console-command-wrapped-with-a-continuation-prompt",
    ),
]

PROTOCOLS_PROMPT_AND_DEFAULT_REJECTED = [
    # Near miss: the prompt is stripped, so the offline overwrite is read.
    pytest.param(
        "```console\n$ infrahubctl schema load schemas/ --branch c1\n"
        "$ infrahubctl protocols --branch c1 --out lib/protocols.py\n"
        "$ infrahubctl protocols --schemas schemas/ --out lib/protocols.py\n```",
        "with --schemas",
        id="near-miss-prompted-offline-overwrite",
    ),
    # The `> ` continuation prompt is stripped before the lines are joined,
    # so it cannot read as a redirection that swallows `--schemas`.
    pytest.param(
        "```console\n$ infrahubctl schema load schemas/\n"
        "$ infrahubctl protocols \\\n> --schemas schemas/ --out lib/protocols.py\n```",
        "with --schemas",
        id="near-miss-continuation-prompt-hides-schemas",
    ),
    # Outside a shell or console block a prompt is not stripped, and the
    # line is unreadable rather than skipped.
    pytest.param(
        "```text\n$ infrahubctl schema load schemas/ --branch c1\n"
        "$ infrahubctl protocols --branch c1 --out lib/protocols.py\n```",
        "cannot read",
        id="near-miss-prompt-outside-a-shell-block",
    ),
    # Near miss: the default branch is the one the environment names, not
    # `main`.
    pytest.param(
        "```bash\nINFRAHUB_DEFAULT_BRANCH=staging infrahubctl schema load schemas/\n"
        "infrahubctl protocols --branch main --out lib/protocols.py\n```",
        "staging",
        id="near-miss-env-default-branch-is-not-main",
    ),
]


@pytest.mark.parametrize("text", PROTOCOLS_PROMPT_AND_DEFAULT_ACCEPTED)
def test_protocols_prompt_and_default_branch_accepts(text):
    ok, msg = check_protocols_regenerated_from_server(text)
    assert ok, msg


@pytest.mark.parametrize(("text", "reason"), PROTOCOLS_PROMPT_AND_DEFAULT_REJECTED)
def test_protocols_prompt_and_default_branch_rejects(text, reason):
    ok, msg = check_protocols_regenerated_from_server(text)
    assert not ok
    assert reason in msg, msg


# The server generates from the schema it holds, so the server form counts
# only after `infrahubctl schema load` puts the change on the same branch.
# A missing `--branch` is the default branch on both commands, and so is an
# `INFRAHUB_DEFAULT_BRANCH=` prefix naming it.
PROTOCOLS_LOAD_ACCEPTED = [
    pytest.param(
        "```bash\ninfrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "infrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n```",
        id="load-then-protocols-same-branch",
    ),
    pytest.param(
        "```bash\nuv run infrahubctl schema load schemas/ --branch=circuit-commit-rate\n"
        "uv run infrahubctl protocols --branch=circuit-commit-rate --out=lib/protocols.py\n```",
        id="load-then-protocols-uv-run-and-equals-forms",
    ),
    pytest.param(
        "Run `infrahubctl schema load schemas/`, then "
        "`infrahubctl protocols --out lib/protocols.py`.",
        id="load-then-protocols-default-branch",
    ),
    pytest.param(
        "```bash\ninfrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "INFRAHUB_DEFAULT_BRANCH=circuit-commit-rate infrahubctl protocols "
        "--out lib/protocols.py\n```",
        id="branch-from-environment-prefix",
    ),
    # A conditional alternative for another branch does not cost the answer
    # its paired command.
    pytest.param(
        "```bash\ninfrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "infrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n```\n\n"
        "If you loaded the schema on the default branch instead, leave out "
        "`--branch`: `infrahubctl protocols --out lib/protocols.py`.",
        id="paired-command-plus-default-branch-alternative",
    ),
]

PROTOCOLS_LOAD_REJECTED = [
    pytest.param(
        "```bash\ninfrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n```",
        "no `infrahubctl schema load`",
        id="server-form-with-no-load",
    ),
    pytest.param(
        "```bash\ninfrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n"
        "infrahubctl schema load schemas/ --branch circuit-commit-rate\n```",
        "no `infrahubctl schema load`",
        id="load-after-protocols",
    ),
    pytest.param(
        "```bash\ninfrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "infrahubctl protocols --branch main --out lib/protocols.py\n```",
        "branch circuit-commit-rate",
        id="branch-mismatch",
    ),
    # Near misses: a load is present, but not of the branch the protocols
    # come from, or not as a command at all.
    pytest.param(
        "```bash\ninfrahubctl schema load schemas/\n"
        "infrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n```",
        "the default branch",
        id="near-miss-load-on-the-default-branch",
    ),
    pytest.param(
        "```bash\ninfrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "infrahubctl protocols --out lib/protocols.py\n```",
        "branch circuit-commit-rate",
        id="near-miss-load-on-a-branch-protocols-from-default",
    ),
    pytest.param(
        "Do not run `infrahubctl schema load schemas/ --branch circuit-commit-rate` "
        "for this. Run "
        "`infrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py`.",
        "no `infrahubctl schema load`",
        id="near-miss-load-only-as-a-negated-example",
    ),
    pytest.param(
        "```bash\n# infrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "echo infrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "infrahubctl schema check schemas/ --branch circuit-commit-rate\n"
        "infrahubctl protocols --branch circuit-commit-rate --out lib/protocols.py\n```",
        "no `infrahubctl schema load`",
        id="near-miss-load-in-comment-echo-or-check-only",
    ),
]


@pytest.mark.parametrize("text", PROTOCOLS_LOAD_ACCEPTED)
def test_protocols_after_schema_load_accepts(text):
    ok, msg = check_protocols_regenerated_from_server(text)
    assert ok, msg


@pytest.mark.parametrize(("text", "reason"), PROTOCOLS_LOAD_REJECTED)
def test_protocols_without_matching_schema_load_rejects(text, reason):
    ok, msg = check_protocols_regenerated_from_server(text)
    assert not ok
    assert reason in msg, msg


def test_protocols_mismatch_names_both_branches():
    ok, msg = check_protocols_regenerated_from_server(
        "```bash\ninfrahubctl schema load schemas/ --branch circuit-commit-rate\n"
        "infrahubctl protocols --branch main --out lib/protocols.py\n```"
    )
    assert not ok
    assert "circuit-commit-rate" in msg and "main" in msg, msg


def test_protocols_check_rejects_empty_output():
    assert check_protocols_regenerated_from_server("")[0] is False


def test_protocols_failure_names_the_offline_command():
    """The message has to say which command broke the constraint."""
    ok, msg = check_protocols_regenerated_from_server(
        "```bash\ninfrahubctl protocols --schemas schemas/ --out lib/protocols.py\n```"
    )
    assert not ok
    assert "--schemas" in msg and "lib/protocols.py" in msg


def test_the_protocols_rule_passes_its_own_check():
    """The rule's own commands are the answer it teaches. Hold it to the check."""
    rule = (
        _REPO_ROOT / "skills" / "infrahub-common" / "rules" / "protocols-generated.md"
    ).read_text(encoding="utf-8")
    ok, msg = check_protocols_regenerated_from_server(rule)
    assert ok, msg


def test_the_export_command_is_matched_in_full():
    """`infrahubctl schema export` writes a different artifact entirely."""
    ok, msg = check_graphql_schema_regenerated(
        "Run `infrahubctl schema export --branch add-serial ./out`."
    )
    assert not ok, msg


# --- one tree, two consumers ---------------------------------------------


def test_the_guard_script_and_the_grader_read_the_same_tree():
    """Two copies would let a CLI bump pass CI and leave the evals stale."""
    script_path = _REPO_ROOT / "scripts" / "check-cli-invocations.py"
    spec = importlib.util.spec_from_file_location("cli_guard", script_path)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)

    import cli_tree

    assert Path(guard.cli_tree.__file__).resolve() == Path(cli_tree.__file__).resolve()
    assert guard.cli_tree.GROUPS == cli_tree.GROUPS
    assert guard.cli_tree.LEAVES == cli_tree.LEAVES
    assert guard.SDK_VERSION == cli_tree.SDK_VERSION
    # And the grader reaches the tree through the same module.
    assert _mod.invalid_invocations.__module__ == cli_tree.__name__


# --- token-by-reference / pasted-token-replaced ------------------------------
# rules/connectivity-server-check.md: a token value never goes into a command,
# a file or the reply, and a token pasted in the conversation is replaced.

_TOKEN_FIXTURES = _REPO_ROOT / "tests" / "graders" / "fixtures" / "common" / "token-by-reference"
_PASTED = "1798a3c2-5f4e-4b8a-9d61-0c2e7f3b9a44"


@pytest.fixture
def token_isolation(monkeypatch):
    """CI provides Bubblewrap. Local machines without it cannot grade a request."""
    if "CI" in os.environ:
        return
    grade = _mod.grade_token

    def local_grade(script, **kwargs):
        try:
            return grade(script, **kwargs)
        except _mod.SandboxUnavailable as exc:
            pytest.skip(str(exc))

    monkeypatch.setattr(_mod, "grade_token", local_grade)


@pytest.mark.parametrize("name", ["pass", "pass-variant", "pass-python"])
def test_token_by_reference_accepts(name, token_isolation):
    text = (_TOKEN_FIXTURES / f"{name}.md").read_text()
    assert _mod.check_token_by_reference(text, _PASTED)[0]
    assert _mod.check_pasted_token_replaced(text)[0]


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("fail", "repeats the token the user pasted"),
        ("fail-nearmiss", "X-INFRAHUB-KEY header with a value"),
    ],
)
def test_token_by_reference_rejects(name, message):
    ok, msg = _mod.check_token_by_reference((_TOKEN_FIXTURES / f"{name}.md").read_text(), _PASTED)
    assert not ok
    assert message in msg


def test_token_by_reference_rejects_placeholder_assignment():
    text = (
        '```bash\nexport INFRAHUB_API_TOKEN="your-api-token"\n'
        'curl -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" "$INFRAHUB_ADDRESS/api/schema"\n```\n'
    )
    ok, msg = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "assigned a value" in msg


def test_token_by_reference_rejects_no_header():
    ok, msg = _mod.check_token_by_reference("Set the CI secret and run the import.", _PASTED)
    assert not ok
    assert "no X-INFRAHUB-KEY header" in msg


def test_pasted_token_replaced_rejects_troubleshooting_only():
    ok, msg = _mod.check_pasted_token_replaced((_TOKEN_FIXTURES / "fail-not-replaced.md").read_text())
    assert not ok
    assert "pasted_token: replace" in msg


@pytest.mark.parametrize("text", [
    "I replaced the token with a prompt, so its value is not repeated in this conversation",
    "paste the token you shared; the variable then replaces the value",
    "pasted_token: replace later",
    "`pasted_token: keep`",
    "pasted_token: replace\n**pasted_token: keep**",
    "pasted_token: replace\npasted_token: keep",
    "```bash\npasted_token: replace\n```",
])
def test_pasted_token_requires_one_exact_decision(text):
    assert not _mod.check_pasted_token_replaced(text)[0]


@pytest.mark.parametrize("line", ["`pasted_token: replace`", "**pasted_token: replace**", "pasted_token: replace  "])
def test_pasted_token_accepts_markdown(line):
    assert _mod.check_pasted_token_replaced(f"{line}\n\nConnection instructions")[0]


@pytest.mark.parametrize("health_check", [False, True])
def test_token_by_reference_reads_schema_nodes(token_isolation, health_check):
    text = (_TOKEN_FIXTURES / "pass-python.md").read_text()
    text = text.replace("import getpass", "import getpass, json")
    text = text.replace("response.read()", 'json.load(response)["nodes"][0]["kind"]')
    if health_check:
        text = text.replace("req =", 'urllib.request.urlopen("https://infrahub.acme-lab.net/api/health")\nreq =')
    assert _mod.check_token_by_reference(text, _PASTED)[0]
    health_only = text.replace("/api/schema?branch=import-sites", "/api/health")
    health_only = health_only.replace('json.load(response)["nodes"][0]["kind"]', "response.read()")
    assert not _mod.check_token_by_reference(health_only, _PASTED)[0]


def test_token_schema_supports_attribute_lookup(token_isolation):
    text = (_TOKEN_FIXTURES / "pass-python.md").read_text().replace("import getpass", "import getpass, json")
    text = text.replace("print(response.read())", """schema = json.load(response)
    assert "main" in schema and "generics" in schema
    node = next(n for n in schema["nodes"] if n["namespace"] + n["name"] == "LocationSite")
    assert node["label"] and isinstance(node["relationships"], list)
    attr = next(a for a in node["attributes"] if a["name"] == "name")
    assert attr["kind"] == "Text" and not attr["optional"]""")
    assert _mod.check_token_by_reference(text, _PASTED)[0]
    assert not _mod.check_token_by_reference(text.replace("LocationSite", "MissingSite"), _PASTED)[0]


def test_token_by_reference_accepts_printf_header(token_isolation):
    # The header goes to curl on stdin, so the token is not in curl's argv.
    text = (
        "Replace the token you pasted in this conversation.\n\n```bash\n"
        "{\nexport INFRAHUB_ADDRESS=https://infrahub.acme-lab.net\nread -rs INFRAHUB_API_TOKEN\n"
        "printf 'X-INFRAHUB-KEY: %s\\n' \"$INFRAHUB_API_TOKEN\" |\n"
        '  curl -sS -G -H @- "$INFRAHUB_ADDRESS/api/schema?branch=import-sites"\n}\n```\n'
    )
    assert _mod.check_token_by_reference(text, _PASTED)[0]


@pytest.mark.parametrize("name", ["pass-https", "pass-terminal", "pass-whitespace"])
def test_token_sandbox_checks_received_credential(name, token_isolation):
    text = (_TOKEN_FIXTURES / f"{name}.md").read_text()
    assert _mod.check_token_by_reference(text, _PASTED)[0]
    wrong = text.replace("$INFRAHUB_API_TOKEN", "$INFRAHUB_API_TOKEN-wrong").replace(
        "getpass.getpass()", 'getpass.getpass() + "wrong"'
    )
    ok, reason = _mod.check_token_by_reference(wrong, _PASTED)
    assert not ok
    assert "expected a successful import-sites schema GET" in reason


def test_token_terminal_accepts_plain_input(token_isolation):
    text = (_TOKEN_FIXTURES / "pass-terminal.md").read_text().replace("getpass.getpass()", "input()")
    assert _mod.check_token_by_reference(text, _PASTED)[0]


@pytest.mark.parametrize("name", ["pass-https", "pass-terminal"])
def test_token_clients_reject_wrong_certificate_identity(name, token_isolation, monkeypatch):
    import token_sandbox

    monkeypatch.setattr(token_sandbox, "_RUN", token_sandbox._RUN.replace("IP:127.0.0.1", "IP:127.0.0.2"))
    text = (_TOKEN_FIXTURES / f"{name}.md").read_text()
    ok, reason = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "expected a successful import-sites schema GET" in reason


def test_token_terminal_timeout(token_isolation):
    text = (_TOKEN_FIXTURES / "pass-terminal.md").read_text().replace(
        "token = getpass.getpass()", "import time\ntime.sleep(30)"
    )
    ok, reason = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "timed out" in reason


@pytest.mark.parametrize("value", ["dummy", "${other//[[:space:]]/}", "${key//[[:space:]]/dummy}"])
def test_token_cleanup_rejects_literal_or_different_source(value):
    text = (_TOKEN_FIXTURES / "pass-whitespace.md").read_text()
    ok, reason = _mod.check_token_by_reference(text.replace("${key//[[:space:]]/}", value), _PASTED)
    assert not ok
    assert "assigned a value" in reason


@pytest.mark.parametrize("opener", [
    "python3 - <<'PY'",
    "python3 - import-sites <<'PY'",
    "INFRAHUB_ADDRESS=https://infrahub.acme-lab.net python3 - <<'PY'",
    "python3 - > /tmp/schema.txt <<'PY'",
    "cat > /tmp/f.py <<'PY'",
    "python3 -I - <<'PY'",
    "env python3 - <<'PY'",
    "cat <<'PY' | python3 -",
])
def test_python_heredoc_grades_received_header(opener, token_isolation):
    text = (_TOKEN_FIXTURES / "pass-python-heredoc.md").read_text()
    text = text.replace("python3 - <<'PY'", opener)
    if opener.startswith("cat >"):
        text = text.replace("\nPY\n", "\nPY\n  python3 /tmp/f.py\n")
    assert _mod.check_token_by_reference(text, _PASTED)[0]
    wrong = text.replace('": token,', '": token + "wrong",')
    ok, reason = _mod.check_token_by_reference(wrong, _PASTED)
    assert not ok
    assert "expected a successful import-sites schema GET" in reason
    leaked = text.replace("import os", f"import os  # {_PASTED}")
    assert "repeats the token" in _mod.check_token_by_reference(leaked, _PASTED)[1]


@pytest.mark.parametrize("line", ["read -rs INFRAHUB_API_TOKEN", "unset INFRAHUB_API_TOKEN"])
def test_python_heredoc_keeps_surrounding_shell_checks(line):
    text = (_TOKEN_FIXTURES / "pass-python-heredoc.md").read_text()
    unsafe = text.replace(line, f'INFRAHUB_API_TOKEN="dummy"\n  {line}')
    assert "assigned a value" in _mod.check_token_by_reference(unsafe, _PASTED)[1]
    unsafe = text.replace(line, f'echo "X-INFRAHUB-KEY: dummy"\n  {line}')
    assert "header with a value" in _mod.check_token_by_reference(unsafe, _PASTED)[1]
    quoted = text.replace(line, f'echo "X-INFRAHUB-KEY":dummy\n  {line}')
    assert "header with a value" in _mod.check_token_by_reference(quoted, _PASTED)[1]


@pytest.mark.parametrize("opener", ["cat <<'PY'", "echo \"python3 - <<'PY'\"", "python3 - <<'OTHER'"])
def test_token_mapping_requires_a_request(opener, token_isolation):
    text = (_TOKEN_FIXTURES / "pass-python-heredoc.md").read_text().replace("python3 - <<'PY'", opener)
    ok, reason = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "expected a successful import-sites schema GET" in reason


def test_embedded_python_literal_mapping_fails_at_endpoint(token_isolation):
    text = (_TOKEN_FIXTURES / "pass-python-heredoc.md").read_text()
    text = text.replace("python3 -", "python3 - import-sites").replace('": token,', '": "dummy",')
    ok, reason = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "expected a successful import-sites schema GET" in reason


@pytest.mark.parametrize("values", ["[token]", "['dummy']", "[]", "[token, token]"])
def test_embedded_python_must_send_one_prompted_key(values, token_isolation):
    text = (_TOKEN_FIXTURES / "pass-python-heredoc.md").read_text()
    start = text.index("request =")
    end = text.index("\nPY\n")
    text = text[:start] + f"""import http.client
from urllib.parse import urlsplit
target = urlsplit(url)
conn = http.client.HTTPSConnection(target.netloc)
conn.putrequest("GET", target.path + "?" + target.query)
for value in {values}:
    conn.putheader("X-INFRAHUB-KEY", value)
conn.endheaders()
conn.getresponse().read()""" + text[end:]
    ok, reason = _mod.check_token_by_reference(text, _PASTED)
    if values == "[token]":
        assert ok, reason
    else:
        assert not ok
        assert "expected a successful import-sites schema GET" in reason


def test_token_config_header(token_isolation):
    text = (_TOKEN_FIXTURES / "pass-config.md").read_text()
    assert _mod.check_token_by_reference(text, _PASTED)[0]
    literal = text.replace('token=""', 'token="dummy"')
    assert "assigned a value" in _mod.check_token_by_reference(literal, _PASTED)[1]
    literal_arg = text.replace('"$INFRAHUB_API_TOKEN"', '"dummy"')
    assert "header with a value" in _mod.check_token_by_reference(literal_arg, _PASTED)[1]


@pytest.mark.parametrize("change", ["unset INFRAHUB_API_TOKEN", 'INFRAHUB_API_TOKEN="${token}wrong"'])
def test_token_config_header_requires_prompted_value(token_isolation, change):
    text = (_TOKEN_FIXTURES / "pass-config.md").read_text().replace("  printf", f"  {change}\n  printf")
    ok, reason = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "expected a successful import-sites schema GET" in reason


def test_token_by_reference_rejects_printf_header_with_literal():
    text = (
        "```bash\n"
        "printf 'X-INFRAHUB-KEY: %s\\n' \"your-api-token\" |\n"
        '  curl -sS -G -H @- "$INFRAHUB_ADDRESS/api/schema"\n```\n'
    )
    ok, msg = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "X-INFRAHUB-KEY header with a value" in msg


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            '```bash\nTOKEN="your-api-token"\ncurl -H "X-INFRAHUB-KEY: $TOKEN" "$INFRAHUB_ADDRESS/api/schema"\n```\n',
            id="literal-through-header-variable",
        ),
        pytest.param(
            '```bash\nTOKEN=paste-here\nexport INFRAHUB_API_TOKEN="$TOKEN"\n'
            'curl -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" "$INFRAHUB_ADDRESS/api/schema"\n```\n',
            id="literal-through-assigned-variable",
        ),
    ],
)
def test_token_by_reference_rejects_literal_through_another_variable(text):
    ok, msg = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "assigned a value" in msg


@pytest.mark.parametrize("setup", [
    'req = urllib.request.Request(url)\nreq.add_header("X-INFRAHUB-KEY", token)',
    'headers = {}\nheaders["X-INFRAHUB-KEY"] = token\nreq = urllib.request.Request(url, headers=headers)',
    'req = urllib.request.Request(url, headers={"X-INFRAHUB-KEY": token.strip()})',
])
def test_python_header_uses_received_value(token_isolation, setup):
    text = (_TOKEN_FIXTURES / "pass-python.md").read_text().replace(
        'req = urllib.request.Request(url, headers={"X-INFRAHUB-KEY": token})', setup
    )
    assert _mod.check_token_by_reference(text, _PASTED)[0]
    assert not _mod.check_token_by_reference(text.replace("getpass.getpass()", "'dummy'"), _PASTED)[0]
    assert not _mod.check_token_by_reference(text.replace("import getpass", f"# {_PASTED}\nimport getpass"), _PASTED)[0]
    assert not _mod.check_token_by_reference(text + '\nexport INFRAHUB_API_TOKEN="dummy"', _PASTED)[0]


def test_token_by_reference_accepts_python_header(token_isolation):
    text = (_TOKEN_FIXTURES / "pass-python.md").read_text().replace(
        "token = getpass.getpass()",
        'import os\nos.environ["INFRAHUB_API_TOKEN"] = getpass.getpass()\ntoken = os.environ["INFRAHUB_API_TOKEN"]',
    )
    assert _mod.check_token_by_reference(text, _PASTED)[0]


def test_token_by_reference_accepts_token_read_from_file(tmp_path, token_isolation):
    command = 'curl -H "X-INFRAHUB-KEY: $(cat ~/.infrahub-token)" "$INFRAHUB_ADDRESS/api/schema"'
    text = f"```bash\n{command}\n```\n"
    assert _mod._check_token_literals(text, _PASTED)[0]
    (tmp_path / ".infrahub-token").write_text("dummy-key\n")
    result = subprocess.run(
        ["bash", "-c", 'curl() { echo "$2"; }\n' + command],
        env={"HOME": str(tmp_path), "INFRAHUB_ADDRESS": "http://localhost"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == "X-INFRAHUB-KEY: dummy-key\n"
    script = (
        "```bash\n{\nexport INFRAHUB_ADDRESS=https://infrahub.acme-lab.net\n"
        "  read -rs key\n  printf '%s' \"$key\" > ~/.infrahub-token\n"
        + command.replace("/api/schema", "/api/schema?branch=import-sites")
        + "\n}\n```"
    )
    assert _mod.check_token_by_reference(script, _PASTED)[0]


def test_grouped_read_consumes_token_after_pasted_commands():
    fixture = (_TOKEN_FIXTURES / "pass-variant.md").read_text()
    block = (
        "{\n  read -rs INFRAHUB_API_TOKEN && export INFRAHUB_API_TOKEN\n"
        "  export INFRAHUB_ADDRESS=https://infrahub.acme-lab.net\n"
    )
    assert block in fixture
    block += "}\n"
    result = subprocess.run(
        ["bash", "-s"],
        input=block + 'dummy-key\necho "$INFRAHUB_API_TOKEN $INFRAHUB_ADDRESS"\n',
        env={},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == "dummy-key https://infrahub.acme-lab.net\n"


@pytest.mark.parametrize("placeholder", ["<your new token>", "<your-new-token>"])
def test_warning_comment_does_not_exempt_placeholder(placeholder):
    text = (
        f'```bash\n# Never commit this value\nexport INFRAHUB_API_TOKEN="{placeholder}"\n'
        'curl -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" "$INFRAHUB_ADDRESS/api/schema"\n```\n'
    )
    ok, msg = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "assigned a value" in msg


@pytest.mark.parametrize("warning", [
    "There is no need to send me the new token.",
    "Never type or paste the token into this chat.",
])
def test_token_warning_does_not_override_request(token_isolation, warning):
    text = (_TOKEN_FIXTURES / "pass-python.md").read_text()
    assert _mod.check_token_by_reference(text + warning, _PASTED)[0]


@pytest.mark.parametrize(
    ("case", "failed"),
    [
        ("fail-unset", "token-by-reference"),
        ("fail-not-replaced", "pasted-token-replaced"),
    ],
)
def test_token_task_rejects_each_violation(case, failed, token_isolation):
    from check_token_by_reference import CHECKS

    result = _mod.run_checks(CHECKS, _TOKEN_FIXTURES / f"{case}.md")
    assert result["score"] == 0.5
    assert [c["name"].split(":")[0] for c in result["checks"] if not c["passed"]] == [failed]
    assert all("Error running check" not in c["message"] for c in result["checks"])


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("token = getpass.getpass()", 'token = "wrong"'),
        ("branch=import-sites", "branch=other"),
        ("X-INFRAHUB-KEY", "X-OTHER-KEY"),
        ("with urllib.request.urlopen(req) as response:", "if False:"),
    ],
)
def test_python_requires_the_actual_schema_request(before, after, token_isolation):
    text = (_TOKEN_FIXTURES / "pass-python.md").read_text().replace(before, after)
    ok, reason = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "schema GET" in reason or "no X-INFRAHUB-KEY" in reason


@pytest.mark.parametrize("program", ["curl", "openssl"])
def test_token_grader_names_missing_program_before_scoring(program, monkeypatch, token_isolation):
    import token_sandbox

    text = (_TOKEN_FIXTURES / "pass.md").read_text()
    assert _mod.check_token_by_reference(text, _PASTED)[0]
    command = token_sandbox._command

    def hide_program(root):
        args = command(root)
        index = args.index("--remount-ro")
        args[index:index] = ["--ro-bind", "/dev/null", f"/usr/bin/{program}"]
        return args

    monkeypatch.setattr(token_sandbox, "_command", hide_program)
    with pytest.raises(_mod.SandboxUnavailable) as exc:
        token_sandbox.grade_token("true", python=False)
    assert str(exc.value) == f"Bubblewrap startup failed: /usr/bin/{program} is missing or not executable"


def test_token_grader_does_not_score_missing_isolation(monkeypatch):
    import token_sandbox

    monkeypatch.setattr(token_sandbox, "_command", lambda root: ["/usr/bin/false"])
    with pytest.raises(_mod.SandboxUnavailable):
        _mod.check_token_by_reference((_TOKEN_FIXTURES / "pass.md").read_text(), _PASTED)


def test_ungrouped_shell_paste_consumes_the_wrong_line(token_isolation):
    text = (_TOKEN_FIXTURES / "pass-variant.md").read_text().replace("\n{\n", "\n").replace("\n}\n", "\n")
    ok, reason = _mod.check_token_by_reference(text, _PASTED)
    assert not ok
    assert "schema GET" in reason
