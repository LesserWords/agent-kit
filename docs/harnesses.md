---
type: doc
description: Agent kit harnesses, the tools an agent runs in. How the router detects one, which rules file it reads, how a sign-in counts as access, how it launches with a model and effort, and how to add or verify one.
---
# Harnesses

> A harness is the tool an agent runs in: a coding CLI, an IDE agent or a chat app. The router needs to know which one it is in, which providers it can call and how to start it with a model and an effort. The values live in `harnesses` in the [Agent models](../AGENT_MODELS.md) registry; this page explains them.

## Fields

| Field | Meaning |
|---|---|
| `detect.env` | Environment variables the tool sets for its own processes. Checked first: an agent inside the tool always has them. |
| `detect.bin` | Binaries on PATH (or in the usual install folders). Checked after every `env` marker. |
| `rules` | The file the tool reads for repo instructions (`AGENTS.md`, `GEMINI.md`), or `null` for tools without a shell. |
| `providers` | The [Providers](providers.md) it can call, in its own order. A user's `local.yaml` narrows and reorders them. |
| `signs_in` | Providers its own sign-in covers. A subscription counts as access, so no API key is needed for those. |
| `launch` | Command template with `{provider}`, `{model}` and `{effort}`. `route` fills it in. |
| `tested` | The version its adapter (flags, `rules`, `launch`) was checked on, or `null` when never checked. |

## Detection

`agent-route route` takes the harness from `--harness`, else `harness:` in `~/.config/agent-kit/local.yaml`, else detection: the first harness whose `env` marker is set, then the first whose binary is found. The last harness in the registry is the fallback when nothing matches; keep a shell-less chat app there, so an agent without a shell applies the rules by hand.

## Rules files

Every repo keeps one set of agent rules in `AGENTS.md`, plus the kit's import line (see [Project kit](project-kit.md)). Tools that read `AGENTS.md` natively need nothing else. For a tool that reads another file (`GEMINI.md`, a Cursor rule), point that file at `AGENTS.md` once in the tool's global settings instead of copying rules into each repo. Do not add a per-repo `CLAUDE.md` next to `AGENTS.md`: Claude Code would read it instead.

## Versions

`agent-route doctor` runs each installed harness's `--version` and compares it with `tested`:

- **ok:** same version.
- **untested** (`tested: null`): the adapter was never checked; verify the flags with the tool's `--help` before relying on `launch`.
- **newer:** the tool updated since the check; flags may have changed.
- **older:** update the tool or check the adapter on that version.

Anything but ok is a `[warn]`, never a failure.

## Add a tool

1. Add it under `harnesses` with `detect`, `rules`, `providers`, `signs_in`, `launch` and `tested: null`.
2. Read its `--help`: confirm how it takes a model, a provider and a reasoning effort, and fix `launch` to match.
3. Run one routed task through it, then set `tested` to its version.
4. `agent-route doctor` should show it as ok.

## Chat apps

A chat app (web, desktop, mobile) has no shell and no rules file. Pick the model by hand from the routing table in [Agent models](../AGENT_MODELS.md), and keep a repo's code out of it unless its provider is allowed for that repo's egress class (see [Providers](providers.md)).

## Delegation

`delegation` in the registry names one harness that may take read-only work (lookups, research, drafts) off a session to save quota. `route` says when a task qualifies: its type and risk are allowed, it reads at least `min_files` files, and the delegate's provider is allowed for the repo's egress class. Delegated output is a lead, never a result: read what it cites before acting on it (see [Review policy](review-policy.md)).
