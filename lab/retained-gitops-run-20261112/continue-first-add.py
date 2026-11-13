"""Continue the proven no-mutation guard refusal without repeating marker/media."""
import json,os,subprocess,sys
from common import HERE
os.umask(0o077)
fix=json.loads((HERE/'boot-guard-source-update.json').read_text());marker=json.loads((HERE/'first-mutation.json').read_text())
assert fix['clock_reset'] is False and fix['first_mutation_utc']==marker['first_mutation_utc'] and fix['new_disk_or_boot_intent_existed'] is False
for name,args,limit in [('boot-added.py',['--index','1'],700),('enroll-added.py',['--index','1'],1800),('await-two-node-health.py',[],1500)]:
 print('Running '+name,flush=True);r=subprocess.run([sys.executable,str(HERE/name),*args],timeout=limit)
 if r.returncode:raise SystemExit('Step did not complete: '+name+'; observe actual receipts/processes before retrying')
print('Exact two-node platform and native certificate enrollment qualified.',flush=True)
