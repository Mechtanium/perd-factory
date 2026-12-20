# PERD factory

This repository turns open-source oil and gas AI repositories into [PERD](https://perd.app) workflows. Scheduled Claude sessions take one repository at a time, rework it and test it. A GitHub Actions workflow then forks the original, repeats the tests and publishes the result privately on PERD.

[QUEUE.md](QUEUE.md) lists 50 areas of AI in the upstream industry with their repositories. The [ledger branch](../../tree/ledger) lists the outcomes.

## Process

1. A session reads [CLAUDE.md](CLAUDE.md), takes the next free area and reworks the original at its pinned commit.
2. It pushes `jobs/NN/report.json` and `jobs/NN/change.patch` to a `claude/` branch. It holds no keys, and it cannot fork or publish.
3. The push starts the [publisher](.github/workflows/publish.yml) through a [small workflow without keys](.github/workflows/pushed.yml). The publisher always runs from `main`, and a daily timer starts it as well, in case a push was missed. It applies the patch to the original and runs the tests in the Python image of PERD, without access to the keys.
4. A second job with the keys creates the fork, pushes the rework to its branch `perd` and publishes the workflow privately.
5. The outcome goes to the ledger branch. A failed job stays out of the queue until a person starts it again.

The publisher takes the repository, the commit and the names from `queue.json` on `main`. A session can therefore not redirect a fork or a publish.

## Queue

| Status | Meaning |
| --- | --- |
| `ready` | Sessions may take the area |
| `review` | A repository was found, but one point needs a decision |
| `none` | The search found no suitable repository |

The check of a repository covers the wording of its licence file against the official text, the notices in its source files, the terms of its data and the availability of that data. It is a technical check and not legal advice. After a change to `queue.json`, run `python3 scripts/queue_table.py`.

## Setup

1. Create a PERD API key for this repository alone, and a classic GitHub token with the scopes `public_repo` and `workflow`.
2. Store both in the environment `publish`:

   ```bash
   gh secret set PERD_API_KEY --env publish --repo Mechtanium/perd-factory
   gh secret set FORK_TOKEN --env publish --repo Mechtanium/perd-factory
   ```

3. Give the Claude GitHub app access to this repository.
4. Create a cloud environment named "PERD pipeline" with limited network access, the default package managers, the extra hosts `download.pytorch.org`, `download-r2.pytorch.org`, `gdr.openei.org`, `zenodo.org`, `huggingface.co` and `*.hf.co`, and [setup.sh](setup.sh) as its setup script. Put no keys in it.
5. Create a scheduled task with this repository, that environment, no connectors and the text in [prompt.md](prompt.md).

## Review

Workflows stay private until a person makes them public. Read the report in the ledger, run the workflow on PERD, and set `reviewed` to `true` in `ledger.json`.

To repeat a failed area, run the workflow `publish` by hand with the area number. To rework it from the start, delete its `claude/` branch and its ledger entry.

## Changes to main

The code on `main` handles the keys, so the branch is locked. The ruleset "main is locked" refuses all updates, merges by the owner included, because the cloud sessions act under the owner's account. To change `main`, open a pull request, set the ruleset to "Disabled" under Settings, Rules, Rulesets, merge, and set it back to "Active".

Decisions about the `review` areas are such changes. Set the `status` in `queue.json` to `ready`, write limits such as files to leave out into `notes`, and run `python3 scripts/queue_table.py`. Sessions read the notes with the queue item.

## Tests

```bash
python3 -m pytest tests
```
