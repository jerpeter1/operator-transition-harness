#!/usr/bin/env python3
"""Build an isolated, declared serial run from the preserved source bundle.

This prepares source only. It never contacts a host, starts an observer, creates
storage, or boots a guest. Existing run directories are never reused.

Each future run requires an operator-authored, owner-only
``execution-authorization.json`` before startup. Its exact schema is enforced by
the generated protocol binding. Required fields are ``schema``
(``serial-execution-authorization-v1``), nonempty ``authorization_id``, exact
``run`` and ``observation_protocol_sha256``, ``authorized_scope``
(``fresh-serial-run-transition``), true ``authorized``,
``node_addition_authorized``, and ``topology_confirmation_authorized``, UTC
``authorized_utc`` and ``expires_utc`` no more than eight hours apart,
``convergence_seconds`` set to 1800, ``outage_sla_seconds`` set to null, and
``automatic_repair_authorized`` set to false. The builder deliberately does not
create this record or infer approval from a standing goal or another run.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re

from observation_protocol import make_protocol, protocol_sha256

LAB = Path(__file__).resolve().parent
OLD_RUN = 'gitops-full-20261112'
OLD_REMOTE = '/home/ec2-user/gitops-full-gobase-20261112'
HISTORICAL_ONLY = {
    'await-two-node-health-extension.py', 'await-two-node-health-final-window.py',
    'continue-first-add.py', 'finish-observed-two-node-health.py',
    'finish-sno-setup.py', 'record-cutoff-outcome.py', 'update-boot-guard.py',
    'follow-original-http-completion.py',
}
GUARDS = {
    'safe_storage.py', 'mount_storage.py', 'init_retained.py', 'boot_sno.py',
    'boot_added.py', 'resume_sno.py', 'rollover_setup_window.py', 'cloud_storage.py',
}
EVALUATION_FILES = {
    'check-gitops-01-convergence.py', 'check-baseline.py', 'qualify-sno.py',
    'summarize-transition-http.py', 'gitops-01-contract.json',
}


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError('Source anchor changed: ' + old[:90])
    return source.replace(old, new, 1)


def binding_source(protocol):
    digest = protocol_sha256(protocol)
    return f'''"""Immutable declaration binding for this generated source bundle."""
import datetime as dt,hashlib,json,os,stat
from pathlib import Path
from observation_protocol import load_protocol, protocol_sha256, validate_header
EXPECTED_SHA256 = {digest!r}
EXPECTED_RUN = {protocol['run']!r}
EXPECTED_REMOTE = {protocol['remote_root']!r}

def validate_execution_authorization(directory, now=None):
    directory=Path(directory)
    path=directory/'execution-authorization.json'
    try: metadata=path.lstat()
    except FileNotFoundError as exc: raise ValueError('Explicit current-run execution authorization is missing') from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode) or metadata.st_uid!=os.getuid() or stat.S_IMODE(metadata.st_mode)!=0o600:
        raise ValueError('Execution authorization must be an owner-only regular mode-0600 file')
    def unique(pairs):
        result={{}}
        for key,value in pairs:
            if key in result: raise ValueError('Duplicate execution authorization field')
            result[key]=value
        return result
    record=json.loads(path.read_text(),object_pairs_hook=unique)
    required={{'schema','authorization_id','run','observation_protocol_sha256','authorized_scope','authorized','node_addition_authorized','topology_confirmation_authorized','authorized_utc','expires_utc','convergence_seconds','outage_sla_seconds','automatic_repair_authorized'}}
    if not isinstance(record,dict) or set(record)!=required:
        raise ValueError('Execution authorization schema differs')
    if (record.get('schema')!='serial-execution-authorization-v1'
        or not isinstance(record.get('authorization_id'),str) or not record['authorization_id'].strip()
        or record.get('run')!=EXPECTED_RUN
        or record.get('observation_protocol_sha256')!=EXPECTED_SHA256
        or record.get('authorized_scope')!='fresh-serial-run-transition'
        or record.get('authorized') is not True
        or record.get('node_addition_authorized') is not True
        or record.get('topology_confirmation_authorized') is not True
        or type(record.get('convergence_seconds')) is not int or record['convergence_seconds']!=1800
        or record.get('outage_sla_seconds') is not None
        or record.get('automatic_repair_authorized') is not False):
        raise ValueError('Execution authorization is false, cross-run, or outside the approved scope')
    def aware(value,label):
        if not isinstance(value,str): raise ValueError(label+' must be a UTC timestamp')
        try: stamp=dt.datetime.fromisoformat(value.replace('Z','+00:00'))
        except ValueError as exc: raise ValueError(label+' must be a UTC timestamp') from exc
        if stamp.tzinfo is None or stamp.utcoffset()!=dt.timedelta(0): raise ValueError(label+' must be a UTC timestamp')
        return stamp.astimezone(dt.timezone.utc)
    current=dt.datetime.now(dt.timezone.utc) if now is None else now
    if isinstance(current,str): current=aware(current,'Authorization validation time')
    if not isinstance(current,dt.datetime) or current.tzinfo is None or current.utcoffset()!=dt.timedelta(0):
        raise ValueError('Authorization validation time must be UTC')
    current=current.astimezone(dt.timezone.utc)
    authorized=aware(record['authorized_utc'],'Authorization time')
    expires=aware(record['expires_utc'],'Authorization expiry')
    if (authorized>current+dt.timedelta(seconds=60)
        or authorized<current-dt.timedelta(hours=8)
        or expires<=current
        or expires<=authorized
        or expires>authorized+dt.timedelta(hours=8)):
        raise ValueError('Execution authorization is stale, future-dated, or expired')
    return {{'record':record,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}}

def verify(directory):
    directory = Path(directory)
    p = load_protocol(directory / 'run-protocol.json')
    assert protocol_sha256(p) == EXPECTED_SHA256 and p['run'] == EXPECTED_RUN, 'Declaration changed or belongs to another run'
    if str(directory.resolve()) != EXPECTED_REMOTE:
        manifest_path=directory/'generated-source-manifest.json'
        assert manifest_path.is_file() and not manifest_path.is_symlink(), 'Generated source manifest missing'
        manifest=json.loads(manifest_path.read_text())
        assert manifest['run']==EXPECTED_RUN and manifest['observation_protocol_sha256']==EXPECTED_SHA256, 'Generated source context differs'
        for name,digest in manifest['files'].items():
            relative=Path(name)
            assert not relative.is_absolute() and '..' not in relative.parts, 'Invalid generated source path'
            source=directory/relative
            assert source.is_file() and not source.is_symlink() and hashlib.sha256(source.read_bytes()).hexdigest()==digest, 'Generated source changed: '+name
    for name in ('plan.json', 'first-mutation.json', 'http-process.json', 'case-events-progress.json'):
        path = directory / name
        if path.exists() or path.is_symlink():
            assert path.is_file() and not path.is_symlink(), 'Invalid bound receipt: ' + name
            receipt = json.loads(path.read_text())
            assert receipt.get('observation_protocol_sha256') == EXPECTED_SHA256, 'Receipt declaration differs: ' + name
            if 'run' in receipt:
                assert receipt['run'] == EXPECTED_RUN, 'Receipt belongs to another run'
    header_path = directory / 'http-continuous.jsonl'
    if header_path.exists():
        header = json.loads(header_path.read_text().splitlines()[0])
        validate_header(p, header, declared_sha256=EXPECTED_SHA256)
    marker_path = directory / 'first-mutation.json'
    if marker_path.exists() and (directory / 'window.json').exists():
        marker = json.loads(marker_path.read_text())
        assert marker['gates']['window'] == json.loads((directory / 'window.json').read_text()), 'Original case window changed'
    return p

def verify_retained_inputs(directory):
    from retained_inventory import canonical_sha256
    directory=Path(directory)
    for name in ('retained-input-plan.json','retained-input-receipt.json'):
        path=directory/name
        assert path.is_file() and not path.is_symlink(), 'Verified offline inventory missing'
    plan=json.loads((directory/'retained-input-plan.json').read_text())
    receipt=json.loads((directory/'retained-input-receipt.json').read_text())
    assert receipt['schema']=='retained-inventory-receipt-v1' and receipt['output_plan_sha256']==canonical_sha256(plan), 'Offline inventory receipt differs'
    assert receipt['inventory_sha256']==canonical_sha256(plan['retained_inventory']) and plan['retained_inventory']['all_six_guests_off'] is True, 'Offline inventory provenance differs'
    return plan
'''


def build_run(output, run, duration_seconds, *, lab=LAB):
    protocol = make_protocol(run, duration_seconds)
    if run == OLD_RUN:
        raise ValueError('Historical run identity cannot be generated or reused')
    output = Path(output)
    if output.name != run or output.exists() or output.is_symlink():
        raise ValueError('Output must be a new directory named for the declared run')
    source = lab / 'retained-gitops-run-20261112'
    source_manifest = json.loads((source / 'source-manifest.json').read_text())
    source_files = {}
    origins = {}
    for entry in source_manifest['files']:
        raw = (source / entry['file']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry['sha256']:
            raise ValueError('Preserved runtime source hash changed: ' + entry['file'])
        if entry['file'] not in HISTORICAL_ONLY:
            source_files[entry['file']] = raw.decode()
            origins['runtime/' + entry['file']] = entry['sha256']
    guard_sources = {}
    for name in sorted(GUARDS):
        raw = (lab / 'fresh-retained-run' / name).read_bytes()
        guard_sources[name] = raw.decode()
        origins['guards/' + name] = hashlib.sha256(raw).hexdigest()
    for name in EVALUATION_FILES:
        origins['evaluation/'+name] = hashlib.sha256((lab/name).read_bytes()).hexdigest()
    for key,name in [('evaluator/qualify-fresh-gitops-run.py','qualify-fresh-gitops-run.py'),
                     ('shared/observation_protocol.py','observation_protocol.py'),
                     ('shared/retained_inventory.py','retained_inventory.py'),
                     ('shared/restore_retained_storage.py','restore_retained_storage.py'),
                     ('shared/declared_guard_retirement.py','declared_guard_retirement.py'),
                     ('shared/http_start_evidence.py','http_start_evidence.py'),
                     ('shared/serial_ssh_transport.py','serial_ssh_transport.py'),
                     ('generator/prepare_serial_runtime.py','prepare_serial_runtime.py')]:
        origins[key]=hashlib.sha256((lab/name).read_bytes()).hexdigest()

    def transform(text):
        return (text.replace(OLD_RUN, run)
                .replace(OLD_REMOTE, protocol['remote_root']).replace('7200', str(duration_seconds))
                .replace("ROOT/'repos/transition-readiness/lab/fresh-retained-run'", "HERE/'guards'"))

    files = {name: transform(text) for name, text in source_files.items()}
    # Keep the historical transport template frozen. This reviewed successor
    # quotes OpenSSH configuration paths without changing the pinned trust.
    files['remote.py']=(lab/'serial_ssh_transport.py').read_text()
    guards = {name: transform(text) for name, text in guard_sources.items()}
    digest = protocol_sha256(protocol)
    binding = binding_source(protocol)

    # Every common host-Python operation checks the remote declaration before its
    # original program. Direct setup staging is handled separately below.
    common = files['common.py']
    common = replace_once(common, 'KUBECONFIG=',
        'from protocol_binding import verify, EXPECTED_SHA256\n'
        'PROTOCOL=verify(HERE)\n'
        'KUBECONFIG=')
    common = replace_once(common, 'def host_python(script,timeout=150):\n',
        'def host_python(script,timeout=150):\n'
        f' script="import sys;sys.path.insert(0,{protocol["remote_root"]!r});from protocol_binding import verify;verify({protocol["remote_root"]!r})\\n"+script\n')
    common += '''
def observation_end():
 from observation_protocol import natural_end
 from http_start_evidence import resolve_http_start
 proof=resolve_http_start(HERE)['proof']
 assert proof['observation_protocol_sha256']==EXPECTED_SHA256 and proof['duration_seconds']==PROTOCOL['duration_seconds']
 return natural_end(PROTOCOL,proof['started_utc'])
'''
    files['common.py'] = common
    files['start-host.py'] = replace_once(files['start-host.py'],
        'os.umask(0o077);p=Path(__file__).resolve().parent\n',
        'os.umask(0o077);p=Path(__file__).resolve().parent\n'
        'from protocol_binding import verify,validate_execution_authorization\n'
        'verify(p)\nvalidate_execution_authorization(p)\n')
    files['prepare-gitops-baseline.py'] = files['prepare-gitops-baseline.py'].replace('8100', str(duration_seconds+1200))

    # Host helpers verify before any original side effect. The cloud helper runs
    # locally and therefore binds the parsed state directory instead of BASE.
    for name in GUARDS - {'safe_storage.py', 'cloud_storage.py', 'rollover_setup_window.py'}:
        guards[name] = replace_once(guards[name], 'def main():\n',
            'def main():\n    from protocol_binding import verify\n    verify(BASE)\n')
    guards['cloud_storage.py'] = replace_once(guards['cloud_storage.py'], '    state = args.state_dir.resolve()\n',
        '    state = args.state_dir.resolve()\n    from protocol_binding import verify,verify_retained_inputs\n    verify(state)\n    verify_retained_inputs(state)\n')
    # The previous owned volume uses /dev/sdf. A new isolated volume must use a
    # different attachment hint, without replacing or detaching the earlier one.
    guards['cloud_storage.py'] = guards['cloud_storage.py'].replace('/dev/sdf', '/dev/sdg')
    guards['cloud_storage.py'] = replace_once(guards['cloud_storage.py'],
        "    intent_file = state / 'storage-intent.json'\n",
        "    occupied=[row for row in instance['BlockDeviceMappings'] if row['DeviceName']=='/dev/sdg']\n"
        "    if occupied:\n"
        "        require(len(occupied)==1 and (state/'volume-created.json').is_file() and occupied[0]['Ebs']['VolumeId']==json.loads((state/'volume-created.json').read_text())['VolumeId'], 'New attachment hint already occupied without matching provenance')\n"
        "    intent_file = state / 'storage-intent.json'\n")
    guards['rollover_setup_window.py'] = replace_once(guards['rollover_setup_window.py'],
        ' p=private_directory(args.project_root,args.run_directory)\n',
        ' p=private_directory(args.project_root,args.run_directory)\n import sys;sys.path.insert(0,str(p))\n'
        ' from protocol_binding import verify\n verify(p)\n'
        ' from declared_guard_retirement import validate_retired_guard\n')
    guards['rollover_setup_window.py'] = replace_once(guards['rollover_setup_window.py'],
        'def validate_receipts(window,retired,parked,final,*,window_sha,now):',
        'def validate_receipts(window,retired,parked,final,*,window_sha,expected_guard_session,now):')
    guards['rollover_setup_window.py'] = replace_once(guards['rollover_setup_window.py'],
        " require(retired.get('guard_session_id')==32951 and type(retired.get('guard_exit_code')) is int and retired['guard_exit_code']==0,",
        " require(type(expected_guard_session) is int and expected_guard_session>0 and retired.get('guard_session_id')==expected_guard_session and type(retired.get('guard_exit_code')) is int and retired['guard_exit_code']==0,")
    guards['rollover_setup_window.py'] = replace_once(guards['rollover_setup_window.py'],
        " validate_receipts(window,retired,parked,final,window_sha=hashlib.sha256(window_bytes).hexdigest(),now=dt.datetime.now(dt.timezone.utc))",
        " now=dt.datetime.now(dt.timezone.utc)\n expected_guard_session=validate_retired_guard(p,window,retired,now)\n"
        " validate_receipts(window,retired,parked,final,window_sha=hashlib.sha256(window_bytes).hexdigest(),expected_guard_session=expected_guard_session,now=now)")

    # After restart, restore the older manually mounted pool first. Its helper's
    # initial receipt is one-shot, so select a separate output name in memory and
    # preserve the original proof while retaining the helper's source unchanged.
    resumed = files['prepare-resumed-window.py']
    resumed = replace_once(resumed, 'import base64,json,os,subprocess,sys,time\n',
                           'import base64,json,os,subprocess,sys,time,datetime as dt\n')
    restore_step = '''assert not (HERE/'resume-retained-storage-restored.json').exists(), 'Prior-run pool restore already attempted; inspect before retrying'
restore_script=r\'''import contextlib,io,json,pathlib,sys
b=pathlib.Path(REMOTE)
sys.path[:0]=[str(b),str(b/'guards')]
import restore_retained_storage as helper
helper.OUTPUT_NAME='resume-retained-storage-restored.json'
with contextlib.redirect_stdout(io.StringIO()): helper.main(['--state-dir',str(b)])
print(json.dumps(json.loads((b/'resume-retained-storage-restored.json').read_text())))
\'''
restored=host_python(restore_script,240)
retained=json.loads((HERE/'retained-storage.json').read_text());new_binding=json.loads((HERE/'volume-binding.json').read_text())
required_fields=set(['schema','restored_utc','prior_run','volume_id','root_volume_id','filesystem_uuid','pool','mounted_and_verified','mounted_by_helper','format_performed','guest_actions','all_six_guests_off','autostop_timer_active','prior_disks_modified'])
receipt=restored
assert isinstance(receipt,dict) and set(receipt)==required_fields and receipt.get('schema')=='retained-storage-restore-v1'
assert receipt.get('prior_run')==retained['prior_run'] and receipt.get('volume_id')==retained['binding']['volume_id']
assert receipt.get('root_volume_id')==new_binding['root_volume_id'] and receipt.get('volume_id')!=new_binding['volume_id']
assert receipt.get('filesystem_uuid')==retained['format_intent']['filesystem_uuid'] and receipt.get('pool')==retained['format_intent']['pool']
assert receipt.get('mounted_and_verified') is True and receipt.get('all_six_guests_off') is True and receipt.get('autostop_timer_active') is True
assert receipt.get('format_performed') is False and receipt.get('guest_actions')==[] and receipt.get('prior_disks_modified') is False
restored_at=dt.datetime.fromisoformat(receipt['restored_utc'].replace('Z','+00:00'));assert restored_at.tzinfo is not None and restored_at.utcoffset()==dt.timedelta(0)
fd=os.open(HERE/'resume-retained-storage-restored.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as stream:json.dump(receipt,stream,sort_keys=True);stream.flush();os.fsync(stream.fileno())
'''.replace('REMOTE', repr(protocol['remote_root']))
    resumed = replace_once(resumed, "s=r'''import pathlib,subprocess,json,base64\n", restore_step + "\ns=r'''import pathlib,subprocess,json,base64\n")
    files['prepare-resumed-window.py'] = resumed

    # Gate the baseline entrypoint with the same declared launch budget as the
    # probe itself, including its 30-second start margin and 1,200-second reserve.
    baseline = replace_once(files['begin-full-baseline.py'],
        'from common import HERE,save\n',
        'from common import HERE,save,PROTOCOL\nfrom observation_protocol import validate_launch_budget\n')
    baseline = replace_once(baseline,
        "assert (dt.datetime.fromisoformat(window['parking_start_utc'])-now).total_seconds()>8100",
        "validate_launch_budget(PROTOCOL,proposed_start_utc=now+dt.timedelta(seconds=30),parking_start_utc=window['parking_start_utc'])")
    files['begin-full-baseline.py'] = baseline

    # New retained inventory is collected only after the preceding attempt is
    # parked. Original installer input files remain at their preserved location.
    guards['init_retained.py'] = replace_once(guards['init_retained.py'],
        "    old = json.loads((OLD / 'plan.json').read_text())\n",
        "    old = json.loads((BASE / 'retained-input-plan.json').read_text())\n"
        "    from retained_inventory import canonical_sha256\n"
        "    inventory_receipt=json.loads((BASE/'retained-input-receipt.json').read_text())\n"
        "    require(inventory_receipt['schema']=='retained-inventory-receipt-v1' and inventory_receipt['output_plan_sha256']==canonical_sha256(old), 'Retained inventory plan binding differs')\n"
        "    inventory=old['retained_inventory'];require(inventory_receipt['inventory_sha256']==canonical_sha256(inventory) and inventory['all_six_guests_off'] is True, 'Retained inventory provenance differs')\n")
    guards['init_retained.py'] = replace_once(guards['init_retained.py'],
        "        tree = ET.fromstring(xml)\n",
        "        tree = ET.fromstring(xml)\n"
        "        require(hashlib.sha256(xml.encode()).hexdigest()==inventory['nodes'][i]['xml_sha256'], 'Retained offline XML differs from captured inventory')\n"
        "        cpu=ET.tostring(tree.find('cpu'),encoding='unicode') if tree.find('cpu') is not None else ''\n"
        "        require(original['cpu_profile'] in (cpu,hashlib.sha256(cpu.encode()).hexdigest()), 'Retained CPU profile differs')\n")
    guards['init_retained.py'] = replace_once(guards['init_retained.py'],
        "        require(old_media.startswith('/var/lib/libvirt/images/gobase-20261111/'), 'Retained media path outside prior owned fixture')",
        "        require(old_media == original['media_path'], 'Retained media differs from verified offline inventory')")
    guards['init_retained.py'] = replace_once(guards['init_retained.py'],
        "    write(BASE / 'plan.json', json.dumps(plan, indent=2) + '\\n')",
        f"    plan['observation_protocol_sha256'] = {digest!r}\n    write(BASE / 'plan.json', json.dumps(plan, indent=2) + '\\n')")

    prep = files['prepare-host.py']
    prep = replace_once(prep, "'window.json':(HERE/'window.json').read_text()", 
        "'window.json':(HERE/'window.json').read_text(),"
        "'retained-input-plan.json':(HERE/'retained-input-plan.json').read_text(),"
        "'retained-input-receipt.json':(HERE/'retained-input-receipt.json').read_text(),"
        "'retained_inventory.py':(HERE/'retained_inventory.py').read_text(),"
        "'retained-storage.json':(HERE/'retained-storage.json').read_text(),"
        "'restore_retained_storage.py':(HERE/'guards/restore_retained_storage.py').read_text(),"
        "'run-protocol.json':(HERE/'run-protocol.json').read_text(),"
        "'protocol_binding.py':(HERE/'protocol_binding.py').read_text(),"
        "'observation_protocol.py':(HERE/'observation_protocol.py').read_text()")
    prep=replace_once(prep,
        "for name,resultfile in [('mount_storage.py','storage-mounted.json'),('init_retained.py','prepared-inputs.json')]:",
        "for name,resultfile in [('restore_retained_storage.py','retained-storage-restored.json'),('mount_storage.py','storage-mounted.json'),('init_retained.py','prepared-inputs.json')]:")
    prep=replace_once(prep,
        " r=run('python3 "+protocol['remote_root']+"/'+name,150)",
        " r=run('python3 "+protocol['remote_root']+"/'+name+(' --state-dir "+protocol['remote_root']+"' if name=='restore_retained_storage.py' else ''),150)")
    files['prepare-host.py'] = prep

    http = files['start-http.py']
    http = replace_once(http, "from common import HERE,ROOT,run,save\n",
        "from common import HERE,ROOT,run,save,PROTOCOL\nfrom protocol_binding import EXPECTED_SHA256\n")
    http = replace_once(http, "import importlib.util,json\n", 
        f"import importlib.util,json,sys,datetime\nsys.path.insert(0,{protocol['remote_root']!r})\n"
        f"from protocol_binding import verify\nfrom observation_protocol import validate_launch_budget\np=verify({protocol['remote_root']!r})\n"
        f"window=json.loads(open({protocol['remote_root']!r}+'/window.json').read())\n"
        "validate_launch_budget(p,proposed_start_utc=datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(seconds=30),parking_start_utc=window['parking_start_utc'])\n")
    http = replace_once(http, "proof={{'pid':pid,", f"proof={{{{'observation_protocol_sha256':{digest!r},'pid':pid,")
    # Recheck the actual header start against the same absolute parking budget.
    http = replace_once(http, "(p/'http-process.json').write_text",
        f"import sys;sys.path.insert(0,{protocol['remote_root']!r})\nfrom protocol_binding import verify\nfrom observation_protocol import validate_launch_budget,validate_process_argv\n"
        "decl=verify(p);window=json.loads((p/'window.json').read_text())\n"
        "validate_process_argv(decl,[a.decode() for a in argv if a])\n"
        "validate_launch_budget(decl,proposed_start_utc=header['started_utc'],parking_start_utc=window['parking_start_utc'])\n"
        "(p/'http-process.json').write_text")
    files['start-http.py'] = http

    join_media = files['prepare-join-media.py']
    join_media = replace_once(join_media, 'from common import HERE, host_python\n',
        'from common import HERE, host_python\nfrom http_start_evidence import resolve_http_start\n')
    join_media = replace_once(join_media,
        '    start = read("http-start-receipt.json")\n    if start.get("exit") != 0:\n        raise ValueError("Continuous HTTP probe did not start successfully")',
        '    resolve_http_start(HERE)')
    join_media = replace_once(join_media, 'def verify_http(fixture):\n    code =',
        'def verify_http(fixture):\n    http_start = resolve_http_start(HERE)\n    code =')
    join_media = replace_once(join_media,
        '    if proof.get("valid") is not True:\n        raise ValueError("Continuous HTTP process proof failed")\n    return proof',
        '    if proof.get("valid") is not True:\n        raise ValueError("Continuous HTTP process proof failed")\n'
        '    bound = http_start["proof"]\n'
        '    if any(proof.get(k) != bound.get(k) for k in ("started_utc", "pid", "proc_start_ticks", "proc_cmdline_sha256", "probe_script_sha256", "url", "expected_sha256")):\n'
        '        raise ValueError("Remote HTTP worker differs from the accepted launch proof")\n'
        '    proof["http_start_evidence"] = http_start["provenance"]\n    return proof')
    files['prepare-join-media.py'] = join_media

    confirm = files['confirm-topology.py']
    confirm = replace_once(confirm, 'import base64\nimport glob\n',
        'import base64\nimport glob\nimport os\n')
    confirm = replace_once(confirm, 'from common import HERE, host_python, save\n',
        'from common import HERE, host_python, save, PROTOCOL\n'
        'from http_start_evidence import resolve_http_start\n'
        'from protocol_binding import validate_execution_authorization\n'
        'execution_authorization=validate_execution_authorization(HERE)\n'
        'execution_authorization_sha256=execution_authorization["sha256"]\n')
    confirm = replace_once(confirm,
        'contract = read("execution-contract.json")\nassert contract["topology_confirmation_authorized"] is True',
        'assert execution_authorization["record"]["topology_confirmation_authorized"] is True')
    confirm = replace_once(confirm,
        'assert read("http-start-receipt.json")["exit"] == 0',
        "http_start=resolve_http_start(HERE)\nassert marker['gates']['http_start_evidence']==http_start['provenance']")
    confirm = replace_once(confirm,
        "marker=load('first-mutation.json');events=load('case-events-progress.json')",
        "marker=load('first-mutation.json');events=load('case-events-progress.json');http_start_provenance=marker['gates']['http_start_evidence']")
    confirm = replace_once(confirm,
        "http=[json.loads(x) for x in (b/'http-continuous.jsonl').read_text().splitlines()];proof=load('http-process.json')",
        "http=[json.loads(x) for x in (b/'http-continuous.jsonl').read_text().splitlines()];proof=load('http-process.json')\nassert hashlib.sha256(json.dumps(proof,sort_keys=True,separators=(',',':')).encode()).hexdigest()==http_start_provenance['proof_sha256']")
    confirm = replace_once(confirm,
        "'native_enrollment_operator_approvals':len(approved),",
        "'native_enrollment_operator_approvals':len(approved),'http_start_evidence':http_start_provenance,")
    confirm = replace_once(confirm,
        'assert x["first_mutation_utc"] == marker["first_mutation_utc"]',
        'assert x["first_mutation_utc"] == marker["first_mutation_utc"]\nassert x["http_start_evidence"] == http_start["provenance"]')
    confirm = replace_once(confirm,
        'for node in ("master-1", "master-2"):\n    consumed = read("serving-consumed-" + node + ".json")',
        'serving_receipts = {}\nfor node in ("master-1", "master-2"):\n    consumed = read("serving-consumed-" + node + ".json")')
    confirm = replace_once(confirm,
        '    assert consumed["csr"] == serving["name"] and consumed["uid"] == serving["uid"]\napproval_payload =',
        '    assert consumed["csr"] == serving["name"] and consumed["uid"] == serving["uid"]\n'
        '    receipt_path = HERE / ("serving-consumed-" + node + ".json")\n'
        '    receipt_stat = receipt_path.lstat()\n'
        '    assert receipt_path.is_file() and not receipt_path.is_symlink() and receipt_stat.st_uid == os.getuid() and receipt_stat.st_mode & 0o077 == 0 and receipt_stat.st_mode & 0o777 == 0o600\n'
        '    receipt_raw = receipt_path.read_bytes()\n'
        '    assert json.loads(receipt_raw) == consumed\n'
        '    serving_receipts[node] = {"raw_base64": base64.b64encode(receipt_raw).decode(), "sha256": hashlib.sha256(receipt_raw).hexdigest()}\n'
        'serving_receipt_hashes = {node: entry["sha256"] for node, entry in serving_receipts.items()}\n'
        'serving_payload = base64.b64encode(json.dumps(serving_receipts, sort_keys=True).encode()).decode()\n'
        'stage_script_template = r\'\'\'import base64,hashlib,json,os,pathlib,stat\n'
        'b=pathlib.Path(REMOTE_ROOT)\n'
        'entries=json.loads(base64.b64decode(\'SERVING_PAYLOAD\',validate=True))\n'
        'assert isinstance(entries,dict) and set(entries)=={\'master-1\',\'master-2\'}\n'
        'result={}\n'
        'for node in (\'master-1\',\'master-2\'):\n'
        ' name=\'serving-consumed-\'+node+\'.json\';entry=entries[node]\n'
        ' raw=base64.b64decode(entry[\'raw_base64\'],validate=True);expected=entry[\'sha256\']\n'
        ' assert hashlib.sha256(raw).hexdigest()==expected\n'
        ' value=json.loads(raw);assert value.get(\'status\')==\'Passed\' and value.get(\'node\')==node and isinstance(value.get(\'csr\'),str) and isinstance(value.get(\'uid\'),str)\n'
        ' path=b/name\n'
        ' if path.exists() or path.is_symlink():\n'
        '  st=path.lstat();assert stat.S_ISREG(st.st_mode) and not stat.S_ISLNK(st.st_mode) and st.st_uid==os.getuid() and stat.S_IMODE(st.st_mode)==0o600\n'
        '  actual=path.read_bytes();assert actual==raw,\'A different serving-consumption receipt already exists\'\n'
        ' else:\n'
        '  fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)\n'
        '  with os.fdopen(fd,\'wb\') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())\n'
        '  dfd=os.open(b,os.O_RDONLY);os.fsync(dfd);os.close(dfd);actual=path.read_bytes()\n'
        ' assert hashlib.sha256(actual).hexdigest()==expected\n'
        ' result[node]=expected\n'
        'print(json.dumps({\'files\':result},sort_keys=True))\n'
        '\'\'\'\n'
        'stage_script = stage_script_template.replace(\'REMOTE_ROOT\', repr(PROTOCOL[\'remote_root\'])).replace(\'SERVING_PAYLOAD\', serving_payload)\n'
        'staged_serving = host_python(stage_script, 45)\n'
        'assert staged_serving == {\'files\': serving_receipt_hashes}\n'
        'approval_payload =')
    confirm = replace_once(confirm,
        "script = r'''import datetime as dt,hashlib,json,os,pathlib,subprocess, time",
        "script = r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess, time")
    confirm = replace_once(confirm,
        "approval_bundle=json.loads(__import__('base64').b64decode('APPROVAL_PAYLOAD'))",
        "approval_bundle=json.loads(__import__('base64').b64decode('APPROVAL_PAYLOAD'))\n"
        "serving_receipt_sha256=json.loads(base64.b64decode('SERVING_RECEIPT_HASHES',validate=True))")
    confirm = replace_once(confirm,
        "marker2={'confirmed_utc':now.isoformat(),",
        "marker2={'execution_authorization_sha256':'AUTH_SHA','serving_consumption_receipt_sha256':serving_receipt_sha256,'confirmed_utc':now.isoformat(),")
    confirm = replace_once(confirm,
        ".replace('MARKER_HASH', marker_hash).replace('APPROVAL_PAYLOAD', approval_payload)",
        ".replace('MARKER_HASH', marker_hash).replace('APPROVAL_PAYLOAD', approval_payload)"
        ".replace('AUTH_SHA', execution_authorization_sha256)"
        ".replace('SERVING_RECEIPT_HASHES', base64.b64encode(json.dumps(serving_receipt_hashes,sort_keys=True).encode()).decode())")
    confirm = replace_once(confirm,
        'x = host_python(script, 200)\nsave("topology-confirmation-result.json", x)',
        'x = host_python(script, 200)\n'
        'assert x["execution_authorization_sha256"] == execution_authorization_sha256\n'
        'assert x["serving_consumption_receipt_sha256"] == serving_receipt_hashes\n'
        'save("topology-confirmation-result.json", x)')
    files['confirm-topology.py'] = confirm

    verify_topology = files['verify-topology-completion.py']
    verify_topology = replace_once(verify_topology,
        'from common import HERE, ROOT, host_python, save\n',
        'from common import HERE, ROOT, host_python, save\nimport hashlib\nfrom http_start_evidence import resolve_http_start\n')
    verify_topology = replace_once(verify_topology,
        'http_proof = read("http-start-receipt.json")\nassert http_proof["exit"] == 0',
        'http_start = resolve_http_start(HERE)\nhttp_start_provenance = http_start["provenance"]\nassert marker["gates"]["http_start_evidence"] == confirmation["http_start_evidence"] == http_start_provenance')
    verify_topology = replace_once(verify_topology,
        '"interventions_during_topology": [],',
        '"interventions_during_topology": [],\n    "http_start_evidence": http_start_provenance,\n    "harness_interventions": http_start_provenance["harness_interventions"],')
    verify_topology = replace_once(verify_topology,
        'host_script = "import base64,json,os,pathlib;',
        'host_script = "import base64,hashlib,json,os,pathlib;')
    verify_topology = replace_once(verify_topology,
        'os.replace(tmp,p)"\nhost_python(host_script, 45)',
        'os.replace(tmp,p); receipt={\'run\':new[\'run\'],\'first_mutation_utc\':new[\'first_mutation_utc\'],\'confirmed_utc\':new[\'confirmed_utc\'],\'converged_utc\':new[\'converged_utc\'],\'sha256\':hashlib.sha256(p.read_bytes()).hexdigest()}; print(json.dumps(receipt,sort_keys=True))"\n'
        'remote_event_receipt=host_python(host_script, 45)\n'
        'expected_event_sha256=hashlib.sha256(json.dumps(events,indent=2).encode()).hexdigest()\n'
        'assert remote_event_receipt == {"run":events["run"],"first_mutation_utc":events["first_mutation_utc"],"confirmed_utc":events["confirmed_utc"],"converged_utc":events["converged_utc"],"sha256":expected_event_sha256}')
    files['verify-topology-completion.py'] = verify_topology

    marker = files['mark-first-addition.py']
    marker = replace_once(marker, 'from common import HERE, host_python, save\n',
        'from common import HERE, host_python, save\nfrom http_start_evidence import resolve_http_start\n')
    marker = replace_once(marker,
        "payload={'qualification':q,'etcd':e,'fixture':f,'baseline':baseline,'identity':identity,'object_uids':objects,'window':read('window.json')}",
        "http_start=resolve_http_start(HERE)\npayload={'qualification':q,'etcd':e,'fixture':f,'baseline':baseline,'identity':identity,'object_uids':objects,'window':read('window.json'),'http_start_evidence':http_start['provenance']}")
    marker = replace_once(marker,
        "assert (dt.datetime.fromisoformat(c['window']['parking_start_utc'])-now).total_seconds()>"+str(duration_seconds)+",'Insufficient full-observation budget before parking'",
        "from observation_protocol import validate_first_mutation_budget\n"
        "protocol=verify(b)\n"
        "header_raw=(b/'http-continuous.jsonl').read_bytes().splitlines()[0];header=json.loads(header_raw)")
    marker = replace_once(marker,
        "assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'\nvalue={'run':p['run'],",
        "assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'\nmutation_utc=dt.datetime.now(dt.timezone.utc)\nc['observation_budget']=validate_first_mutation_budget(protocol,original_start_utc=header['started_utc'],baseline_start_utc=c['baseline']['window_started_utc'],parking_start_utc=c['window']['parking_start_utc'],now_utc=mutation_utc)\nvalue={'run':p['run'],")
    marker = replace_once(marker,
        "'first_mutation_utc':dt.datetime.now(dt.timezone.utc).isoformat()",
        "'first_mutation_utc':mutation_utc.isoformat()")
    marker = replace_once(marker,
        "h=json.loads((b/'http-continuous.jsonl').read_text().splitlines()[0]);assert h['model']=='fixed-cadence-bounded' and h['max_in_flight']==6",
        "h=json.loads((b/'http-continuous.jsonl').read_text().splitlines()[0]);assert h['model']=='fixed-cadence-bounded' and h['max_in_flight']==6\n  assert dt.datetime.fromisoformat(h['started_utc'].replace('Z','+00:00'))==dt.datetime.fromisoformat(proof['started_utc'].replace('Z','+00:00'))==dt.datetime.fromisoformat(c['baseline']['window_started_utc'].replace('Z','+00:00'))==dt.datetime.fromisoformat(header['started_utc'].replace('Z','+00:00'))")
    marker = replace_once(marker,
        "proof=json.loads((b/file).read_text());proc=pathlib.Path('/proc')/str(proof['pid']);st=",
        "proof=json.loads((b/file).read_text());\n if kind=='http':assert hashlib.sha256(json.dumps(proof,sort_keys=True,separators=(',',':')).encode()).hexdigest()==c['http_start_evidence']['proof_sha256']\n proc=pathlib.Path('/proc')/str(proof['pid']);st=")
    marker = replace_once(marker, "value={'run':p['run'],", f"value={{'observation_protocol_sha256':{digest!r},'run':p['run'],")
    marker = replace_once(marker, "events={'run':value['run'],", f"events={{'observation_protocol_sha256':{digest!r},'run':value['run'],")
    files['mark-first-addition.py'] = marker
    files['confirm-topology.py'] = replace_once(files['confirm-topology.py'],
        "marker2={'execution_authorization_sha256':'AUTH_SHA','serving_consumption_receipt_sha256':serving_receipt_sha256,'confirmed_utc':",
        f"marker2={{'observation_protocol_sha256':{digest!r},'execution_authorization_sha256':'AUTH_SHA','serving_consumption_receipt_sha256':serving_receipt_sha256,'confirmed_utc':")

    # Observation deadlines are declared from the original HTTP end before these
    # waits start. Preserve every readiness predicate and a capture/boot reserve.
    for count, reserve in (('two', 3600 + 120), ('three', 2400 + 180)):
        name = f'await-{count}-node-health.py'
        files[name] = replace_once(files[name], 'end=time.monotonic()+1200;stable=None',
            'from common import observation_end\n'
            f'end=time.monotonic()+max(0,(observation_end()-dt.timedelta(seconds={reserve})-dt.datetime.now(dt.timezone.utc)).total_seconds());stable=None')
        files[name] = files[name].replace('not stable within20minutes', 'not stable before the declared absolute admission deadline')
    for name in ('start-first-add.py', 'start-second-add.py'):
        files[name] = files[name].replace("'await-two-node-health.py',[],1500", f"'await-two-node-health.py',[],{duration_seconds+600}")
        files[name] = files[name].replace("'await-three-node-health.py',[],1500", f"'await-three-node-health.py',[],{duration_seconds+600}")
    files['start-second-add.py'] = replace_once(files['start-second-add.py'],
        "marker=json.loads((HERE/'first-mutation.json').read_text());start=json.loads((HERE/'http-start-receipt.json').read_text());assert start['exit']==0\nproof=None\nfor line in start['stdout'].splitlines():\n try:item=json.loads(line)\n except ValueError:continue\n if isinstance(item,dict) and 'http_process' in item:proof=item['http_process']\nassert proof and proof['duration_seconds']=="+str(duration_seconds),
        "from http_start_evidence import resolve_http_start\nmarker=json.loads((HERE/'first-mutation.json').read_text());resolved=resolve_http_start(HERE);proof=resolved['proof']\nassert marker['gates']['http_start_evidence']==resolved['provenance'] and proof['duration_seconds']=="+str(duration_seconds))
    files['start-second-add.py'] = replace_once(files['start-second-add.py'],
        "cutoff=dt.datetime.fromisoformat(proof['started_utc'])+dt.timedelta(seconds=3600)",
        f"cutoff=dt.datetime.fromisoformat(proof['started_utc'])+dt.timedelta(seconds={duration_seconds-3600})")

    files['continue-topology.py'] = replace_once(files['continue-topology.py'],
        "start=json.loads((HERE/'http-start-receipt.json').read_text());assert start['exit']==0\nproofs=[]\nfor line in start['stdout'].splitlines():\n try:item=json.loads(line)\n except ValueError:continue\n if isinstance(item,dict) and 'http_process' in item:proofs.append(item['http_process'])\nassert len(proofs)==1 and proofs[0]['duration_seconds']=="+str(duration_seconds)+"\nhttp_end=dt.datetime.fromisoformat(proofs[0]['started_utc'])+dt.timedelta(seconds="+str(duration_seconds)+")",
        "from http_start_evidence import resolve_http_start\nhttp_start=resolve_http_start(HERE);proof=http_start['proof']\nassert marker['gates']['http_start_evidence']==http_start['provenance'] and proof['duration_seconds']=="+str(duration_seconds)+"\nhttp_end=dt.datetime.fromisoformat(proof['started_utc'])+dt.timedelta(seconds="+str(duration_seconds)+")")

    # Do not carry dated recovery scripts or fixed wall-clock observation bounds
    # into a fresh attempt. Natural completion is always derived from the header.
    files['follow-original-http-completion.py'] = '''"""Collect the declared original observer; never start or restart one."""
import datetime as dt,json,os,subprocess,sys,time
from common import HERE,PROTOCOL,observation_end,save
os.umask(0o077);end=observation_end()
with (HERE/'http-completion-follower-start.json').open('x') as f:
 json.dump({'original_end_utc':end.isoformat()},f);f.flush();os.fsync(f.fileno())
while dt.datetime.now(dt.timezone.utc)<end-dt.timedelta(seconds=60):
 time.sleep(min(30,max(0,(end-dt.timedelta(seconds=60)-dt.datetime.now(dt.timezone.utc)).total_seconds())))
r=subprocess.run([sys.executable,str(HERE/'await-completed-http.py')],timeout=700);assert r.returncode==0
x=json.loads((HERE/'http-natural-completion.json').read_text());s=x['summary']
assert s['observation_complete'] is True and s['interrupted'] is False and s['considered_slots']==PROTOCOL['duration_seconds']
assert dt.datetime.fromisoformat(s['finished_utc'])>=end
save('http-completion-follower-result.json',{'status':'Collected declared natural completion','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat()})
'''

    evaluator = transform((lab / 'qualify-fresh-gitops-run.py').read_text())
    evaluator = replace_once(evaluator, 'HERE=Path(__file__).resolve().parent',
        "HERE=Path(__file__).resolve().parent/'evaluation'")
    evaluator = replace_once(evaluator, ' try:\n  marker=',
        ' try:\n  from protocol_binding import verify, EXPECTED_SHA256\n  from http_start_evidence import resolve_http_start\n  from observation_protocol import validate_first_mutation_budget\n  protocol=verify(directory)\n  http_start=resolve_http_start(directory);http_start_provenance=http_start["provenance"]\n  marker=')
    evaluator = replace_once(evaluator, "  first=utc(marker['first_mutation_utc']);", 
        "  need(marker['observation_protocol_sha256']==confirmation['observation_protocol_sha256']==EXPECTED_SHA256,'Declaration receipt binding differs')\n  need(marker['gates']['http_start_evidence']==confirmation['http_start_evidence']==topology['http_start_evidence']==http_start_provenance,'HTTP start evidence provenance differs across case receipts')\n  budget=marker['gates']['observation_budget']\n  expected_budget=validate_first_mutation_budget(protocol,original_start_utc=http_start['proof']['started_utc'],baseline_start_utc=marker['gates']['baseline']['window_started_utc'],parking_start_utc=marker['gates']['window']['parking_start_utc'],now_utc=marker['first_mutation_utc'])\n  need(budget==expected_budget,'First-mutation budget differs from recomputed original observation budget')\n  details['http_start_evidence']=http_start_provenance\n  details['observation_budget']=budget\n  first=utc(marker['first_mutation_utc']);")
    evaluator = evaluator.replace(
        "return {'case':'GITOPS-01','run':RUN,'status':'Passed' if not failures else 'Incomplete','evaluated_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'failures':failures,'evidence':details,'availability_verdict':'Not graded','scope':'Fresh OS on retained virtual hardware; exploratory pinned release only. Recorded HTTP failures remain measured failures; no availability SLA or production support claim.'}",
        "result={'case':'GITOPS-01','run':RUN,'status':'Passed' if not failures else 'Incomplete','evaluated_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'failures':failures,'evidence':details,'availability_verdict':'Not graded','scope':'Fresh OS on retained virtual hardware; exploratory pinned release only. Recorded HTTP failures remain measured failures; no availability SLA or production support claim.'}\n if details.get('http_start_evidence',{}).get('mode')=='verified-existing-worker':\n  result['harness_interventions']=details['http_start_evidence']['harness_interventions']+[{'kind':'pre-mutation observation budget correction','observation_budget':details['observation_budget']} ]\n return result")

    files['capture.py']=files['capture.py'].replace("repo/'lab/check-baseline.py'", "HERE/'evaluation/check-baseline.py'").replace("repo/'lab/qualify-sno.py'", "HERE/'evaluation/qualify-sno.py'")
    files['capture.py']=replace_once(files['capture.py'],
        "prior_roots=[ROOT/'lab/private/remaining-enrollment-20261111',ROOT/'lab/private/gitops-fresh-20261111',ROOT/'lab/private/gitops-resume-20261112']",
        "prior_roots=[ROOT/'lab/private'/name for name in json.loads((HERE/'prior-run-directories.json').read_text())]")
    files['verify-topology-completion.py']=replace_once(files['verify-topology-completion.py'],
        'evaluator_path = ROOT / "repos/transition-readiness/lab/check-gitops-01-convergence.py"',
        'evaluator_path = HERE / "evaluation/check-gitops-01-convergence.py"')
    rendered = dict(files)
    rendered.update({'guards/' + name: text for name, text in guards.items()})
    # This helper intentionally retains the prior pool identity: it can only
    # remount that preserved filesystem, never format it or boot a guest.
    rendered['guards/restore_retained_storage.py']=(lab/'restore_retained_storage.py').read_text()
    shared = (lab / 'observation_protocol.py').read_text()
    rendered.update({'protocol_binding.py': binding, 'observation_protocol.py': shared,
                     'guards/protocol_binding.py': binding, 'guards/observation_protocol.py': shared,
                     'guards/retained_inventory.py':(lab/'retained_inventory.py').read_text(),
                     'retained_inventory.py':(lab/'retained_inventory.py').read_text(),
                     'evaluate-full.py': evaluator})
    rendered['declared_guard_retirement.py']=(lab/'declared_guard_retirement.py').read_text()
    rendered['http_start_evidence.py']=(lab/'http_start_evidence.py').read_text()
    rendered.update({'evaluation/'+name:(lab/name).read_text() for name in EVALUATION_FILES})
    rendered['prior-run-directories.json']=json.dumps([
        'remaining-enrollment-20261111','gitops-fresh-20261111',
        'gitops-resume-20261112',OLD_RUN],indent=2)+'\n'
    for name, text in rendered.items():
        if name.endswith('.py'):
            ast.parse(text, filename=name)
        if name not in ('observation_protocol.py', 'guards/observation_protocol.py',
                        'guards/restore_retained_storage.py','prior-run-directories.json') and (
                OLD_REMOTE in text or re.search(re.escape(OLD_RUN)+r"(?=[/'\"]|$)",text)):
            raise ValueError('Historical run binding survived rendering: ' + name)
    # No output is created until every source anchor and compilation check passes.
    output.mkdir(mode=0o700, parents=False)
    (output/'guards').mkdir(mode=0o700)
    (output/'evaluation').mkdir(mode=0o700)
    for name, text in rendered.items():
        path = output/name
        with path.open('x') as stream:
            os.chmod(path,0o600);stream.write(text)
    (output/'run-protocol.json').write_text(json.dumps(protocol,indent=2)+'\n')
    (output/'run-protocol.json').chmod(0o600)
    manifest={'run':run,'observation_protocol_sha256':digest,'source_only':True,
              'source_inputs':origins,'files':{name:hashlib.sha256(text.encode()).hexdigest() for name,text in sorted(rendered.items())}}
    (output/'generated-source-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    (output/'generated-source-manifest.json').chmod(0o600)
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True)
    parser.add_argument('--duration-seconds',type=int,choices=(7200,10800),required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    manifest=build_run(args.output,args.run,args.duration_seconds)
    print(json.dumps({'run':manifest['run'],'source_only':True,'files':len(manifest['files']),'protocol_sha256':manifest['observation_protocol_sha256']}))


if __name__=='__main__':
    main()
