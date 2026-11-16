import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import copy,datetime as dt,json,os,pathlib,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());ns='operator-lab-lvms';base=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=15s']
assert not (b/'first-mutation.json').exists() and not (b/'reader-shared-publish-intent.json').exists()
def run(args):
 r=subprocess.run(base+args,capture_output=True,text=True,timeout=25);assert r.returncode==0,'Read/guarded patch failed';return r.stdout
def normalized_template(value):
 value=copy.deepcopy(value)
 for volume in value['spec']['volumes']:
  if 'persistentVolumeClaim' in volume:volume['persistentVolumeClaim'].setdefault('readOnly',False)
 return value
def get(kind,name):return json.loads(run(['get',kind,name,'-n',ns,'-o','json']))
prior=json.loads((b/'primary-state-20261116T202929084042Z.json').read_bytes());claim=get('pvc','continuity');pv=json.loads(run(['get','pv',claim['spec']['volumeName'],'-o','json']));assert claim['metadata']['uid']==prior['claim']['metadata']['uid'] and pv['metadata']['uid']==prior['pv']['metadata']['uid'] and pv['spec']['csi']['volumeHandle']==prior['pv']['spec']['csi']['volumeHandle']
dep=get('deployment','lvms-reader');assert dep['metadata']['uid']=='2d856384-25f9-478e-9ebe-ac5787ba1583' and dep['metadata']['labels']['operator-lab/run']==p['run'];template=dep['spec']['template'];pod=template['spec'];assert pod['nodeSelector']=={'kubernetes.io/hostname':'master-0'} and pod['automountServiceAccountToken'] is False and pod['securityContext']['runAsNonRoot'] is True
assert len(pod['containers'])==1;container=pod['containers'][0];mounts=[v for v in container['volumeMounts'] if v['name']=='data'];assert len(mounts)==1 and mounts[0]['mountPath']=='/data' and mounts[0]['readOnly'] is True and container['securityContext']['readOnlyRootFilesystem'] is True
volumes=pod['volumes'];selected=[(i,v) for i,v in enumerate(volumes) if v['name']=='data'];assert len(selected)==1;index,volume=selected[0];assert volume['persistentVolumeClaim']=={'claimName':'continuity','readOnly':True}
patch=[{'op':'test','path':'/metadata/uid','value':dep['metadata']['uid']},{'op':'test','path':'/metadata/resourceVersion','value':dep['metadata']['resourceVersion']},{'op':'test','path':'/spec/template','value':template},{'op':'replace','path':'/spec/template/spec/volumes/'+str(index)+'/persistentVolumeClaim/readOnly','value':False}]
expected=copy.deepcopy(template);expected['spec']['volumes'][index]['persistentVolumeClaim']['readOnly']=False
args=['patch','deployment','lvms-reader','-n',ns,'--type=json','-p',json.dumps(patch),'-o','json'];dry=json.loads(run(args+['--dry-run=server']))
with (b/'reader-shared-publish-dryrun-v2.json').open('x') as f:json.dump(dry,f,indent=2)
assert normalized_template(dry['spec']['template'])==normalized_template(expected),'Dry-run changed more than the intended PVC source flag'
with (b/'reader-shared-publish-intent.json').open('x') as f:json.dump({'at':dt.datetime.now(dt.timezone.utc).isoformat(),'reason':'CSI XFS second filesystem mount cannot differ RO/RW; publish backing RW consistently, retain kernel-enforced readonly container mount','before':dep,'patch':patch,'dryrun':dry,'original_claim':claim,'original_pv':pv,'failed_events_file':'reader-mount-diagnostic.json','scope':'Pre-baseline fixture mount correction only; original class/claim/writer/image/program/security unchanged'},f,indent=2);f.flush();os.fsync(f.fileno())
actual=json.loads(run(args));assert actual['metadata']['uid']==dep['metadata']['uid'] and normalized_template(actual['spec']['template'])==normalized_template(expected)
with (b/'reader-shared-publish-result.json').open('x') as f:json.dump(actual,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps({'reader_deployment_uid':actual['metadata']['uid'],'generation':actual['metadata']['generation'],'csi_publish_read_only':False,'container_data_mount_read_only':True,'original_pvc_uid':claim['metadata']['uid'],'original_volume_handle':pv['spec']['csi']['volumeHandle'],'case_status':'Not run'}))
''',120)
with (HERE/'reader-shared-publish-summary.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
