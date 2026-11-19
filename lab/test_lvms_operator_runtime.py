import copy
import unittest
from lvms_operator_runtime import evaluate


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.candidate={'installation_namespace':'openshift-lvm-storage','csv':'lvms-operator.v5.0.0',
                        'operator_image':'registry.redhat.io/lvms4/operator@sha256:'+'a'*64,
                        'operator_amd64_manifest':'sha256:'+'b'*64}
        ns=self.candidate['installation_namespace'];image=self.candidate['operator_image']
        podspec={'serviceAccountName':'lvms-operator','containers':[{'name':'manager','image':image,'command':['/manager'],'args':['--leader-elect'],'env':[{'name':'OPERATOR_IMAGE','value':image}]}]}
        install={'strategy':'deployment','spec':{'deployments':[{'name':'lvms-operator','spec':{'template':{'spec':copy.deepcopy(podspec)}}}],'clusterPermissions':[{'serviceAccountName':'lvms-operator','rules':[{'apiGroups':['lvm.topolvm.io'],'resources':['lvmclusters'],'verbs':['get']}]}]}}
        self.expected={'spec':{'install':install,'version':'5.0.0','relatedImages':[{'name':'operator','image':image}]}}
        self.csv={'metadata':{'name':self.candidate['csv'],'namespace':ns,'uid':'csv1','annotations':{'containerImage':image}},'spec':copy.deepcopy(self.expected['spec']),'status':{'phase':'Succeeded'}}
        self.dep={'metadata':{'name':'lvms-operator','namespace':ns,'uid':'dep1','generation':3,'ownerReferences':[{'kind':'ClusterServiceVersion','uid':'csv1'}]},'spec':{'replicas':1,'template':{'spec':copy.deepcopy(podspec)}},'status':{'observedGeneration':3,'replicas':1,'updatedReplicas':1,'readyReplicas':1,'availableReplicas':1}}
        self.rs=[{'metadata':{'uid':'rs1','namespace':ns,'ownerReferences':[{'kind':'Deployment','uid':'dep1'}]}}]
        self.pods=[{'metadata':{'namespace':ns,'uid':'pod1','ownerReferences':[{'kind':'ReplicaSet','uid':'rs1'}]},'spec':dict(copy.deepcopy(podspec),nodeName='master-0'),'status':{'phase':'Running','conditions':[{'type':k,'status':'True'} for k in ['Ready','ContainersReady']],'containerStatuses':[{'name':'manager','ready':True,'state':{'running':{}},'image':image,'imageID':'registry.redhat.io/lvms4/operator@sha256:'+'b'*64,'containerID':'cri-o://container1','restartCount':0}]}}]
        self.node={'metadata':{'name':'master-0','uid':'node1'},'status':{'nodeInfo':{'architecture':'amd64'},'conditions':[{'type':'Ready','status':'True'}]}}

    def assess(self):return evaluate(self.candidate,self.expected,self.csv,self.dep,self.rs,self.pods,self.node)

    def test_immutable_runtime_chain_qualifies(self):
        self.assertEqual(self.assess()['assessment'],'Operator snapshot qualified')
        self.assertEqual(self.assess()['pod_uid'],'pod1')

    def test_wrong_image_leaf_or_pod_program_refuses(self):
        self.pods[0]['status']['containerStatuses'][0]['imageID']='registry.redhat.io/lvms4/operator@sha256:'+'c'*64
        self.assertEqual(self.assess()['assessment'],'Blocked')
        self.setUp();self.pods[0]['spec']['containers'][0]['command']=['/different']
        self.assertEqual(self.assess()['assessment'],'Blocked')

    def test_csv_permissions_drift_and_wrong_owner_refuse(self):
        self.csv['spec']['install']['spec']['clusterPermissions'][0]['rules'][0]['verbs'].append('*')
        self.assertEqual(self.assess()['assessment'],'Blocked')
        self.setUp();self.pods[0]['metadata']['ownerReferences'][0]['uid']='other-rs'
        self.assertEqual(self.assess()['assessment'],'Blocked')

    def test_stale_deployment_unready_pod_and_extra_pod_refuse(self):
        self.dep['status']['observedGeneration']=2
        self.assertEqual(self.assess()['assessment'],'Blocked')
        self.setUp();self.pods[0]['status']['conditions'][0]['status']='False'
        self.assertEqual(self.assess()['assessment'],'Blocked')
        self.setUp();self.pods.append(copy.deepcopy(self.pods[0]))
        self.assertEqual(self.assess()['assessment'],'Blocked')

    def test_native_operator_condition_environment_is_explicitly_allowed(self):
        env={'name':'OPERATOR_CONDITION_NAME','value':self.candidate['csv']}
        self.dep['spec']['template']['spec']['containers'][0]['env'].append(env)
        self.pods[0]['spec']['containers'][0]['env'].append(copy.deepcopy(env))
        self.assertEqual(self.assess()['assessment'],'Operator snapshot qualified')
        self.dep['spec']['template']['spec']['containers'][0]['env'].append({'name':'OTHER','value':'x'})
        self.assertEqual(self.assess()['assessment'],'Blocked')

    def test_fieldref_v1_default_is_equivalent_and_other_changes_refuse(self):
        name={'name':'NAMESPACE','valueFrom':{'fieldRef':{'fieldPath':'metadata.namespace'}}}
        self.expected['spec']['install']['spec']['deployments'][0]['spec']['template']['spec']['containers'][0]['env'].append(copy.deepcopy(name))
        self.csv['spec']=copy.deepcopy(self.expected['spec'])
        name['valueFrom']['fieldRef']['apiVersion']='v1'
        self.dep['spec']['template']['spec']['containers'][0]['env'].append(copy.deepcopy(name))
        self.pods[0]['spec']['containers'][0]['env'].append(copy.deepcopy(name))
        self.assertEqual(self.assess()['assessment'],'Operator snapshot qualified')
        self.dep['spec']['template']['spec']['containers'][0]['env'][-1]['valueFrom']['fieldRef']['apiVersion']='v2'
        self.assertEqual(self.assess()['assessment'],'Blocked')


if __name__=='__main__':unittest.main()
