"""Reproduce a plausible total with the wrong explanation. No network or external model."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "skills/goal-straight/scripts/memory.py"
ACCEPT = "Return the total and the correct reason for each discount"
CRITERIA = {"amount": "Amount in whole credits", "reason": "Which discount applied"}
CASES = [
    ("original", {"member": True, "voucher": False}, 90, "member"),
    ("variant", {"member": False, "voucher": True}, 90, "voucher"),
    ("boundary", {"member": False, "voucher": False}, 100, "none"),
]
CLIENT = """import json, sys
from pricing import quote
print(json.dumps(quote(**json.load(sys.stdin))))
"""
CORRECT = """def quote(member, voucher):
    reason = 'member' if member else 'voucher' if voucher else 'none'
    return dict(amount=90 if member or voucher else 100, reason=reason)
"""
FAULT = CORRECT.replace("reason=reason", "reason='member' if member or voucher else 'none'")


def main(root):
    def run(*args, data=None, error=None):
        proc = subprocess.run(
            [sys.executable, "-ISB", str(CLI), *args],
            cwd=root,
            text=True,
            capture_output=True,
            input=json.dumps(data),
            timeout=30,
        )
        if (proc.returncode == 0) != (error is None) or (error and error not in proc.stderr):
            raise RuntimeError(f"Unexpected result for {args} · {proc.stdout} {proc.stderr}")
        return proc.stderr.strip() if error else proc.stdout.strip()

    def save(name, data):
        (root / name).write_text(json.dumps(data, indent=2), encoding="utf-8")

    (root / ".git").mkdir()
    shared = root / "pricing.py"
    shared.write_text(FAULT)
    for entry in ("receipt.py", "preview.py"):
        (root / entry).write_text(CLIENT)
    run(
        "record",
        data=[
            dict(
                op="agree",
                id="G1",
                text="Explain the discount shown to the customer",
                source="Example brief",
            ),
            dict(
                op="issue",
                id="Q1",
                path="Pricing/Attribution",
                problem="Voucher shown as membership",
                source="Example ticket",
                scope="local",
                criteria=CRITERIA,
                accept=ACCEPT,
            ),
            dict(op="focus", id="Q1"),
            dict(
                op="try",
                id="T1",
                issue="Q1",
                method="Compare totals alone",
                result="All three amounts match",
                gap="Two discounts have the same amount",
                next="Check the reason independently",
                source="Fixture inspection",
            ),
        ],
    )
    print(run("cite", "T1"))
    for kind, data, amount, _ in CASES:
        output = subprocess.check_output(
            [sys.executable, "-SB", "receipt.py"], cwd=root, text=True, input=json.dumps(data), timeout=5
        )
        if json.loads(output)["amount"] != amount:
            raise RuntimeError(f"Unexpected amount for {kind}")
    print("1. Amount alone matches all three inputs.")
    save(
        "oracle.json",
        dict(
            source="Handwritten discount policy",
            cases=[
                dict(id=kind, kind=kind, input=data, expect=dict(amount=amount, reason=reason))
                for kind, data, amount, reason in CASES
            ],
        ),
    )
    plan = dict(
        issue="Q1",
        accept=ACCEPT,
        criteria=CRITERIA,
        scope="local",
        entry="receipt.py",
        targets=["pricing.py"],
        oracle="oracle.json",
    )
    save("plan.json", plan)
    review = json.loads(run("brief", "Q1", "--template"))
    review["use"][0].update(action="change", why="Equal amounts can mask a wrong reason", covers=["reason"])
    review.update(
        method="Trace discounts to their source",
        delta="Inspect both visible explanations",
        check="Compare each field with handwritten outcomes",
        contract="plan.json",
    )
    run("review", "Q1", data=review, error="preview.py")
    print("2. The plan omitted preview.py. Static analysis caught the shared caller.")
    save("plan.json", dict(plan, also=["preview.py"]))
    run("review", "Q1", data=review)
    verify = (
        "verify",
        "Q1",
        "--",
        sys.executable,
        "-SB",
        "receipt.py",
        "--",
        sys.executable,
        "-SB",
        "preview.py",
    )
    print("3.", run(*verify, error="reason"))
    run("close", "Q1", error="failed")
    shared.write_text(CORRECT)
    print("4.", run(*verify))
    run("close", "Q1")
    proof = json.loads(run("audit", "Q1"))
    if len(proof["cases"]) != 6 or proof["scope"] != "local":
        raise RuntimeError("Unexpected audit scope or case count")
    print("5. Audit confirmed six local observations across receipt and preview.")
    run("answer", "--turn", data=dict(prompt="Status?", draft="Q1 local acceptance passed."))
    run("answer", "--turn", data=dict(prompt="Status?", draft="Q1 live acceptance passed."), error="scope")
    shared.write_text(FAULT)
    print("6. Reintroduced the defect.", run("audit", "Q1", error="changed"))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="goal-straight-demo-") as tmp:
        main(Path(tmp).resolve())
