import json,base64,datetime as dt,shlex
from common import HERE,ROOT,run,save
ready=json.loads((HERE/'fixture-ready.json').read_text());remote='/home/ec2-user/gitops-full-gobase-20261112';probe=base64.b64encode((ROOT/'repos/transition-readiness/lab/probe-http.py').read_bytes()).decode()
script=f'''set -eu
umask 077
mkdir -p {remote}
test ! -e {remote}/http-continuous.jsonl
test ! -e {remote}/http.pid
printf %s {probe} | base64 -d > {remote}/probe-http.py
export PATH=/usr/local/bin:/usr/bin:/bin
export KUBECONFIG=/home/ec2-user/gitops-full-gobase-20261112/install/auth/kubeconfig
oc --request-timeout=15s get configmap default-ingress-cert -n openshift-config-managed -o jsonpath='{{.data.ca-bundle\\.crt}}' > {remote}/ingress-ca.pem
test -s {remote}/ingress-ca.pem
export SSL_CERT_FILE={remote}/ingress-ca.pem
python3 - <<'INNER'
import importlib.util,json
s=importlib.util.spec_from_file_location('probe','{remote}/probe-http.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
r=m.sample({ready['url']!r},5,200,{ready['expected_body_sha256']!r});print(json.dumps({{'http_tls_body_preflight':r}}));assert r['ok']
INNER
nohup python3 -c 'import signal,sys,runpy; signal.signal(signal.SIGINT,signal.default_int_handler); sys.argv.pop(0); runpy.run_path(sys.argv[0],run_name="__main__")' {remote}/probe-http.py --url {shlex.quote(ready['url'])} --output {remote}/http-continuous.jsonl --duration 7200 --interval 1 --timeout 5 --max-in-flight 6 --expected-sha256 {ready['expected_body_sha256']} > {remote}/http.stdout 2> {remote}/http.stderr < /dev/null &
echo $! > {remote}/http.pid
sleep 2
kill -0 "$(cat {remote}/http.pid)"
python3 - <<'PROCESS'
import pathlib,json,datetime,hashlib
p=pathlib.Path('{remote}');pid=int((p/'http.pid').read_text());stat=pathlib.Path('/proc/'+str(pid)+'/stat').read_text().split()
cmd=pathlib.Path('/proc/'+str(pid)+'/cmdline').read_bytes();argv=cmd.split(bytes([0]));assert stat[2]!='Z' and str(p/'probe-http.py').encode() in cmd
assert argv[argv.index(b'--max-in-flight')+1]==b'6'
header=json.loads((p/'http-continuous.jsonl').read_text().splitlines()[0]);assert header['model']=='fixed-cadence-bounded' and header['max_in_flight']==6 and header['duration_seconds']==7200 and header['interval_seconds']==1 and header['timeout_seconds']==5
proof={{'pid':pid,'proc_start_ticks':stat[21],'started_utc':header['started_utc'],'proof_observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'url':{ready['url']!r},'expected_sha256':{ready['expected_body_sha256']!r},'duration_seconds':7200,'model':header['model'],'max_in_flight':header['max_in_flight'],'probe_script_sha256':hashlib.sha256((p/'probe-http.py').read_bytes()).hexdigest(),'proc_cmdline_sha256':hashlib.sha256(cmd).hexdigest()}}
(p/'http-process.json').write_text(json.dumps(proof,indent=2));print(json.dumps({{'http_process':proof}}))
PROCESS
'''
r=run(script,90);save('http-start-receipt.json',{'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat()});assert r.returncode==0
print('Trusted timestamped HTTP observation active BEFORE any new control-plane VM creation or boot; planned7200seconds is an operational observation window, not an SLA.',flush=True)
