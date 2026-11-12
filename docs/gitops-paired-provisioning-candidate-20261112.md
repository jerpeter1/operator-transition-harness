# Candidate subsequent-attempt provisioning protocol

This is a proposed change for a subsequent fresh attempt. It is not applied to
the running November12 test and is not evidence of a pass or a demonstrated cure.

The fresh-run plan requires a qualified SNO,600 healthy baseline samples before
first addition-specific work, both fresh additions, exact-three platform/database
qualification, supported topology confirmation and final verification within the
original1800-second clock, and complete two-hour HTTP/resource observation.
The current harness adds an intermediate stable-two-node/all-operators gate.
The two-node-toolbox reference starts both additions before joint qualification:
`deploy/openshift-clusters/roles/mutable-topology/sno-to-3node/tasks/main.yml` and
`tasks/boot-nodes.yml`. Pair provisioning would align that sequencing with the
reference; it would not change final acceptance criteria.

A distinct batch entry point should validate the immutable marker and accepted
600-sample baseline, fresh exact-one SNO/platform/voter and pinned fixture proofs,
both retained/off domains and identities, both staged ISO hashes/bindings, all new
paths absent, owned storage, unchanged old disks/NVRAM, original observer process
ownership and time budget, native timer and combined memory headroom. Combined
memory admission must reserve both16-GiB additions plus the4-GiB host floor.
A durable exclusive pair intent must precede disk/NVRAM/domain/boot mutations.
Both per-node results and any partial failure must bind that intent; an ambiguous
or partial attempt must never authorize a blind retry. After both boots, retain
current identity-bound native certificate enrollment and serving-leaf consumption,
then unchanged exact-three/no-learners/healthy-voters/platform/fixture gates.

Current `boot_added.py` per-index preconditions and guest state transitions encode
serial provisioning, including a fresh exact-two platform/voter receipt before
index2. Do not bypass them by relabeling one-node evidence as two-node evidence.
Implement a separately named pair validator/state model; retain the existing path
for replay and audit. Tests must cover valid pair admission, combined resource
budget, both off→running states, and refusal before mutation for either identity,
path, ISO, marker/plan, baseline, receipt age, resource, ownership, timer or clock
mismatch. Existing pair/individual intents and partial outcomes must refuse retry.
Regression tests must retain rejection of degraded final platform, fewer than
three healthy voters, learners, candidate-only topology, or incomplete HTTP.

The present API fallback is not evidence that a third node would cure it.
The exact running API operator image identifies source commit
`cc0ed4791d5802e613e33e89b97c9b18b1786a8a`; its vendored installer controller uses
fallback delay `10minutes * 2^lastFallbackCount`, capped at2hours. Recorded
lastFallbackCount1 and failure18:20:28 imply earliest retry18:40:28UTC. This is a
source-backed scheduling inference, not proof of retry or recovery. See
[the exact controller source](https://github.com/openshift/cluster-kube-apiserver-operator/blob/cc0ed4791d5802e613e33e89b97c9b18b1786a8a/vendor/github.com/openshift/library-go/pkg/operator/staticpod/controller/installer/installer_controller.go#L512).
The live gate remains unchanged while bounded read-only observation continues.

An admission-only pure validator now exists in
`lab/fresh-retained-run/pair_admission.py`, with12 focused tests passing. It
requires explicit paired-v1 plan opt-in, initial exact-one proofs, fresh combined
memory admission, both retained/off identities and absent paths, media metadata
bindings and absent prior artifacts. It validates caller-supplied observations;
it does not inspect live state, verify actual ISO bytes, create a durable pair
intent, boot guests or recover partial failure. Those integration steps and run
isolation remain required before any future execution. The current live plan
without paired-v1 cannot opt in accidentally. Serial boot guards are unchanged.
