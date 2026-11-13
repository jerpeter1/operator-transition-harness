"""Create fresh private Agent inputs only. Never start or redefine a VM."""
import base64,json,os
from remote import run,HERE
os.umask(0o077)
s=r'''import copy,json,pathlib,subprocess,os,ipaddress,uuid,xml.etree.ElementTree as E
os.umask(0o077)
base=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111')
assert not (base/'plan.json').exists(),'Fresh plan already exists; inspect it instead of overwriting'
for name in ['ostest_master_0','ostest_master_1','ostest_master_2']:
 assert subprocess.check_output(['sudo','virsh','domstate',name],text=True).strip()=='shut off'
assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
for net in json.loads(subprocess.check_output(['ip','-j','route'],text=True)):
 if net.get('dst') not in ['default',None]:
  existing=ipaddress.ip_network(net['dst'],strict=False)
  for cidr in ['192.168.112.0/24','10.132.0.0/14','172.31.0.0/16']:
   assert not existing.overlaps(ipaddress.ip_network(cidr)), 'CIDR collision'
domains=subprocess.check_output(['sudo','virsh','list','--all','--name'],text=True).split()
nets=subprocess.check_output(['sudo','virsh','net-list','--all','--name'],text=True).split()
assert not any(x.startswith('gobase') for x in domains+nets),'Fresh name collision'
state=json.loads(pathlib.Path('/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/.openshift_install_state.json').read_text())
c=copy.deepcopy(state['*agent.OptionalInstallConfig']['config']);a=copy.deepcopy(state['*agentconfig.AgentConfig']['Config'])
assert c['controlPlane']['replicas']==1 and c['compute'][0]['replicas']==0 and c['featureSet']=='DevPreviewNoUpgrade'
assert json.loads(c['pullSecret'])['auths'],'Original registry credential missing'
assert c['sshKey'].startswith(('ssh-rsa ','ssh-ed25519 ')),'Original public SSH access key missing'
c['metadata']={'name':'gobase'}
c['networking']['machineNetwork']=[{'cidr':'192.168.112.0/24'}]
c['networking']['clusterNetwork']=[{'cidr':'10.132.0.0/14','hostPrefix':23}]
c['networking']['serviceNetwork']=['172.31.0.0/16']
a['metadata']={'name':'gobase'};a['rendezvousIP']='192.168.112.80'
h=a['hosts'][0];h['hostname']='master-0';h.pop('BMC',None);h['role']='master';h['rootDeviceHints']={'deviceName':'/dev/sda'}
h['interfaces']=[{'name':'eth0','macAddress':'52:54:00:71:b0:01'}]
n=h['networkConfig'];n['dns-resolver']['config']['server']=['192.168.112.1']
n['interfaces']=[{'name':'eth0','mac-address':'52:54:00:71:b0:01','type':'ethernet','state':'up','ipv4':{'enabled':True,'dhcp':False,'address':[{'ip':'192.168.112.80','prefix-length':24}]},'ipv6':{'enabled':False}}]
n['routes']['config']=[{'destination':'0.0.0.0/0','next-hop-address':'192.168.112.1','next-hop-interface':'eth0','table-id':254}]
base.mkdir(mode=0o700,exist_ok=True);(base/'install').mkdir(mode=0o700,exist_ok=True)
# JSON is a valid YAML input. Credentials stay only in this private host directory.
for name,data in [('install-config.yaml',c),('agent-config.yaml',a)]:
 p=base/'install'/name
 if p.exists(): assert json.loads(p.read_text())==data,'Prepared input differs; do not overwrite'
 else:p.write_text(json.dumps(data,indent=2)+'\n');p.chmod(0o600)
plan={'cluster':'gobase','base_domain':c['baseDomain'],'machine_cidr':'192.168.112.0/24','cluster_cidr':'10.132.0.0/14','service_cidr':'172.31.0.0/16','network':'gobasebm','bridge':'gobasebm','gateway':'192.168.112.1','host_artifacts':str(base),'host_install_dir':str(base/'install'),'old_domains_retained_offline':domains,'nodes':[]}
for i in range(3):
 plan['nodes'].append({'name':'gobase_master_'+str(i),'hostname':'master-'+str(i),'uuid':str(uuid.uuid4()),'mac':'52:54:00:71:b0:0'+str(i+1),'ip':'192.168.112.'+str(80+i),'memory_mib':24576 if i==0 else 16384,'vcpus':8 if i==0 else 4,'disk_gib':120,'disk_path':'/var/lib/libvirt/images/gobase-20261111/master-'+str(i)+'.qcow2','nvram_path':'/var/lib/libvirt/qemu/nvram/gobase_master_'+str(i)+'_VARS.fd','serial_log':'/var/log/libvirt/qemu/gobase_master_'+str(i)+'-serial0.log'})
for x in plan['nodes']:
 for k in ['disk_path','nvram_path','serial_log']:assert subprocess.run(['sudo','test','-e',x[k]]).returncode==1,'Fresh path collision'
(base/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
print(json.dumps({'prepared':True,'install_config_preserves_original_profile':True,'registry_credential_copied_privately_on_host':True,'new_domains_created':False,'plan':plan}))
'''
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',150)
if r.returncode:raise SystemExit('Fresh input creation failed; inspect private command evidence before retrying')
x=json.loads(r.stdout);(HERE/'prepared-inputs.json').write_text(json.dumps(x,indent=2));print(json.dumps({k:v for k,v in x.items() if k!='plan'}))
