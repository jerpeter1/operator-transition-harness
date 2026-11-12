import json,datetime as dt
from common import host_python,save,HERE
w=json.loads((HERE/'window.json').read_text());end=w['deadline_utc']
s="""import subprocess,json,datetime
end=datetime.datetime.fromisoformat(END);now=datetime.datetime.now(datetime.timezone.utc);seconds=min(14400,int((end-now).total_seconds())-60)
assert seconds>=7500,'Insufficient bounded window for planned full observation'
def call(a):return subprocess.check_output(a,text=True,timeout=20)
assert call(['systemctl','is-active','lab-autostop.timer']).strip()=='active'
permanent=call(['sudo','firewall-cmd','--permanent','--zone=libvirt','--list-rich-rules'])
rules=[]
for port in ['6443','22623']:
 r='rule priority=\"-5\" family=\"ipv4\" source address=\"192.168.112.0/24\" destination address=\"192.168.112.1\" port port=\"'+port+'\" protocol=\"tcp\" accept'
 call(['sudo','firewall-cmd','--zone=libvirt','--add-rich-rule='+r,'--timeout='+str(seconds)]);rules.append(r)
assert call(['sudo','firewall-cmd','--permanent','--zone=libvirt','--list-rich-rules'])==permanent
print(json.dumps({'observed_utc':now.isoformat(),'expires_utc':(now+datetime.timedelta(seconds=seconds)).isoformat(),'timeout_seconds':seconds,'rules':rules,'scope':'Fresh lab subnet to its internal bridge API/MCS only; same endpoints, no public access','permanent_firewall_changed':False,'old_runtime_rules_removed':False,'native_autostop_active':True,'reason':'Finite connectivity window covering the planned continuous transition observation; expires before graceful-stop deadline'}))
""".replace('END',repr(end))
x=host_python(s,90);save('bounded-test-connectivity.json',x);print({k:v for k,v in x.items() if k!='rules'})
