import copy
import importlib.util
from pathlib import Path
import unittest
s = importlib.util.spec_from_file_location('ha', Path(__file__).with_name('check-gitops-ha.py'))
m = importlib.util.module_from_spec(s); s.loader.exec_module(m)


def fixture():
    def obj(kind, name, uid): return {'kind': kind, 'metadata': {'name': name, 'namespace': m.NAMESPACE, 'uid': uid, 'generation': 1}}
    argo = obj('ArgoCD', m.NAME, 'argo'); argo.update(spec={'ha': {'enabled': False}, 'server': {'route': {'enabled': False}}}, status={'phase': 'Available', 'redis': 'Running'})
    after = copy.deepcopy(argo); after['spec']['ha']['enabled'] = True
    owner = {'kind': 'ArgoCD', 'name': m.NAME, 'uid': 'argo', 'controller': True}
    app = obj('Application', 'operator-lab-http', 'app'); app.update(spec={'source': {'targetRevision': m.REVISION}}, status={'sync': {'status': 'Synced', 'revision': m.REVISION}, 'health': {'status': 'Healthy'}, 'reconciledAt': '2026-11-11T22:00:30Z'})
    sts = obj('StatefulSet', m.NAME+'-redis-ha-server', 'sts'); sts['metadata']['ownerReferences'] = [owner]; sts.update(spec={'replicas': 3, 'template': {'spec': {'affinity': {'podAntiAffinity': {'requiredDuringSchedulingIgnoredDuringExecution': [{'topologyKey': 'kubernetes.io/hostname', 'labelSelector': {'matchLabels': {'app.kubernetes.io/name': m.NAME+'-redis-ha'}}}]}}}}}, status={'observedGeneration': 1, 'replicas': 3, 'readyReplicas': 3, 'updatedReplicas': 3})
    proxy = obj('Deployment', m.NAME+'-redis-ha-haproxy', 'proxy'); proxy['metadata']['ownerReferences'] = [owner]; proxy.update(spec={'replicas': 3, 'selector': {'matchLabels': {'app.kubernetes.io/name': m.NAME+'-redis-ha-haproxy'}}}, status={'observedGeneration': 1, 'replicas': 3, 'readyReplicas': 3, 'updatedReplicas': 3, 'availableReplicas': 3})
    proxy_selector = {'app.kubernetes.io/name': m.NAME+'-redis-ha-haproxy'}
    proxy_rs = obj('ReplicaSet', m.NAME+'-redis-ha-haproxy-abc123', 'proxy-rs')
    proxy_rs['metadata']['ownerReferences'] = [{'kind': 'Deployment', 'name': proxy['metadata']['name'], 'uid': 'proxy', 'controller': True}]
    proxy_rs.update(spec={'selector': {'matchLabels': {**proxy_selector, 'pod-template-hash': 'abc123'}}}, status={'replicas': 3, 'readyReplicas': 3})
    nodes, pods = [], []
    for i in range(3):
        nodes.append({'metadata': {'name': 'node'+str(i), 'labels': {'kubernetes.io/hostname': 'host'+str(i)}}, 'status': {'conditions': [{'type': 'Ready', 'status': 'True'}]}})
        pod = obj('Pod', 'redis-'+str(i), 'redis'+str(i)); pod['metadata'].update(labels={'app.kubernetes.io/name': m.NAME+'-redis-ha'}, ownerReferences=[{'uid': 'sts', 'controller': True}]); pod.update(spec={'nodeName': 'node'+str(i)}, status={'phase': 'Running', 'conditions': [{'type': 'Ready', 'status': 'True'}], 'containerStatuses': [{'ready': True}]}); pods.append(pod)
    haproxy_pods = []
    for i in range(3):
        pod = obj('Pod', 'haproxy-'+str(i), 'haproxy'+str(i)); pod['metadata']['labels'] = {**proxy_selector, 'pod-template-hash': 'abc123'}
        pod['metadata']['ownerReferences'] = [{'kind': 'ReplicaSet', 'name': proxy_rs['metadata']['name'], 'uid': 'proxy-rs', 'controller': True}]
        pod.update(spec={'nodeName': 'node'+str(i)}, status={'phase': 'Running', 'conditions': [{'type': 'Ready', 'status': 'True'}], 'containerStatuses': [{'ready': True}]}); haproxy_pods.append(pod)
    names = [m.NAME+'-redis-ha', m.NAME+'-redis-ha-haproxy']
    services = []
    for name in names:
        service = obj('Service', name, name); service['metadata']['ownerReferences'] = [owner]
        label = m.NAME + ('-redis-ha' if name == m.NAME+'-redis-ha' else '-redis-ha-haproxy')
        service['spec'] = {'selector': {'app.kubernetes.io/name': label}}; services.append(service)
    slices = []
    for name in names:
        eps = []
        for i in range(3):
            if name == m.NAME+'-redis-ha':
                target = {'kind': 'Pod', 'namespace': m.NAMESPACE, 'name': 'redis-'+str(i), 'uid': 'redis'+str(i)}
            else:
                target = {'kind': 'Pod', 'namespace': m.NAMESPACE, 'name': 'haproxy-'+str(i), 'uid': 'haproxy'+str(i)}
            eps.append({'conditions': {'ready': True}, 'targetRef': target})
        slices.append({'metadata': {'namespace': m.NAMESPACE, 'labels': {'kubernetes.io/service-name': name}, 'ownerReferences':[{'kind':'Service','uid':name}]}, 'endpoints': eps})
    before_app = copy.deepcopy(app); before_app['status']['reconciledAt'] = '2026-11-11T21:59:30Z'
    return {'patch_started_utc': '2026-11-11T22:00:00Z', 'patch_finished_utc': '2026-11-11T22:00:01Z', 'capture_started_utc': '2026-11-11T22:00:31Z', 'capture_finished_utc': '2026-11-11T22:00:32Z', 'patch_exit_code': 0, 'interventions': [], 'before_argocd': argo, 'patched_argocd': copy.deepcopy(after), 'after_argocd': after, 'nodes': {'items': nodes}, 'statefulset': sts, 'redis_pods': {'items': pods}, 'haproxy_deployment': proxy, 'replicasets': {'items': [proxy_rs]}, 'haproxy_pods': {'items': haproxy_pods}, 'services': {'items': services}, 'endpointslices': {'items': slices}, 'application': app, 'before_application': before_app}


class HAObservationTests(unittest.TestCase):
    def test_qualified_ha_behavior(self):
        r=m.evaluate(fixture()); self.assertEqual(r['failures'], []); self.assertEqual(r['elapsed_seconds'],32); self.assertEqual(r['availability_verdict'],'Not graded')

    def test_rejects_ready_replicas_on_same_host(self):
        d=fixture();d['redis_pods']['items'][2]['spec']['nodeName']='node1';self.assertTrue(m.evaluate(d)['failures'])

    def test_rejects_unrelated_ready_pod(self):
        d=fixture();d['redis_pods']['items'][2]['metadata']['ownerReferences'][0]['uid']='other';self.assertTrue(m.evaluate(d)['failures'])

    def test_rejects_weak_evidence(self):
        for mutation in ['endpoint','application','future-application','baseline-application','spec','recovery','affinity','generation','endpoint-owner','endpoint-pod','endpoint-kind','statefulset-owner','proxy-owner','proxy-selector','service-owner','proxy-endpoint','proxy-endpoint-namespace','foreignRS','foreignDeployment','mismatchinghash','missinghash']:
            with self.subTest(mutation=mutation):
                d=fixture()
                if mutation=='endpoint':d['endpointslices']['items'][0]['endpoints'][2]['conditions']['ready']=False
                elif mutation=='application':d['application']['status']['reconciledAt']='2026-11-11T21:59:59Z'
                elif mutation=='future-application':d['application']['status']['reconciledAt']='2026-11-11T22:00:35Z'
                elif mutation=='baseline-application':d['before_application']['status']['health']['status']='Degraded'
                elif mutation=='spec':d['after_argocd']['spec']['server']['route']['enabled']=True
                elif mutation=='recovery':d['interventions']=['controller restart']
                elif mutation=='affinity':d['statefulset']['spec']['template']['spec']['affinity']['podAntiAffinity']={}
                elif mutation=='generation':d['statefulset']['status']['observedGeneration']=0
                elif mutation=='endpoint-owner':d['endpointslices']['items'][0]['metadata']['ownerReferences'][0]['uid']='other-service'
                elif mutation=='endpoint-pod':d['endpointslices']['items'][0]['endpoints'][0]['targetRef']['uid']='unrelated-pod'
                elif mutation=='endpoint-kind':d['endpointslices']['items'][0]['endpoints'][0]['targetRef']['kind']='Service'
                elif mutation=='statefulset-owner':d['statefulset']['metadata']['ownerReferences'][0]['uid']='other-argo'
                elif mutation=='proxy-owner':d['haproxy_deployment']['metadata']['ownerReferences'][0]['uid']='other-argo'
                elif mutation=='proxy-selector':d['haproxy_deployment']['spec']['selector']['matchLabels']['app.kubernetes.io/name']='other'
                elif mutation=='service-owner':d['services']['items'][0]['metadata']['ownerReferences'][0]['uid']='other-argo'
                elif mutation=='proxy-endpoint':d['endpointslices']['items'][1]['endpoints'][0]['targetRef']['uid']='unrelated-pod'
                elif mutation=='proxy-endpoint-namespace':d['endpointslices']['items'][1]['endpoints'][0]['targetRef']['namespace']='other-namespace'
                elif mutation=='foreignRS':d['haproxy_pods']['items'][0]['metadata']['ownerReferences'][0]['uid']='foreign-rs'
                elif mutation=='foreignDeployment':d['replicasets']['items'][0]['metadata']['ownerReferences'][0]['uid']='foreign-deployment'
                elif mutation=='mismatchinghash':d['haproxy_pods']['items'][0]['metadata']['labels']['pod-template-hash']='different'
                else:del d['replicasets']['items'][0]['spec']['selector']['matchLabels']['pod-template-hash']
                self.assertTrue(m.evaluate(d)['failures'])


if __name__=='__main__':unittest.main()
