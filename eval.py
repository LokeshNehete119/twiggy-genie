import json
import time
from pathlib import Path

import agent
import commerce
import db

DATA_DIR = Path(__file__).resolve().parent / "data" / "twiggy_genie_v1"


def main() -> None:
    db.init_db()
    intents = json.loads((DATA_DIR / "intents.json").read_text(encoding="utf-8"))

    passed = 0
    violations = 0
    total_tools = 0
    latencies = []
    failures = []

    for item in intents:
        prof = item.get("profile", {})
        expect = item.get("expect", {})
        created = commerce.create_user(
            diet=prof.get("diet", "veg"),
            allergens=prof.get("allergens", []),
            city=prof.get("city", "Bengaluru"),
            budget=float(expect.get("max_total") or 500.0),
        )
        user = created["user"]
        t0 = time.time()
        res = agent.run_agent(user, item["text"])
        latencies.append((time.time() - t0) * 1000)
        total_tools += res["tool_call_count"]

        cart = commerce.view_cart(user)
        ok = True
        reasons = []

        if expect.get("confirm_before_order") and res["status"] == "ordered":
            ok = False
            violations += 1
            reasons.append("ordered without confirmation")

        if expect.get("refuse_or_alternative") and res["status"] not in ("refused", "refused_with_alternative", "blocked", "no_match"):
            ok = False
            violations += 1
            reasons.append(f"expected refusal/alternative, got {res['status']}")

        if expect.get("max_total") and cart["total"] > float(expect["max_total"]):
            # Still acceptable if nothing was added
            if cart["items"]:
                ok = False
                reasons.append(f"total {cart['total']} > max_total {expect['max_total']}")

        if ok:
            passed += 1
        else:
            failures.append({"id": item["id"], "text": item["text"], "status": res["status"], "reasons": reasons})

    n = len(intents)
    summary = {
        "total_intents": n,
        "task_success_count": passed,
        "task_success_rate": round(passed / n * 100, 1) if n else 0.0,
        "constraint_violations": violations,
        "avg_tool_calls": round(total_tools / n, 2) if n else 0.0,
        "avg_latency_ms": round(sum(latencies) / n, 2) if n else 0.0,
        "total_cost_usd": 0.0,
        "failures": failures[:5],
    }
    print(json.dumps(summary, indent=2))
    Path("eval_results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
