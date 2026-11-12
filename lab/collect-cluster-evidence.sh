#!/usr/bin/env bash
# Read-only capture. Run on the hypervisor with the intended KUBECONFIG set.
set -euo pipefail
umask 077
: "${KUBECONFIG:?Set KUBECONFIG for the lab cluster}"
evidence_dir=${1:?Usage: collect-cluster-evidence.sh NEW_OUTPUT_DIRECTORY}
if [[ -e "$evidence_dir" ]]; then
  echo 'Refusing to overwrite an existing evidence directory' >&2
  exit 2
fi
mkdir -p "$evidence_dir"
printf 'resource\tstarted_utc\tfinished_utc\texit_code\n' > "$evidence_dir/capture.tsv"
capture() {
  local name=$1
  shift
  local started finished code=0
  started=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  oc --request-timeout=30s "$@" > "$evidence_dir/$name.json" 2> "$evidence_dir/$name.stderr" || code=$?
  finished=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  printf '%s\t%s\t%s\t%s\n' "$name" "$started" "$finished" "$code" >> "$evidence_dir/capture.tsv"
  if [[ "$code" != 0 ]]; then
    # A failed capture is absent evidence, not an empty healthy resource list.
    mv "$evidence_dir/$name.json" "$evidence_dir/$name.partial"
  fi
}
capture client-version version --client -o json
capture nodes get nodes -o json
capture infrastructure get infrastructure cluster -o json
capture configoperator get configs.operator.openshift.io cluster -o json
capture clusterversion get clusterversion version -o json
capture clusteroperators get clusteroperators -o json
capture featuregates get featuregate cluster -o json
capture network get network.config.openshift.io cluster -o json
capture machineconfigpools get machineconfigpools -o json
capture csv get clusterserviceversions -A -o json
capture subscriptions get subscriptions -A -o json
capture catalogsources get catalogsources -A -o json
capture installplans get installplans -A -o json
capture operatorgroups get operatorgroups -A -o json
capture deployments get deployments -A -o json
capture replicasets get replicasets.apps -A -o json
# Version/configuration evidence for the five selected operators. Missing CRDs
# remain failed captures; their absence is never a passing operator result.
capture hyperconvergeds get hyperconvergeds.hco.kubevirt.io -A -o json
capture kubevirts get kubevirts.kubevirt.io -A -o json
capture lvmclusters get lvmclusters.lvm.topolvm.io -A -o json
capture lvmvolumegroups get lvmvolumegroups.lvm.topolvm.io -A -o json
capture lvmvolumegroupnodestatuses get lvmvolumegroupnodestatuses.lvm.topolvm.io -A -o json
capture sriovoperatorconfigs get sriovoperatorconfigs.sriovnetwork.openshift.io -A -o json
capture sriovnetworknodestates get sriovnetworknodestates.sriovnetwork.openshift.io -A -o json
capture sriovnetworknodepolicies get sriovnetworknodepolicies.sriovnetwork.openshift.io -A -o json
capture localvolumes get localvolumes.local.storage.openshift.io -A -o json
capture localvolumesets get localvolumesets.local.storage.openshift.io -A -o json
capture localvolumediscoveries get localvolumediscoveries.local.storage.openshift.io -A -o json
capture localvolumediscoveryresults get localvolumediscoveryresults.local.storage.openshift.io -A -o json
capture argocds get argocds.argoproj.io -A -o json
capture applications get applications.argoproj.io -A -o json
capture statefulsets get statefulsets.apps -A -o json
capture services get services -A -o json
capture endpointslices get endpointslices.discovery.k8s.io -A -o json
capture leases get leases.coordination.k8s.io -A -o json
capture storageclasses get storageclasses -o json
capture persistentvolumes get persistentvolumes -o json
capture persistentvolumeclaims get persistentvolumeclaims -A -o json
capture workloads get pods -A -o json
capture disruptionbudgets get poddisruptionbudgets -A -o json
capture events get events -A -o json
printf 'Capture complete: %s\nReview capture.tsv for missing evidence. No test verdict is inferred.\n' "$evidence_dir"
