"""Small seeded exercises for failure modes the organizer data cannot express.

Each builds synthetic state in memory, applies a fault and checks the outcome. They prove the
recovery logic and the checks, not that any backup product can restore a real system.
"""

from datetime import date
from hashlib import sha256
import math
import random
import sqlite3

SEED = 10


def check(name: str, passed: bool, detail: str = "") -> dict:
    return {"name": name, "passed": bool(passed), "detail": detail}


def outcome(checks: list[dict], blocked: str | None = None, **facts) -> dict:
    status = "BLOCKED" if blocked else ("PASSED" if all(c["passed"] for c in checks) else "FAILED")
    return {"status": status, "blocker": blocked, "checks": checks, "facts": facts}


def ledger(rng) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE tx(id INTEGER PRIMARY KEY, account TEXT NOT NULL, cents INTEGER NOT NULL)")
    for number in range(1, 21):
        amount = rng.randrange(100, 10_000)
        db.execute("INSERT INTO tx VALUES (?,?,?)", (number, f"A{number % 4}", amount))
    db.commit()  # backup() would wait forever on an open transaction
    return db


def rows(db) -> dict[int, tuple]:
    return {row[0]: row[1:] for row in db.execute("SELECT * FROM tx")}


def record_deletion(failure: bool) -> dict:
    """Selective recovery of deleted records that keeps later legitimate transactions."""
    live = ledger(random.Random(SEED))
    saved = sqlite3.connect(":memory:")
    live.backup(saved)
    expected = rows(saved)
    live.execute("INSERT INTO tx VALUES (21,'A1',500)")
    live.execute("INSERT INTO tx VALUES (22,'A2',700)")
    live.execute("DELETE FROM tx WHERE account='A3'")
    deleted = sorted(set(expected) - set(rows(live)))
    if failure:
        return outcome([check("Change log identifies the deleted keys", False, "No change log or manifest")],
                       "No change log: only a whole rollback is possible, which loses transactions 21 and 22.")
    rollback_loses = sorted(set(rows(live)) - set(expected))
    live.executemany("INSERT INTO tx VALUES (?,?,?)", [(key, *expected[key]) for key in deleted])
    after = rows(live)
    return outcome([
        check("Deleted records are back", all(after.get(k) == expected[k] for k in deleted), str(deleted)),
        check("Later legitimate transactions kept exactly once", {21, 22} <= set(after)),
        check("Unrelated rows unchanged", all(after[k] == v for k, v in expected.items())),
        check("Totals reconcile", sum(v[1] for v in after.values()) == sum(v[1] for v in expected.values()) + 1200),
    ], whole_rollback_would_lose=rollback_loses, selectively_restored=len(deleted))


def payment_replay(failure: bool) -> dict:
    """Crash between commit and acknowledgement, then replay."""
    queue = [(f"PAY-{n:03d}", 100 * n) for n in range(1, 9)]
    posted: list[tuple[str, int]] = queue[:5]
    acknowledged = 4  # the fifth payment committed but was never acknowledged
    seen = set() if failure else {key for key, _ in posted}
    for key, amount in queue[acknowledged:]:
        if key not in seen:
            posted.append((key, amount))
            seen.add(key)
    ids = [key for key, _ in posted]
    return outcome([
        check("No duplicate postings", len(ids) == len(set(ids))),
        check("No missing postings", set(ids) == {key for key, _ in queue}),
        check("Control total matches", sum(a for _, a in posted) == sum(a for _, a in queue)),
    ], replayed_from_offset=acknowledged, idempotency_keys=not failure)


def log_chain(failure: bool) -> dict:
    """Point-in-time recovery needs a base backup and an unbroken log sequence."""
    base, target = 100, 108
    segments = [101, 102, 103, 104, 106, 107, 108] if failure else list(range(101, 111))
    reached = base
    while reached + 1 in segments and reached < target:
        reached += 1
    checks = [check("Base backup present", True),
              check("Log sequence continuous to the target", reached == target, f"reached {reached} of {target}")]
    return outcome(checks, None if reached == target else f"Log segment {reached + 1} is missing.",
                   last_recoverable=reached, requested=target, transactions_lost_by_fallback=target - reached)


def identity(failure: bool) -> dict:
    """Recovered sign-in must allow the right user and refuse the wrong one."""
    groups = {"operator": {"restore"}, "viewer": set()}
    members = {"demo-ops": "operator", "demo-view": "operator" if failure else "viewer"}
    allowed = "restore" in groups[members["demo-ops"]]
    refused = "restore" not in groups[members["demo-view"]]
    return outcome([
        check("Authorised user can act", allowed), check("Unauthorised user is refused", refused),
        check("Dependent services may proceed", allowed and refused),
    ])


def pod_loss(failure: bool) -> dict:
    """A replaced pod can run while the customer journey stays blocked."""
    dependencies = {"WL001": "available", "WL009": "unavailable" if failure else "available"}
    usable = all(state == "available" for state in dependencies.values())
    checks = [check("Durable data intact", True), check("Replacement pod running", True),
              check("Synthetic sign-in", dependencies["WL009"] == "available"),
              check("Known balance lookup", usable, "" if usable else "skipped: sign-in unavailable")]
    return outcome(checks, None if usable else "WL009 Identity Services is unavailable.",
                   process_state="running", service_state="usable" if usable else "blocked",
                   backup_transfer_bytes=0, dependency_states=dependencies)


def vm_loss(failure: bool) -> dict:
    """Booting a rebuilt VM is separate from a user opening their file."""
    original = random.Random(SEED).randbytes(4096)
    recovered = original[:-1] + b"\x00" if failure else original
    disk_gb, free_gb = 40, 100
    return outcome([
        check("Destination storage fits the disk", disk_gb <= free_gb), check("VM boots", True),
        check("Profile file hash matches", sha256(recovered).digest() == sha256(original).digest()),
    ], disk_gb=disk_gb, free_gb=free_gb)


def ledger_gap(failure: bool) -> dict:
    """Contiguous identifiers and balanced postings, beyond the database being up."""
    entries = [(n, side, 250) for n in range(1, 11) for side in (1, -1)]
    if failure:
        entries = [e for e in entries if not (e[0] == 6 and e[1] == -1) and e[0] != 8]
    ids = sorted({n for n, _, _ in entries})
    return outcome([
        check("Identifiers are contiguous", ids == list(range(1, 11))),
        check("Postings balance", sum(side * cents for _, side, cents in entries) == 0),
    ])


def index_split(failure: bool) -> dict:
    """An archive and its index restored separately must still agree."""
    images = {f"CHQ-{n}": f"synthetic image {n}".encode() for n in range(1, 6)}
    index = {key: sha256(value).hexdigest() for key, value in images.items()}
    if failure:
        images["CHQ-3"] = b"older version"
        del images["CHQ-5"]
    broken = [k for k, digest in index.items() if k not in images or sha256(images[k]).hexdigest() != digest]
    return outcome([check("Every index entry resolves to the expected image", not broken, ", ".join(broken))])


def reference_data(failure: bool) -> dict:
    """Screening reference data must be authentic and fresh enough, not merely present."""
    payload = b"synthetic screening list v7"
    signature = sha256(payload).hexdigest()
    published = date(2026, 10, 1) if failure else date(2026, 11, 24)
    age = (date(2026, 11, 25) - published).days
    return outcome([check("Signature matches", sha256(payload).hexdigest() == signature),
                    check("Age within 7 days", age <= 7, f"{age} days")], age_days=age)


def certificate(failure: bool) -> dict:
    """Restored files and database, but mutual TLS fails on an expired synthetic certificate."""
    expires, now = (date(2026, 11, 20) if failure else date(2027, 3, 1)), date(2026, 11, 25)
    valid = expires > now
    return outcome([check("Data restored", True), check("Service certificate valid", valid, str(expires)),
                    check("Service-to-service call", valid)],
                   None if valid else "The synthetic service certificate expired. Renew it before reconnecting.")


def settlement(failure: bool) -> dict:
    """Technical recovery inside RTO can still miss a business cut-off."""
    ready, rto, cutoff = 100, 120, (90 if failure else 150)
    return outcome([check("Within RTO", ready <= rto), check("Before settlement cut-off", ready <= cutoff)],
                   ready_min=ready, rto_min=rto, cutoff_min=cutoff,
                   result="RTO_MET_DEADLINE_MISSED" if failure else "BOTH_MET")


def third_party(failure: bool) -> dict:
    """Internal systems recovered while an external provider is still down."""
    provider_up = not failure
    return outcome([check("Internal services validated", True), check("External provider reachable", provider_up)],
                   None if provider_up else "No safe fallback is declared for the external provider.",
                   internal="READY", business="READY" if provider_up else "DEGRADED")


def backup_anomaly(failure: bool) -> dict:
    """Entropy and size-change signals. Advisory only: they never change a trust decision."""
    rng = random.Random(SEED)
    normal = (b"account,balance\nDEMO-001,250.00\n" * 128)
    current = rng.randbytes(len(normal)) if failure else normal.replace(b"250.00", b"260.00", 1)
    before, after = entropy(normal), entropy(current)
    changed = sum(a != b for a, b in zip(normal, current)) / len(normal)
    return outcome([check("Entropy rose by less than 2 bits per byte", after - before < 2, f"{before:.2f} to {after:.2f}"),
                    check("Less than half of the bytes changed", changed < 0.5, f"{changed:.0%}")],
                   advisory_only=True)


def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = [0] * 256
    for byte in data:
        counts[byte] += 1
    return -sum(c / len(data) * math.log2(c / len(data)) for c in counts if c)


DRILLS = {
    "record-deletion": record_deletion, "payment-replay": payment_replay, "log-chain": log_chain,
    "identity": identity, "pod-loss": pod_loss, "vm-loss": vm_loss, "ledger-gap": ledger_gap,
    "index-split": index_split, "reference-data": reference_data, "certificate": certificate,
    "settlement-deadline": settlement, "third-party": third_party, "backup-anomaly": backup_anomaly,
}


def catalogue() -> list[dict]:
    return [{"name": name, "description": fn.__doc__} for name, fn in DRILLS.items()]


def run_drill(name: str, variant: str) -> dict:
    result = DRILLS[name](variant == "failure")
    return {"name": name, "variant": variant, "seed": SEED, "evidence": "SIMULATED_IN_MEMORY", **result}
