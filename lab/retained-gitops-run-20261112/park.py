import datetime as dt,json,subprocess,time
from remote import run,HERE
import sys
try:
 if (HERE/'ha-http-start-receipt.json').exists() and not (HERE/'ha-http-finish-receipt.json').exists():subprocess.run([sys.executable,str(HERE/'finish-ha-http.py')],check=True,timeout=90)
 subprocess.run([sys.executable,str(HERE/'finish-observation.py')],check=True,timeout=160)
except Exception as exc:
 print('Observation collection incomplete; raw host files retained; proceeding with graceful bounded parking:',type(exc).__name__,flush=True)
iid=json.loads((HERE/'window.json').read_text())['instance_id']
script="""set -eu
systemctl is-active lab-autostop.timer
for old in ostest_master_0 ostest_master_1 ostest_master_2; do
 test "$(sudo virsh domstate "$old")" = 'shut off'
done
names='gobase_master_0 gobase_master_1 gobase_master_2'
for name in $names; do
 state=$(sudo virsh domstate "$name")
 if [ "$state" = running ]; then sudo virsh shutdown "$name"; elif [ "$state" != 'shut off' ]; then exit 2; fi
done
for n in $(seq 1 96); do
 remaining=0
 for name in $names; do
  state=$(sudo virsh domstate "$name")
  if [ "$state" != 'shut off' ]; then remaining=$((remaining+1)); fi
 done
 if [ "$remaining" -eq 0 ]; then echo fresh_guests_shutdown_cleanly_old_guests_remain_off; exit 0; fi
 sleep 5
done
echo 'Graceful shutdown deadline reached; no force used.'
exit 2
"""
r=run(script,510);(HERE/'guest-shutdown.stdout').write_text(r.stdout);(HERE/'guest-shutdown.stderr').write_text(r.stderr)
print(r.stdout,flush=True)
if r.returncode:raise SystemExit(r.returncode)
args=['aws','--profile','microshift-dev','--region','us-west-2','ec2','stop-instances','--instance-ids',iid,'--output','json']
r=subprocess.run(args,capture_output=True,text=True,timeout=40);(HERE/'aws-stop.json').write_text(r.stdout)
if r.returncode:raise SystemExit('AWS stop failed; evidence retained')
for n in range(12):
 r=subprocess.run(['aws','--profile','microshift-dev','--region','us-west-2','ec2','describe-instances','--instance-ids',iid,'--query','Reservations[0].Instances[0].State.Name','--output','text'],capture_output=True,text=True,timeout=20)
 if r.returncode==0 and r.stdout.strip()=='stopped':
  (HERE/'compute-final.json').write_text(json.dumps({'host_state':'stopped','guests':'fresh guests clean shutdown; retained3 remained off','forced_shutdown':False,'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'autostop':'preserved'}));print('AWS host verified stopped; fresh and retained guests/disks preserved.',flush=True);raise SystemExit(0)
 time.sleep(15)
raise SystemExit('AWS stop requested but final state not verified within deadline')
