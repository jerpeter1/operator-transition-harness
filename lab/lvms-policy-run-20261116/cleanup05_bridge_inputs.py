"""Bind the exact closed Window04 inputs into a new Window05 continuity receipt."""
from pathlib import Path
import hashlib,json

def window04_bridge_bindings(base):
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
