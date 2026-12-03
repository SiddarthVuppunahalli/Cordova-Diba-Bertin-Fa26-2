"""Fabricated metadata only. No repository verification or alert delivery."""

from copy import deepcopy
import json
from pathlib import Path

from insync.contracts.routing import AdmittedClaimReference, RepositoryPolicy, to_dict
from insync.orchestration import Orchestrator
from insync.orchestration.testing import (
    FakeClaimContext, FakeMembership, FakeRepositoryPolicies, InMemoryRoutingStore,
)


def main():
    payload = json.loads((Path(__file__).parent / "fixtures" / "routing-request.json").read_text())
    context = FakeClaimContext((AdmittedClaimReference(
        "0.1", "repository-demo", "claim-demo-1", "workspace-producer",
        "manifest-demo-1", "verification-demo-1", "local", ("evidence-demo-1",)),))
    policies = FakeRepositoryPolicies((RepositoryPolicy(
        "0.1", "policy-demo", "revision-1", "repository-demo", 70),))
    membership = FakeMembership((("repository-demo", "workspace-consumer"),))
    store = InMemoryRoutingStore()
    core = Orchestrator(context, policies, membership, store)

    print("InSync routing core: FABRICATED INPUTS / TEST DOUBLES / NON-DURABLE")
    print("No notifications are sent; no real repository facts are verified.\n")
    first = core.route(payload)
    print(f"threshold met: {first.status} ({len(first.alerts)} alert)")
    repeated = core.route(deepcopy(payload))
    print(f"duplicate: original decision and alerts reused = {repeated == first}")

    for label, score, affected, evidence in (
        ("below threshold", 40, ["workspace-consumer"], True),
        ("no affected workspace", 75, [], True),
        ("missing evidence", 75, ["workspace-consumer"], False),
        ("unauthorized recipient", 75, ["workspace-outsider"], True),
    ):
        candidate = deepcopy(payload)
        candidate["finding"]["idempotency_key"] = "finding-" + label.replace(" ", "-")
        candidate["risk_assessment"]["idempotency_key"] = "risk-" + label.replace(" ", "-")
        candidate["risk_assessment"]["score"] = score
        candidate["finding"]["affected_workspace_ids"] = affected
        if not evidence:
            candidate["finding"]["evidence"] = []
        decision = core.route(candidate)
        print(f"{label}: {decision.status} / {decision.reason_code}")

    print("\nExample local decision (including alert and provenance):")
    print(json.dumps(to_dict(first), indent=2))


if __name__ == "__main__":
    main()
