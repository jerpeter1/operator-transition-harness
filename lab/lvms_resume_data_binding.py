"""Translate a host device number only through the qualified HA restart mapping."""
import copy
import hashlib
import json
from pathlib import Path
import lvms_park_setup as park


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def translate_candidate(candidate, prior, prestart, current):
    stable = ('path', 'realpath', 'inode', 'mode', 'regular_file', 'symlink')
    park.require(all(prior.get(k) == prestart.get(k) == current.get(k) for k in stable),
                 'Retained data-file identity differs across the qualified restart')
    park.require(candidate['path'] == prior['path'] and candidate['realpath'] == prior['realpath'] and
                 candidate['inode'] == prior['inode'] and candidate['device'] == prior['device'] and
                 current['device'] == prestart['device'] and current['regular_file'] is True and
                 current['symlink'] is False, 'Retained data-device mapping is not the qualified restart mapping')
    result = copy.deepcopy(candidate)
    result['device'] = current['device']
    return result


def rebind_candidate(base, plan, candidate):
    base = Path(base); w = base / 'case-window-03'
    window = park.read_json(w / 'window.json', 'HA continuation window')
    park.require(Path('/proc/sys/kernel/random/boot_id').read_text().strip() == window['host_boot_id'],
                 'Current host boot differs from the HA continuation')
    prior_raw = park.read_plain_bytes(base / window['prior_host_raw_filename'], 'Prior offline host map')
    park.require(sha(prior_raw) == window['prior_host_raw_sha256'], 'Pinned prior offline map changed')
    prior = json.loads(prior_raw)
    prestart_raw = park.read_plain_bytes(w / 'ha-resume-boot-v2-prestart-capture.json', 'Qualified HA prestart map')
    prestart = json.loads(prestart_raw)
    boot = park.read_json(w / 'ha-resume-boot-v2-result.json', 'Qualified HA restart result')
    intent_raw = park.read_plain_bytes(w / 'ha-resume-boot-v2-intent.json', 'HA restart intent')
    park.require(boot['intent_sha256'] == sha(intent_raw) and boot['old_guests_remain_off'] is True and
                 prestart['window_sha256'] == sha((w/'window.json').read_bytes()) and
                 boot['source_sha256'] == prestart['source_sha256'] and
                 boot['source_sha256']['resume-ha-window-v2.py'] ==
                 '9852b609bedcf7c07394694621d79b9c7babf95ce32e1e80f3523d0abebdc292',
                 'HA restart source/window/intent binding differs')
    host = prestart['host_capture']
    park.require(prestart['host_capture_sha256'] == sha(json.dumps(host, sort_keys=True, separators=(',', ':')).encode()),
                 'Qualified HA prestart raw map changed')
    mounts = park.json_command(['findmnt','--json','--mountpoint',plan['pool_root'],'-o','SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])['filesystems']
    park.require(len(mounts) == 1, 'Current pool mount is ambiguous')
    mount = mounts[0]
    park.require(mount['target'] == plan['pool_root'] and mount['uuid'] == prior['pool_mount']['uuid'] ==
                 host['pool_mount']['uuid'] == 'd393b43f-74f5-4258-a062-0ec58abafaf6' and
                 mount['fstype'] == 'xfs' and 'rw' in mount['options'].split(',') and
                 park.command(['lsblk','-ndo','SERIAL',mount['source']]).strip() == 'vol0feed281b9c216829',
                 'Current pool EBS/XFS identity differs from the qualified HA mapping')
    path = candidate['path']
    park.require(Path(path).parent == Path(plan['pool_root']) and
                 Path(path).name in {'master-1-lvms-data.qcow2','master-2-lvms-data.qcow2'},
                 'HA device-number translation is restricted to the two added data files')
    current = park.stat_paths([path])[0]
    # stat_paths omits mode in some historical helpers; capture it independently.
    mode = park.json_command(['sudo','python3','-c','import os,stat,json,sys;print(json.dumps(stat.S_IMODE(os.lstat(sys.argv[1]).st_mode)))',path])
    current['mode'] = mode
    translated = translate_candidate(candidate, prior['backing_file_metadata'][path],
                                     host['backing_file_metadata'][path], current)
    return translated, {'schema':'lvms-ha-data-device-rebind-v1','prior_device':candidate['device'],
        'current_device':translated['device'],'inode':translated['inode'],
        'prior_host_raw_sha256':sha(prior_raw),'prestart_capture_sha256':sha(prestart_raw),
        'boot_result_sha256':sha((w/'ha-resume-boot-v2-result.json').read_bytes()),'pool_mount':mount}
