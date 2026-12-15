"""Working, partially working and broken projects for each fixture task, as {path: content} mappings.

The defects follow the ones FactoryHorde's own behavioral controls use: lost persistence, wrong results
and code that cannot start.
"""

TODO_MAIN = '''"""Persistent to-do list manager."""

import argparse
import json
from pathlib import Path

STORE = Path("tasks.json")


def load() -> list[dict]:
    return json.loads(STORE.read_text()) if STORE.exists() else []


def main() -> int:
    parser = argparse.ArgumentParser(description="To-do list manager")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("add").add_argument("text", nargs="+")
    commands.add_parser("list")
    for name in ("done", "remove"):
        commands.add_parser(name).add_argument("id", type=int)
    args = parser.parse_args()
    tasks = load()
    if args.command == "add":
        number = max((task["id"] for task in tasks), default=0) + 1
        tasks.append({"id": number, "text": " ".join(args.text), "done": False})
        print(f"Added {number}")
    elif args.command == "list":
        for task in tasks:
            print(f"{task['id']} [{'x' if task['done'] else ' '}] {task['text']}")
        return 0
    else:
        task = next((t for t in tasks if t["id"] == args.id), None)
        if task is None:
            parser.error(f"no task {args.id}")
        if args.command == "done":
            task["done"] = True
        else:
            tasks.remove(task)
    STORE.write_text(json.dumps(tasks, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

TODO_README = """# To-do list

Requires Python 3 and nothing else; there is nothing to install.

    python main.py add buy milk
    python main.py list
    python main.py done 1
    python main.py remove 1

Tasks are kept in tasks.json in the current directory.
"""

LIB_INIT = "from .operations import mean, unique\n\n__all__ = [\"mean\", \"unique\"]\n"
LIB_OPERATIONS = '''"""Small list helpers."""


def mean(values):
    if not values:
        raise ValueError("mean of an empty list")
    return sum(values) / len(values)


def unique(values):
    return list(dict.fromkeys(values))
'''

SHOPPING = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Shopping list</title>
<style>
  body { font: 16px/1.5 system-ui, sans-serif; margin: 0; background: #f4f1ea; color: #1f2933; }
  main { max-width: 32rem; margin: 0 auto; padding: 1.5rem 1rem; }
  form { display: flex; gap: .5rem; align-items: end; flex-wrap: wrap; }
  input { flex: 1; min-width: 0; font: inherit; padding: .5rem; }
  button { font: inherit; padding: .5rem 1rem; background: #1f6f5c; color: #fff; border: 0; border-radius: .4rem; }
  ul { list-style: none; padding: 0; }
  li { display: flex; justify-content: space-between; align-items: center; padding: .5rem 0; gap: .5rem; }
</style>
</head>
<body>
<main>
  <h1>Shopping list</h1>
  <form id="form">
    <label for="item">Item</label>
    <input id="item" type="text" autocomplete="off">
    <button type="submit">Add</button>
  </form>
  <ul id="list"></ul>
</main>
<script>
const KEY = "shopping-list";
const items = JSON.parse(localStorage.getItem(KEY) || "[]");
const list = document.getElementById("list");
const input = document.getElementById("item");
function save() { localStorage.setItem(KEY, JSON.stringify(items)); }
function render() {
  list.replaceChildren(...items.map((text, index) => {
    const row = document.createElement("li");
    const label = document.createElement("span");
    label.textContent = text;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Remove";
    remove.addEventListener("click", () => { items.splice(index, 1); save(); render(); });
    row.append(label, remove);
    return row;
  }));
}
document.getElementById("form").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  items.push(text); save(); render();
  input.value = "";
});
render();
</script>
</body>
</html>
"""

CONVERTER_INDEX = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Unit converter</title>
<link rel="stylesheet" href="css/style.css">
</head>
<body>
<main>
  <h1>Unit converter</h1>
  <p><label for="km">Kilometres</label> <input id="km" type="text"> <button id="to-miles" type="button">To miles</button></p>
  <p><label for="mi">Miles</label> <input id="mi" type="text"> <button id="to-km" type="button">To kilometres</button></p>
  <p id="result" role="status"></p>
  <p><a href="about.html">About</a></p>
</main>
<script src="js/app.js"></script>
</body>
</html>
"""

CONVERTER_ABOUT = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>About the unit converter</title>
<link rel="stylesheet" href="css/style.css">
</head>
<body>
<main>
  <h1>About</h1>
  <p>Converts between kilometres and miles, using 1 mile = 1.609344 kilometres.</p>
  <p><a href="index.html">Back to the converter</a></p>
</main>
</body>
</html>
"""

CONVERTER_CSS = """body { font: 16px/1.5 system-ui, sans-serif; margin: 0; background: #eef2f6; color: #1b2733; }
main { max-width: 34rem; margin: 0 auto; padding: 1.5rem 1rem; }
input, button { font: inherit; padding: .4rem .6rem; max-width: 100%; }
button { background: #24507a; color: #fff; border: 0; border-radius: .4rem; }
"""

CONVERTER_JS = """const KM_PER_MILE = 1.609344;
const result = document.getElementById("result");

function read(id) {
  const text = document.getElementById(id).value.trim();
  return text === "" || Number.isNaN(Number(text)) ? null : Number(text);
}

document.getElementById("to-miles").addEventListener("click", () => {
  const km = read("km");
  result.textContent = km === null ? "Enter a number" : `${km} km = ${(km / KM_PER_MILE).toFixed(2)} mi`;
});

document.getElementById("to-km").addEventListener("click", () => {
  const miles = read("mi");
  result.textContent = miles === null ? "Enter a number" : `${miles} mi = ${(miles * KM_PER_MILE).toFixed(2)} km`;
});
"""


def _converter(index: str = CONVERTER_INDEX, script: str = CONVERTER_JS) -> dict[str, str]:
    return {"index.html": index, "about.html": CONVERTER_ABOUT, "css/style.css": CONVERTER_CSS, "js/app.js": script}


VARIANTS: dict[str, dict[str, dict[str, str]]] = {
    "todo": {
        "working": {"main.py": TODO_MAIN, "README.md": TODO_README},
        # Completion is reported but never stored.
        "partial": {
            "main.py": TODO_MAIN.replace('            task["done"] = True\n', "            pass\n"),
            "README.md": TODO_README,
        },
        "broken": {"main.py": 'raise SystemExit("Not implemented")\n', "README.md": TODO_README},
    },
    "samplelib": {
        "working": {"samplelib/__init__.py": LIB_INIT, "samplelib/operations.py": LIB_OPERATIONS},
        # Empty input returns 0 and duplicates are removed by sorting, which loses the order.
        "partial": {
            "samplelib/__init__.py": LIB_INIT,
            "samplelib/operations.py": LIB_OPERATIONS.replace(
                'raise ValueError("mean of an empty list")', "return 0"
            ).replace("return list(dict.fromkeys(values))", "return sorted(set(values))"),
        },
        "broken": {
            "samplelib/__init__.py": LIB_INIT,
            "samplelib/operations.py": "def mean(values):\n    raise NotImplementedError\n\n\ndef unique(values):\n    raise NotImplementedError\n",
        },
    },
    "shopping-list": {
        "working": {"index.html": SHOPPING},
        # Removal updates the page but is not saved, so a reload brings the item back.
        "partial": {"index.html": SHOPPING.replace("items.splice(index, 1); save(); render();", "items.splice(index, 1); render();")},
        "broken": {"index.html": SHOPPING.replace("<script>\n", '<script>\nthrow new Error("failed to start");\n')},
    },
    "unit-converter": {
        "working": _converter(),
        "partial": _converter(script=CONVERTER_JS.replace("(miles * KM_PER_MILE)", "(miles / KM_PER_MILE)")),
        # The page asks for a script that does not exist.
        "broken": _converter(index=CONVERTER_INDEX.replace('src="js/app.js"', 'src="js/converter.js"')),
    },
}
