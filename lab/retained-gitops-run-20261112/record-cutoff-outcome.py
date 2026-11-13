import sys,json,datetime as dt
from common import host_python,save,HERE
s=r'''import pathlib,json,subprocess,hashlib,datetime
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');p=json.loads((b/'plan.json').read_text());n=p['nodes'][2];binding=p['retained_bindings'][2]
def c(a):return subprocess.check_output(a,text=True,timeout=15).strip()
state=c(['sudo','virsh','domstate',n['name']]);xml=c(['sudo','virsh','dumpxml',n['name'],'--inactive'])
assert state=='shut off','Target is not off'
assert hashlib.sha256(xml.encode()).hexdigest()==binding['xml_sha256'],'Retained XML differs'
paths={k:subprocess.run(['sudo','test','-e',n[k]]).returncode==0 for k in ['disk_path','nvram_path','media_path','serial_log']};assert not any(paths.values()),'New resources exist'
assert not (b/'boot-added-master-2-intent.json').exists() and not (b/'boot-added-master-2.json').exists(),'Boot intent exists'
assert not (b/'topology-confirmation-start.json').exists(),'Confirmation exists'
print(json.dumps({'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'node2_state':state,'retained_node2_xml_unchanged':True,'new_node2_paths_exist':paths,'node2_boot_intent_absent':True,'topology_confirmation_absent':True}))
'''
x=host_python(s,90);save('pre-topology-cutoff-state.json',x)
r={'run':'gitops-full-20261112','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'first_mutation_utc':json.loads((HERE/'first-mutation.json').read_text())['first_mutation_utc'],'status':'Incomplete','stage':'Before topology confirmation','reason':'Native API fallback recovery consumed original third-node admission budget; queued controller60910 exited1 without a boot attempt at cutoff.','original_http_end_utc':'2026-11-12T19:46:00.102004+00:00','http_observation_complete':False,'third_node_boot_attempted':False,'topology_confirmation_invoked':False,'no_case_clock_reset':True,'topology_repairs_applied':False,'state_receipt':'pre-topology-cutoff-state.json','remaining_work':['complete original HTTP observation','final resource/evidence review','future fresh qualification attempt with reviewed provisioning sequence','separate drift and GitOps HA qualification']}
save('attempt-outcome.json',r);print(x);print({'status':r['status'],'stage':r['stage']})
