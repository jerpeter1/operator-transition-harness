"""Bind the exact closed Window04 and Window05 inputs into Window06 continuity."""
from pathlib import Path
import hashlib,json

def _window04_bridge_bindings(base):
    base=Path(base);old=base/'case-window-04'
    def checked(parent,name):
        path=parent/name
        if Path(name).name!=name or not path.is_file() or path.is_symlink():
            raise ValueError('Missing or unsafe historical bridge input: '+name)
        raw=path.read_bytes();return json.loads(raw),hashlib.sha256(raw).hexdigest()
    result={}
    for role,name in [('window04_runtime_receipt','cleanup-ha-live-check-20261117T043828942756Z.json'),('window04_stop_result','lvms-final-ha-stop-window04-v3-result.json'),('window04_stop_raw','final-ha-offline-host-raw-v3.json')]:
        value,digest=checked(old,name);result[role+'_filename']=name;result[role+'_sha256']=digest
        if role=='window04_runtime_receipt':runtime=value
    for role,name in [('window04_window','window.json'),('window04_boot_result','ha-resume-boot-result.json'),('window04_prestart','ha-resume-boot-prestart-capture.json')]:
        _,result[role+'_sha256']=checked(old,name)
    _,result['window04_runtime_raw_sha256']=checked(old,runtime['raw_filename'])
    if runtime.get('assessment')!='Observed' or runtime.get('phase')!='before' or runtime.get('raw_sha256')!=result['window04_runtime_raw_sha256']:
        raise ValueError('Historical qualified runtime/raw binding differs')
    for role,relative in [('window04_primary_blocked_result','cleanup-execution/result.json'),('window04_supplemental_blocked_result','supplemental-cleanup04-execution-v1/result.json')]:
        path=old/relative;value,digest=checked(path.parent,path.name)
        if value.get('assessment')!='Blocked' or value.get('exit')!=2:raise ValueError('Historical parent is not the preserved Blocked result')
        result[role+'_sha256']=digest
    for role,name in [('window04_primary_outcome','lvms03-window04-outcome.json'),('window04_supplemental_outcome','cleanup04-supplemental-parent-outcome.json')]:
        value,result[role+'_sha256']=checked(base,name)
        if value.get('assessment')!='Blocked':raise ValueError('Historical outcome changed')
    return result


def historical_bridge_bindings(base):
    base=Path(base);old=base/'case-window-05';result=_window04_bridge_bindings(base)
    def checked(parent,name):
        path=parent/name
        if Path(name).name!=name or not path.is_file() or path.is_symlink():raise ValueError('Missing or unsafe Window05 bridge input: '+name)
        raw=path.read_bytes();return json.loads(raw),hashlib.sha256(raw).hexdigest()
    for role,name in [('window05_runtime_receipt','cleanup-ha-live-check-20261117T054610342002Z.json'),('window05_stop_result','lvms-final-ha-stop-window05-v3-result.json'),('window05_stop_raw','final-ha-offline-host-raw-v3.json')]:
        value,digest=checked(old,name);result[role+'_filename']=name;result[role+'_sha256']=digest
        if role=='window05_runtime_receipt':runtime=value
    for role,name in [('window05_window','window.json'),('window05_boot_result','ha-resume-boot-result.json'),('window05_prestart','ha-resume-boot-prestart-capture.json'),('window05_identity_summary','identity-stability-qualified-summary.json'),('window05_no_mutation_closure','cleanup05-no-mutation-closure.json')]:
        _,result[role+'_sha256']=checked(old,name)
        if role=='window05_identity_summary':result[role+'_filename']=name
    _,result['window05_runtime_raw_sha256']=checked(old,runtime['raw_filename'])
    if runtime.get('assessment')!='Observed' or runtime.get('phase')!='before' or runtime.get('raw_sha256')!=result['window05_runtime_raw_sha256']:raise ValueError('Window05 runtime/raw comparison is not qualified')
    blocked,result['window05_primary_blocked_result_sha256']=checked(old/'cleanup05-execution','result.json')
    if blocked.get('assessment')!='Blocked' or blocked.get('exit')!=2:raise ValueError('Window05 original Blocked result changed')
    outcome,result['window05_outcome_sha256']=checked(base,'lvms03-window05-outcome.json')
    result['window05_outcome_filename']='lvms03-window05-outcome.json'
    if outcome.get('assessment')!='Blocked':raise ValueError('Window05 original outcome changed')
    held,result['window05_held_runtime_summary_sha256']=checked(old/'cleanup05-held-final-readonly','result.json')
    result['window05_held_runtime_summary_filename']='cleanup05-held-final-readonly/result.json'
    if held.get('assessment')!='RuntimeObservedCleanupStillHeld' or held.get('runtime_receipt')!=result['window05_runtime_receipt_filename']:raise ValueError('Window05 held-final runtime summary differs')
    return result
