# Resumed GitOps run source — November 12, 2026

This is run-specific source for resuming the retained gobase fixture, joining the two authorized nodes with native credentials, and exercising the pinned topology command. It is delivered through private PR 1; no source ZIP or raw evidence is included.

## GitOps and HTTP source coverage

This bundle also contains the source steps for validating the private runtime, repeating the pinned GitOps-02 drift check, qualifying HA ingress, running the separate GitOps-03 HA enablement observation, and starting/finalizing its HTTP observation. The separate HA probe does not reset or replace the original two-hour window; await-completed-http.py waits for that original owned process to finish naturally. The live resumed GitOps-03 case was observed on November12; its independently summarized results are in the resumed qualification report under docs/. This source bundle contains no raw HA result receipt. Keep any runtime evidence and results in the private run directory.

The source uses the reviewed private plan, retained cluster/guest identities, original installation media, and separate `attempt-20261112` observer paths. It deliberately refuses collisions and unsafe reinstallation. Do not run fresh installation or first-node provisioning against the retained first guest. `boot-added-node.py` permits only the second, previously absent addition.

The original November 11 observation was interrupted. Its first provisioning mutation remains recorded, and the resumed event record explicitly carries that interruption. This source does not manufacture coverage across the shutdown or convert earlier failed/incomplete results into passes. The resumed observer began while only the retained SNO was registered and the first added guest was off.

## Private runtime bindings

The strict `remote.py` adapter is reused from the fresh-run source bundle. Set `GITOPS_PROJECT_ROOT` and `GITOPS_RUN_DIR` to the existing absolute workspace/private-run directories. Supply the owner-only `ssh-binding.json`, pinned known-hosts file and existing SSH identity as described in the fresh-run README; none is in this source delivery. The actual run used the retained, pinned private transport and did not weaken SSH. This reusable binding adapter itself has compilation/source checks but was not substituted into the live transport mid-run.

Copy the separately reviewed `lab/approve-native-node-csr.py` into the private runtime beside `common.py` before invoking it. It defaults to dry-run. Only the explicitly authorized two-node standard method may use `--approve`; the original independent-key approver remains unchanged. The separate serving path verifies current guest/process/journal provenance, exact Node identity and addresses, issued client chain trust and installation, and request UID/spec/resourceVersion. Public certificate collection stops at the private-key header.

## Execution boundaries

1. Start only the retained smaller host, preserve its timer, and resume the SNO after identity checks. Wait for automatic startup recovery and fresh platform/etcd/GitOps qualification.
2. Start a separate trusted HTTP/resource observation and accept its first 600 expected samples before resuming the retained first guest. Preserve earlier failed startup captures and interrupted observations.
3. Verify and approve only current native requests for each new node, then verify each issued serving leaf over trusted TLS. Require stable two-node platform/exact etcd health before staging and booting the final addition.
4. Require full three-node prerequisites, exactly three healthy voting endpoints and unchanged pinned non-HA GitOps. Routing qualification selects each healthy API backend temporarily, validates command replies and actual states, restores all backends, and verifies configuration bytes unchanged.
5. Preview the supported topology command without confirmation. `confirm-topology.py` fsyncs an exclusive UTC marker and the immutable original deadline before its single `--confirm`. Inspect actual state after uncertain transport; never rerun to reset the clock. The watcher rejects a candidate first observed after 1,800 seconds.
6. Keep raw probes and captures private. No automatic drain repair, forced uncordon, manual topology status patch, certificate-key replacement, or later recovery may be folded into a baseline pass. Capture final evidence before owned observers and compute are stopped gracefully.

`SOURCE-HASHES.txt` records the delivered Python source bytes. Scripts expecting a private receipt are stateful run steps, not a generic unattended installer. No current credentials or private binding files are published.

Run the offline routing helper regression with `python3 -m unittest lab/resumed-gitops-run/test_qualify_routing.py` from the repository root. It extracts only the embedded backend-state helpers from the routing source and supplies fixture data; it does not load the private runtime adapter or contact the lab.
