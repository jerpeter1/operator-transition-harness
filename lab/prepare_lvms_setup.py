#!/usr/bin/env python3
"""Prepare a new isolated LVMS SNO setup bundle; no cloud or host operations.

Only reviewed storage/initial-SNO helpers are derived here. No GitOps installer,
probe, approver, topology confirmer or completed-run authorization is copied.
Prior guest XML/plan and owned-storage records must be captured and bound before
the generated setup helpers can execute.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re

LAB = Path(__file__).resolve().parent


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Reviewed source anchor changed: ' + old[:80])
    return text.replace(old, new, 1)


def sources(run):
    if not re.fullmatch(r'lvms-full-[0-9]{8}(?:-[a-z0-9]+)?', run):
        raise ValueError('Use a distinct lvms-full-YYYYMMDD run identity')
    base = '/home/ec2-user/' + run
    pool = '/var/lib/libvirt/images/' + run
    old_base = '/home/ec2-user/gitops-full-gobase-20261112'
    old_pool = '/var/lib/libvirt/images/gitops-full-20261112'
    files = {}
    for name in ('safe_storage.py', 'mount_storage.py', 'init_retained.py', 'boot_sno.py'):
        text = (LAB / 'fresh-retained-run' / name).read_text()
        if name != 'safe_storage.py':
            text = replace_once(text, 'BASE = Path(' + repr(old_base) + ')',
                                'BASE = Path(' + repr(base) + ')')
            text = replace_once(text, 'POOL = Path(' + repr(old_pool) + ')',
                                'POOL = Path(' + repr(pool) + ')')
        if name == 'mount_storage.py':
            text = replace_once(text, "'gitopsfull12'", "'lvmsfresh'")
        if name == 'init_retained.py':
            text = replace_once(text, "    old = json.loads((OLD / 'plan.json').read_text())",
                                "    old = json.loads((BASE / 'prior-plan.json').read_text())")
            text = replace_once(text,
                "        require(old_media.startswith('/var/lib/libvirt/images/gobase-20261111/'), 'Retained media path outside prior owned fixture')",
                "        require(old_media == original['media_path'], 'Retained media differs from bound prior plan')")
            text = replace_once(text, "                run='gitops-full-20261112', retained_bindings=[])",
                                '                run=' + repr(run) + ', retained_bindings=[])')
            text = replace_once(text, '        tree = ET.fromstring(xml)',
                "        tree = ET.fromstring(xml)\n"
                "        prior_xml=(BASE/'prior-xml'/(node['hostname']+'.xml')).read_text().strip()\n"
                "        require(xml == prior_xml, 'Current offline XML differs from captured prior XML')")
        ast.parse(text)
        files[name] = text
    files['build_image.py'] = BUILD_SOURCE.replace('__BASE__', repr(base))
    ast.parse(files['build_image.py'])
    files['lvms_host_preparation.py'] = (LAB / 'lvms_host_preparation.py').read_text()
    ast.parse(files['lvms_host_preparation.py'])
    return files


BUILD_SOURCE = '''"""Bounded image-build worker, run once in the private host directory."""
import datetime as dt,json,os,subprocess,time
from pathlib import Path
BASE=Path(__BASE__)
INSTALLER='/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install'
os.umask(0o077)
def save(name,value):
 fd=os.open(BASE/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:json.dump(value,f,indent=2);f.flush();os.fsync(f.fileno())
 directory=os.open(BASE,os.O_RDONLY);os.fsync(directory);os.close(directory)
assert not (BASE/'build-intent.json').exists(),'Build already attempted; inspect same worker/artifacts'
assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
assert not subprocess.check_output(['sudo','virsh','list','--name'],text=True).strip(),'Guests must remain off during image build'
version=subprocess.check_output([INSTALLER,'version'],text=True)
assert '5.1.0-0.nightly-2026-11-04-060553' in version and 'sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c' in version
inputs=BASE/'source-inputs';inputs.mkdir(mode=0o700)
for name in ('install-config.yaml','agent-config.yaml'):
 data=(BASE/'install'/name).read_bytes()
 fd=os.open(inputs/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
started=dt.datetime.now(dt.timezone.utc).isoformat();begin=time.monotonic()
save('build-intent.json',{'started_utc':started,'pid':os.getpid(),'scope':'LVMS fresh SNO setup image only'})
with (BASE/'image-build.log').open('xb') as log:
 try:
  result=subprocess.run([INSTALLER,'agent','create','image','--dir',str(BASE/'install'),'--log-level','debug'],stdout=log,stderr=subprocess.STDOUT,timeout=3600)
  code=result.returncode
 except subprocess.TimeoutExpired:code=124
 log.flush();os.fsync(log.fileno())
save('build-result.json',{'exit':code,'started_utc':started,'finished_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'elapsed_seconds':time.monotonic()-begin})
raise SystemExit(code)
'''


def build(output, run):
    output = Path(output)
    if output.exists() or output.is_symlink() or output.name != run:
        raise ValueError('Output must be a new directory named for the LVMS run')
    files = sources(run)
    output.mkdir(mode=0o700)
    for name, source in files.items():
        fd = os.open(output / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as stream:
            stream.write(source)
            stream.flush()
            os.fsync(stream.fileno())
    manifest = {'schema': 'lvms-setup-source-v1', 'run': run,
                'scope': 'Initial fresh SNO setup only; no operator installation, additions or topology command',
                'files': {name: hashlib.sha256(source.encode()).hexdigest()
                          for name, source in files.items()}}
    fd = os.open(output / 'setup-source-manifest.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(manifest, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--run', required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.run), indent=2))


if __name__ == '__main__':
    main()
