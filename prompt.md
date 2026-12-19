# Prompt of the scheduled task

Paste the text below into the scheduled task. The task needs this repository, the cloud environment "PERD pipeline" and no connectors.

```text
Follow CLAUDE.md in this repository to rework one repository into a PERD workflow.

Run `python3 scripts/factory.py next`, take the single item it prints and carry it through all nine steps in CLAUDE.md. If it says that no repository is ready, stop there and report that.

Success is one pushed claude/ branch with jobs/NN/report.json, and with jobs/NN/change.patch if the rework is ready. Do not fork, publish, open a pull request, or change any other file. The publisher does the rest.

Work unattended. If the rework cannot meet the evidence rules, push a report with "ready": false and the reason. Finish with a short summary of the repository, the published and reproduced results, the benchmark, the test result and the branch name.
```
