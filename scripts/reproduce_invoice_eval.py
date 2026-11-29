import json

from docket.invoices.field_eval import REPORTS, evaluate


def main() -> None:
    for name in ("seed-23", "wild", "blind", "blind-2"):
        stored = json.loads((REPORTS / f"{name}.json").read_text())
        # The wild and blind sets' boxes are judged by poppler's recorded crops, so CI needs
        # no poppler.
        reproduced = evaluate(name, crops="replay")
        if reproduced != stored:
            changed = sorted(
                key
                for key in stored.keys() | reproduced.keys()
                if stored.get(key) != reproduced.get(key)
            )
            raise SystemExit(f"FAIL: invoice field eval for {name} differs in {', '.join(changed)}")
        floors = reproduced.get("floors", {})
        if not all(floors.values()):
            raise SystemExit(f"FAIL: invoice field eval floors missed on {name}: {floors}")
        wrong = {group: data["wrong_at_checked"] for group, data in reproduced["groups"].items()}
        if any(wrong.values()):
            raise SystemExit(
                f"FAIL: invoice field eval has values wrong at checked on {name}: {wrong}"
            )
        print(f"Invoice field eval reproduced: {name}; rules only, no model calls")


if __name__ == "__main__":
    main()
