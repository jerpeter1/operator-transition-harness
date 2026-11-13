# Fresh GitOps transition run: baseline qualified, enrollment gate unresolved

Recorded through November 12, 2026, 00:34 UTC (November 11 local working day). The original continuous GITOPS-01 case remains incomplete. The topology confirmation command has not been invoked, so its 1,800-second convergence clock has not started.

## Verified fresh baseline

The new single-node Agent installation completed at **23:26:49 UTC, exit 0**. Full platform prerequisite snapshots passed at 23:27:54 UTC before GitOps setup, after GitOps setup at 23:32:56 UTC, and again at **23:44:20 UTC immediately before node addition**. The checks include the pinned completed release, healthy platform operators and machine configuration, one fresh Ready schedulable control plane without pressure conditions, OVN, the required feature set and MutableTopology, and SingleReplica topology. The new cluster/node identities were checked against the separate new domain plan and distinguished from the retained cluster.

- Platform: `5.1.0-0.nightly-2026-11-04-060553`, release digest `sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c`.
- GitOps: exact `openshift-gitops-operator.v1.22.3` bundle and operator image; a dedicated immutable catalog was used without changing the default catalogs. This remains the authorized exploratory nightly configuration; declared product support is unestablished.
- Application: revision `96585cb6460c3f85142197a808fe51c577525e97`, immutable HTTP image, expected body digest `caca1e3d4ec63e9e388b25784ad9af21e7ce341bbb0054b86f8b7cb3daf1d34c`, Synced/Healthy, restricted-v2, positive arbitrary UID. The ArgoCD configuration remains non-HA.
- Etcd: one voter, no learners, one exact healthy member endpoint verified before expansion.

The continuous trusted-TLS HTTP probe began at **23:32:58 UTC** with a planned 7,200-second observation window. Its first complete ten-minute baseline contained **600 expected samples, all successful, zero missing or duplicate slots, and zero content mismatches**. Maximum sample-start gap was 1.000744 seconds. This is sampled baseline evidence, not an outage SLA or a transition verdict. The broader probe was intentionally stopped at 00:31:10 UTC while the enrollment-policy decision remained unresolved. It recorded **3,493 successful requests, zero failures, zero content mismatches and zero missed scheduled slots**. Its planned 7,200-second window was **incomplete**; the summary records interruption explicitly. No completed transition interval is established.

## Node addition and current gate

The first provisioning mutation was recorded at **23:47:52 UTC**. The first added control-plane guest booted at **23:47:58 UTC** from its uniquely staged, guarded offline installation image. The new guest has an independent disk, firmware state, UUID, MAC and serial log. Native SSH host keys were bound through trusted per-domain serial evidence, then strict SSH confirmed its current boot and planned identity. The retained cluster's three guests remain offline; its disks and network definitions were preserved. No second added guest has been created.

At the latest enrollment observation, **only the original fresh SNO was registered**. The new guest's native client certificate request remained pending. Its trusted local kubelet journal identifies the request, producer process and boot; the CSR signature and intended subject were checked. However, the effective configuration enables certificate rotation, and this pinned implementation retains the pending key in memory until signing. The actual certificate directory is absent. An independently obtained guest SPKI pin has therefore **not** been established.

The existing independent-key enrollment guard is still enforced. **No operator-directed CSR approval, key replacement, credential recovery, kubelet restart, broad approval, or guard exception was performed.** A user decision has been requested about standard native enrollment for these two specific new lab nodes using verified identity, local submission logs, subject and signature checks. That question is pending; it must not be treated as approval.

The source distinction is material: trusted SSH identifies the guest, while a CSR's self-signature proves possession of its key without independently linking that key to the guest. The API-derived public-key fingerprint is retained only as a review identifier, never relabeled as an independent pin.

## Observation and operational scope

Read-only resource monitoring and the same continuous HTTP process were active before the first node provisioning mutation. The latest observed host reserve was above the 4-GiB floor, with no recorded floor breach. These are bounded measurements, not full combined-operator stress capacity or host-failure HA qualification. Guest PSI files are unavailable under the current kernel settings; that limitation was recorded without changing boot settings.

A finite internal API/MCS connectivity lease was added during fixture preparation. It changes only the same private lab endpoints, retains prior runtime rules, leaves all permanent/public settings unchanged, and expires before the run's graceful-stop deadline. TLS verification remains enabled. The smaller host and native auto-stop timer are preserved. Before parking, a fresh prerequisite snapshot passed at 00:29:35 UTC and one exact healthy etcd voter was verified at 00:29:25 UTC. Both guests had finished OS installation. The two fresh guests shut down cleanly, all three retained guests remained off, and AWS **stopped** was verified at **00:34:55 UTC**. There was no forced shutdown. Raw observation files were collected privately before cloud shutdown; the resource observer and deadline guard finished. The original planned probe window and full GITOPS-01 sequence must not be represented as completed.

Full GITOPS-01 requires completion of observed node enrollment, three healthy voting members, the supported topology invocation and its original deadline, unchanged GitOps configuration/revision, convergence evidence, and workload observations across the complete sequence. None of the baseline results substitutes for those remaining steps.

The earlier three-node fixture's [qualification results](gitops-qualification-results-20261111.md), including its failed topology deadline and assisted corrections, remain separate. The earlier GITOPS-02 and GITOPS-03 observations have not been converted into a fresh GITOPS-01 pass.

Raw receipts, serial logs, certificate metadata, runtime identifiers, and probe records remain private. Source is delivered through the existing private draft PR without source ZIP uploads. [Dashboard](https://operator-lab-progress.red-hat-ente-1378.chatgpt.site) records the qualified baseline and the enrollment decision gate. Jira's latest comment remains pending because the authenticated desktop is locked.

Run-specific execution source is included under `lab/fresh-gitops-run/`, with hashes linking 27 copied scripts to the private run originals. Its strict transport adapter uses a separate private SSH binding; no host address, credential or raw receipt is included. Compilation and source-hash checks passed. This source does not implement a certificate-policy bypass or establish completion of the blocked enrollment.

## Resume boundary

The enrollment decision remains unanswered after three goal turns. Resume requires that decision or independently established native key evidence. Preserve this interrupted attempt and its original first-mutation record. Revalidate the retained SNO and credentials, begin a new named observation attempt before any further node boot or enrollment action, and preserve prior samples. Do not reinstall the retained guests, approve abandoned requests, reset the earlier failed transition clock, or claim continuity across the parked interval. Unissued in-memory request keys do not survive shutdown; assess a fresh live request after resumption. The SNO public client-certificate validity was recorded privately for startup checks.

A sanitized [closed-attempt result](gitops-fresh-blocked-results-20261111.json) records the exact final counts, incomplete planned window, sampled resource scope and stopped compute state.
