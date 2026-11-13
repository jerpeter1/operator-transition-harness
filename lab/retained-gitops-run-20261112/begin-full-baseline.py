"""Start the original full HTTP window once, then accept its first600 baseline."""
import datetime as dt,json,os,subprocess,sys
from common import HERE,save
os.umask(0o077)
ready=json.loads((HERE/'resumed-prebaseline-ready.json').read_text());assert ready['status']=='Passed' and ready['same_installed_cluster'] is True
assert json.loads((HERE/'fresh-kvm-qualification.json').read_text())['actual_l2_kvm_pass'] is True
window=json.loads((HERE/'window.json').read_text());now=dt.datetime.now(dt.timezone.utc)
assert (dt.datetime.fromisoformat(window['parking_start_utc'])-now).total_seconds()>8100
for file in ['latest-platform-qualification.json','latest-etcd-health.json','current-fixture-ready.json']:
 x=json.loads((HERE/file).read_text());assert 0<=(now-dt.datetime.fromisoformat(x['observed_utc'])).total_seconds()<600
assert not (HERE/'http-start-receipt.json').exists() and not (HERE/'first-mutation.json').exists()
for name,timeout in [('start-http.py',120),('await-http-baseline.py',1000)]:
 print('Running '+name,flush=True);subprocess.run([sys.executable,str(HERE/name)],check=True,timeout=timeout)
save('first-baseline-ready.json',{'status':'Passed','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'scope':'First600 complete healthy scheduled samples; full7200 observer continues; added nodes remain off'})
print('First600 accepted; original full-window observer continues. Refresh pre-add gates before immutable first mutation.',flush=True)
