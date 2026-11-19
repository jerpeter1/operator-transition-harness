import datetime as dt,json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import datetime as dt,hashlib,json,os,pathlib,subprocess,xml.etree.ElementTree as ET
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0];target=pathlib.Path(p['pool_root'])/'diagnostic-master-0-01.qcow2'
assert not (b/'diagnostic-backup-intent.json').exists(),'Backup already attempted; inspect same job'
assert subprocess.check_output(['sudo','virsh','domstate',n['name']],text=True).strip()=='running'
xml=subprocess.check_output(['sudo','virsh','dumpxml',n['name'],'--inactive'],text=True).strip();root=ET.fromstring(xml);assert root.findtext('uuid')==n['uuid']
disks=[d for d in root.findall('./devices/disk') if d.get('device')=='disk'];assert len(disks)==1 and disks[0].find('source').get('file')==n['disk_path']
assert target.parent==pathlib.Path(n['disk_path']).parent and str(target)!=n['disk_path'] and subprocess.run(['sudo','test','-e',str(target)]).returncode==1
available=int(subprocess.check_output(['sudo','python3','-c','import os,sys;s=os.statvfs(sys.argv[1]);print(s.f_bavail*s.f_frsize)',p['pool_root']],text=True));assert available>165*1024**3,'Need worst-case full120GiB backup plus40GiB reserve'
for other in p['nodes'][1:]:assert subprocess.check_output(['sudo','virsh','domstate',other['name']],text=True).strip()=='shut off'
backup=ET.Element('domainbackup',{'mode':'push'});entries=ET.SubElement(backup,'disks');disk=ET.SubElement(entries,'disk',{'name':disks[0].find('target').get('dev'),'backup':'yes','type':'file'});ET.SubElement(disk,'driver',{'type':'qcow2'});ET.SubElement(disk,'target',{'file':str(target)})
for d in root.findall('./devices/disk'):
 if d.get('device')!='disk':ET.SubElement(entries,'disk',{'name':d.find('target').get('dev'),'backup':'no'})
file=b/'diagnostic-backup.xml';file.write_text(ET.tostring(backup,encoding='unicode'));file.chmod(0o600)
intent={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'scope':'Temporary online backup of only new successorOSdisk for read-only pubkey/diagnosis; no active disk pivot or guest shutdown','guest_uuid':n['uuid'],'active_source':n['disk_path'],'target':str(target),'inactive_xml_sha256':hashlib.sha256(xml.encode()).hexdigest(),'available_pool_bytes_before':available,'expected_active_source_unchanged':True}
with (b/'diagnostic-backup-intent.json').open('x') as f:json.dump(intent,f,indent=2);f.flush();os.fsync(f.fileno())
r=subprocess.run(['sudo','virsh','backup-begin',n['name'],str(file)],capture_output=True,text=True,timeout=45)
record={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'intent':intent}
with (b/'diagnostic-backup-start.json').open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
assert r.returncode==0,'Backup did not start; inspect original result, no fallback/pivot'
assert subprocess.check_output(['sudo','virsh','dumpxml',n['name'],'--inactive'],text=True).strip()==xml
assert subprocess.check_output(['sudo','virsh','domstate',n['name']],text=True).strip()=='running'
print(json.dumps({'started':True,'guest_running':True,'active_configuration_unchanged':True,'target':str(target)}))
''',90)
with (HERE/'diagnostic-backup-start.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
print(json.dumps(r))
