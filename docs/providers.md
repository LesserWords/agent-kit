---
type: doc
description: Agent kit providers and egress classes. Who serves each model tier, the data policy that decides which repos may reach a provider, how access and preference are checked, and how to add a provider or change a model.
---
# Providers

> A provider serves models: a vendor API, a gateway, an IDE's own quota or a model on the same machine. Each maps the three tiers to model ids and has a data policy. A repo's egress class says which policies its code may reach. The values live in `providers` and `egress` in the [Agent models](../AGENT_MODELS.md) registry.

## Fields

| Field | Meaning |
|---|---|
| `tiers` | Model id per tier (`fast`, `default`, `heavy`). A provider may lack a tier; `route` then tries the next provider. `{effort}` in an id is filled in with the routed effort. |
| `efforts` | Efforts it accepts. A routed effort above them is lowered to the highest it has. |
| `key_env` | Name of the environment variable that holds its key. The kit checks that the variable is set and never reads its value. |
| `data_policy` | What happens to code sent to it: `local`, `contract`, `zdr` or `retains`. |
| `requires` | A setting the kit cannot check (an account privacy option). `doctor` repeats it as a note. |

## Data policies

- **local:** runs on this machine; nothing leaves it.
- **contract:** a commercial API whose terms exclude training on your data and limit retention.
- **zdr:** a gateway routed only to zero-data-retention endpoints. It holds only while the account's privacy settings say so; that is what `requires` reminds you of.
- **retains:** consumer terms, or terms you have not checked: treat everything sent as kept and possibly used. When unsure about a new provider, use this one.

## Egress classes

A repo sets its class in `.agents/project.yaml` (`egress: open`); without it, `default_egress` applies (`private`).

| Class | For | May reach |
|---|---|---|
| `open` | public code | local, contract, zdr, retains |
| `private` | closed code of a company or client | local, contract, zdr |
| `personal` | personal notes and data | local, contract |

`route` refuses a provider the class does not allow, and delegation stops where its provider is not allowed. The class follows the repo, not the person: the same machine may work on all three.

## Which provider a task gets

`route` walks the harness's `providers` (narrowed and ordered by `providers:` in `~/.config/agent-kit/local.yaml`) and takes the first that the egress class allows, that you can reach (its key variable is set, or the harness signs in to it) and that has the routed tier. When none qualifies it stops and lists why for each, instead of guessing.

## Add a provider or change a model

- **Different model for a tier:** change that provider's `tiers`. Check the id against the provider's own model list.
- **New provider:** add it with `key_env`, `data_policy`, `efforts` and `tiers`, and `requires` when an account setting matters. Then list it under each harness that can call it (see [Harnesses](harnesses.md)).
- **Keys** stay in your environment or the tool's own config, never in a repo or a note.
