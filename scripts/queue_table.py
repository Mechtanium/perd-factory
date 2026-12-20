"""Write QUEUE.md, the readable form of queue.json."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def link(item: dict) -> str:
    return f"[{item['repo']}](https://github.com/{item['repo']}/tree/{item['commit']})"


def table(head: tuple, rows: list) -> str:
    return "\n".join("| " + " | ".join(row) + " |" for row in [head, ("---",) * len(head), *rows])


def render(items: list) -> str:
    chosen = {status: [i for i in items if i["status"] == status] for status in ("ready", "review", "none")}
    ready = [(str(i["area"]), i["title"], link(i), i["licence"], i["data"]) for i in chosen["ready"]]
    review = [(str(i["area"]), i["title"], link(i), i["licence"], i["reason"]) for i in chosen["review"]]
    none = [(str(i["area"]), i["title"], i["reason"]) for i in chosen["none"]]
    parts = [
        "# Queue",
        "Made from `queue.json` by `python3 scripts/queue_table.py`. Edit `queue.json`, not this file.",
        f"## Ready ({len(ready)})",
        table(("Area", "Title", "Repository", "Licence", "Data"), ready),
    ]
    if review:
        parts += [
            f"## For review ({len(review)})",
            "Sessions skip these areas until a person sets the status to `ready`.",
            table(("Area", "Title", "Repository", "Licence", "Open point"), review),
        ]
    if none:
        parts += [f"## No suitable repository ({len(none)})", table(("Area", "Title", "Finding"), none)]
    return "\n\n".join(parts) + "\n"


if __name__ == "__main__":
    items = json.loads((ROOT / "queue.json").read_text())["items"]
    (ROOT / "QUEUE.md").write_text(render(items))
