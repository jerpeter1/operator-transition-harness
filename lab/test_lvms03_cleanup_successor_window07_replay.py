"""Full real Window07 guards over explicitly synthetic current07 I/O.

Historical03-06 bytes are unchanged. Current07 borrows06 observations and models
its clock/window/source/hostboot bindings. No live07 result is claimed.
"""
import datetime as dt
import builtins
import copy
import base64
import shlex
import xml.etree.ElementTree as ET
import os
import hashlib
import importlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from lab import test_lvms03_cleanup_successor_window06_v2_preview as fixtures

RECOVERED = fixtures.ROOT / 'lab/private/lvms-full-20261116-policy1/source-retrieval-20261117-v2'
ORIGINALS = RECOVERED / 'original-inputs'
COPY_RECEIPT = RECOVERED / 'copy-reverified.json'
ORIGINAL_NAMES = (
    'lvms-workload-index-manifest.json', 'lvms-workload-leaf-manifest.json',
    'lvms-workload-config.json', 'lvms-workload-image-source.json',
    'lvms01-pre-marker-platform-qualified.json',
)


def load_module(path):
    import importlib.util
    spec = importlib.util.spec_from_file_location('cleanup_window06_v2_replay', path)
    module = importlib.util.module_from_spec(spec)
    module.__file__ = str(path)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module



class Window07Clock(fixtures.FrozenDateTime):
    frozen = dt.datetime.fromisoformat('2026-11-17T08:16:08+00:00')


def prepare_window07(base, window_dir, source_dir, proof_path):
    """Model NEW current observations; frozen historical06 remains byte-for-byte.

    This is synthetic offline07 data derived from06 captures, never a live07
    qualification. Fresh timestamps/hostboot/source/window fields are modeled.
    """
    destination=base/'case-window-07';window_dir.rename(destination)
    shutil.copytree(fixtures.EVIDENCE/'case-window-06',base/'case-window-06')
    window_dir=destination;source_dir=window_dir/'cleanup-source-v1'
    (source_dir/'lvms03_cleanup_successor_window06.py').rename(source_dir/'lvms03_cleanup_successor_window07.py')
    (source_dir/'cleanup-coordinator6.py').rename(source_dir/'cleanup-coordinator7.py')
    for name in ('lvms_closed_host_epochs.py','lvms_closed_runtime.py'):
        shutil.copy2(fixtures.LAB/name,source_dir/name)
    manifest_path=source_dir/'source-manifest.json'
    manifest=json.loads(manifest_path.read_bytes())
    manifest['files_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source_dir.glob('*.py')}
    manifest_path.write_bytes(fixtures.json_bytes(manifest))
    window_path=window_dir/'window.json';window=json.loads(window_path.read_bytes())
    window.update(window_id='case-window-07',previous_host_boot_id='f72cd037-e08d-4cc2-8449-d96c450f39e4',
        host_boot_id='07777777-7777-4777-8777-777777777777',started_utc='2026-11-17T08:00:00+00:00',
        preparation_cutoff_utc='2026-11-17T08:30:00+00:00',deadline_utc='2026-11-17T08:45:00+00:00',
        prior_stop_result_sha256='873a25c0fa5cf147c8b7ee1d8bdfb946a518f5f6ba53668fa28feb43a879d982',
        prior_host_raw_sha256='091abfd536b062dfd1a984ae799742e436df2aa460e818dc68ae8a63311d1618',
        cleanup_source_manifest_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest())
    window_path.write_bytes(fixtures.json_bytes(window));window_sha=hashlib.sha256(window_path.read_bytes()).hexdigest()
    boot_path=window_dir/'ha-resume-boot-result.json';boot=json.loads(boot_path.read_bytes())
    intent_path=window_dir/'ha-resume-boot-intent.json';intent=json.loads(intent_path.read_bytes())
    preview_path=window_dir/intent['preview_filename'];preview=json.loads(preview_path.read_bytes());preview['window_sha256']=window_sha
    preview_path.write_bytes(fixtures.json_bytes(preview));intent['preview_sha256']=hashlib.sha256(preview_path.read_bytes()).hexdigest();intent_path.write_bytes(fixtures.json_bytes(intent))
    boot['intent_sha256']=hashlib.sha256(intent_path.read_bytes()).hexdigest();boot_path.write_bytes(fixtures.json_bytes(boot))
    pre_path=window_dir/'ha-resume-boot-prestart-capture.json';pre=json.loads(pre_path.read_bytes());pre['window_sha256']=window_sha;pre_path.write_bytes(fixtures.json_bytes(pre))
    proof_path=window_dir/proof_path.name;proof=json.loads(proof_path.read_bytes())
    proof.update(schema='lvms07-cleanup-continuity-v1',host_boot_id=window['host_boot_id'],observed_utc='2026-11-17T08:16:04+00:00',
        window_sha256=window_sha,boot_result_sha256=hashlib.sha256(boot_path.read_bytes()).hexdigest())
    for field in ('runtime_receipt_filename','added_readonly_receipt_filename','original_readonly_receipt_filename','platform_receipt_filename'):
        root=base if field.startswith(('original_','platform_')) else window_dir
        path=root/proof[field];value=json.loads(path.read_bytes());value['observed_utc']='2026-11-17T08:16:03+00:00'
        if field.startswith(('original_','platform_')):
            path=root/('modeled07-'+path.name);proof[field]=path.name
        if field.startswith('runtime_'):
            value['host_boot_id']=window['host_boot_id']
        path.write_bytes(fixtures.json_bytes(value));proof[field.removesuffix('_filename')+'_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    proof_path.write_bytes(fixtures.json_bytes(proof))
    private=RECOVERED.parent;sidecar=base/'closed-history-sidecar';sidecar.mkdir()
    for config in ('closed-host-input-inventory-v1.json','host-only-event-inputs-v1.json'):
        source=fixtures.LAB/'lvms-policy-run-20261116'/config;shutil.copy2(source,sidecar/config)
        inventory=json.loads(source.read_bytes())
        entries=inventory.get('epochs',inventory.get('events',[]))
        references=[ref for entry in entries for ref in entry['inputs'].values()]
        if 'preceding_cloud_stop' in inventory:references.append(inventory['preceding_cloud_stop'])
        for ref in references:
            if ref['origin']=='combined_archive':
                target=base/ref['path'];source=fixtures.EVIDENCE/ref['path']
                if target.exists():continue
                if source.name=='source-manifest.json':shutil.copytree(source.parent,target.parent,dirs_exist_ok=True)
                else:
                    target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
                continue
            target=sidecar/ref['path'];target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(private/ref['path'],target)
    return base,window_dir,source_dir,proof_path,window,proof


class Window07BoundaryReplay(unittest.TestCase):
    def test_full_window07_hybrid_preview(self):
        self.replay(fixtures.LAB/'lvms03_cleanup_successor_window07.py',None,None)

    def test_full_window07_modeled_apply(self):
        self.replay(fixtures.LAB/'lvms03_cleanup_successor_window07.py',None,None,apply_mode='success')

    def test_window07_atomic_race_preserves_intent(self):
        self.replay(fixtures.LAB/'lvms03_cleanup_successor_window07.py',None,None,apply_mode='rv_race')

    def test_failed_ssh_keeps_full_raw_response(self):
        self.replay(fixtures.LAB/'lvms03_cleanup_successor_window07.py',ValueError,'Current guest SSH failed',apply_mode='ssh_failure')

    def test_malformed_ssh_keeps_unparsed_response(self):
        self.replay(fixtures.LAB/'lvms03_cleanup_successor_window07.py',json.JSONDecodeError,'Expecting value',apply_mode='ssh_malformed')

    def replay(self, successor_source, expected_exception, expected_message, apply_mode=None):
        source_module = load_module(successor_source)
        provenance = json.loads(COPY_RECEIPT.read_text())
        self.assertEqual(provenance['file_count'], len(ORIGINAL_NAMES))
        self.assertTrue(provenance['historical_binding_unchanged'])

        with tempfile.TemporaryDirectory() as tmp:
            # Select new staged source bytes as fixture INPUT; validators are real.
            with mock.patch.object(fixtures, 'SOURCE', successor_source):
                base, window_dir, source_dir, proof_path, _window, proof = fixtures.copy_fixture(
                    Path(tmp) / source_module.RUN)
            base, window_dir, source_dir, proof_path, _window, proof = prepare_window07(
                base, window_dir, source_dir, proof_path)
            # Bind the current prestart to the test-only source/window copy.
            prestart_path=window_dir/'ha-resume-boot-prestart-capture.json'
            prestart=json.loads(prestart_path.read_text());prestart['window_sha256']=hashlib.sha256((window_dir/'window.json').read_bytes()).hexdigest();prestart_path.write_bytes(fixtures.json_bytes(prestart))
            shutil.copytree(fixtures.EVIDENCE / 'case-window-02', base / 'case-window-02')
            shutil.copytree(fixtures.EVIDENCE / 'olm-setup-source-v2', base / 'olm-setup-source-v2')
            # Add only literal recovered originals to this isolated test copy.
            for name in ORIGINAL_NAMES:
                shutil.copy2(ORIGINALS / name, base / name)
                expected = provenance['files_sha256'][name]
                self.assertEqual(hashlib.sha256((base / name).read_bytes()).hexdigest(), expected)
            premarker = json.loads((base / ORIGINAL_NAMES[4]).read_text())
            premarker_snapshot = Path(premarker['snapshot']).name
            shutil.copytree(fixtures.EVIDENCE / premarker_snapshot, base / premarker_snapshot)
            shutil.copytree(fixtures.EVIDENCE / 'lvms01-post-window-ha-20261117T012136110869Z',
                            base / 'lvms01-post-window-ha-20261117T012136110869Z')

            binding = json.loads((base / 'lvms-workload-image-binding.json').read_text())
            binding_names = (binding['index_manifest_filename'], binding['leaf_manifest_filename'],
                             binding['config_filename'], binding['source_evidence_filename'])
            self.assertEqual(set(binding_names), set(ORIGINAL_NAMES[:4]))
            binding_hashes = {binding['index_manifest_filename']: binding['index_manifest_sha256'],
                              binding['leaf_manifest_filename']: binding['leaf_manifest_sha256'],
                              binding['config_filename']: binding['config_sha256'],
                              binding['source_evidence_filename']: binding['source_evidence_sha256']}
            self.assertEqual({name: hashlib.sha256((base / name).read_bytes()).hexdigest()
                              for name in binding_names}, binding_hashes)
            self.assertEqual(hashlib.sha256((base / ORIGINAL_NAMES[4]).read_bytes()).hexdigest(),
                             'f224791a756289dedafea990521a93252670226bc31c296800eb1a41338309a8')

            module = load_module(source_dir / 'lvms03_cleanup_successor_window07.py')
            module.dt = SimpleNamespace(datetime=Window07Clock, timezone=dt.timezone,
                                        timedelta=dt.timedelta)
            raw = json.loads((window_dir / 'cleanup-ha-live-check-20261117T063533708610Z-raw.json').read_text())
            old_negative=json.loads((base/'lvms03-case-raw-20261117T025309111219Z.json').read_text())
            current_snapshot=fixtures.EVIDENCE/'lvms-cleanup06-before-20261117T063511201807Z'
            resource_origins={}
            guest_model=copy.deepcopy(old_negative['guest_after']['guest'])
            guest6=raw['host']['guest_raw']['master-2']
            for command,key in [('hostname','hostname'),('dmi_uuid','system_uuid'),('boot_id','boot_id')]:
                guest_model['commands'][command]['stdout']=guest6[key]+'\n'
            # Current06 lsblk recorded identity/size/serial but omitted RO,
            # filesystem type and parent fields. Preserve those historical03
            # fixture columns explicitly, while binding all common observations.
            modeled_block=json.loads(guest_model['commands']['lsblk']['stdout'])
            def tree_rows(block):
                result={}
                def visit(rows,parents=()):
                    for row in rows:
                        key=parents+(row['path'],);result[key]=row
                        visit(row.get('children',[]),key)
                visit(block['blockdevices']);return result
            historical_block_rows,current_block_rows=tree_rows(modeled_block),tree_rows(guest6['lsblk'])
            self.assertEqual(set(historical_block_rows),set(current_block_rows))
            for key,current_row in current_block_rows.items():
                previous=historical_block_rows[key]
                for field in {'path','type','size','serial','ro','fstype','pkname'}&set(current_row)&set(previous):
                    self.assertEqual(current_row[field],previous[field])
                previous.update({k:v for k,v in current_row.items() if k!='children'})
            guest_model['commands']['lsblk']['stdout']=json.dumps(modeled_block)
            guest_model['data_resolved']=guest6['data_realpath']
            # Full LVM columns and absent-path state are explicit historical03
            # fixtures; every overlapping current06 LVM field must agree.
            for command,table,identity in [('pvs','pv','pv_name'),('vgs','vg','vg_name'),('lvs','lv','lv_name')]:
                historical=json.loads(guest_model['commands'][command]['stdout'])['report'][0][table]
                current_rows=guest6[command]['report'][0][table]
                old_by_name={r[identity]:r for r in historical}
                self.assertEqual({r[identity] for r in current_rows},set(old_by_name))
                for row in current_rows:
                    for field in set(row)&set(old_by_name[row[identity]]):
                        self.assertEqual(row[field],old_by_name[row[identity]][field])
            cluster = raw['cluster']
            server={'cluster':copy.deepcopy(cluster),'allow_apply':False,'preapply_dry_runs':0,'applies':0}
            nodes = raw['nodes']
            # The archive omitted the old attachment JSON. The consumer reads
            # only its serial; model that test input from the captured live XML.
            # This is not an original artifact or an observed retrieval result.
            xml2=ET.fromstring(raw['host']['domains']['gobase_master_2']['live'])
            data2=next(d for d in xml2.findall('./devices/disk') if d.findtext('serial')=='lvms-master-2-data')
            attachment={'serial':data2.findtext('serial')}
            (base/'added-master-2-disk-attached.json').write_bytes(fixtures.json_bytes(attachment))
            stop_raw = json.loads((base / 'case-window-05' / module.WINDOW05_STOP_RAW_NAME).read_text())
            saved_sys_path = list(sys.path)
            absent = object()
            before_modules = dict(sys.modules)
            changed_attrs = []
            calls = []
            original_read_text = Path.read_text
            real_open = builtins.open
            real_samefile = os.path.samefile
            remote_state_prefix = Path('/home/ec2-user') / module.RUN
            def io_path(value):
                if isinstance(value, (str, os.PathLike)):
                    candidate = Path(value)
                    if candidate == remote_state_prefix or remote_state_prefix in candidate.parents:
                        return base / candidate.relative_to(remote_state_prefix)
                return value
            def fixture_open(file, mode='r', *args, **kwargs):
                mapped = io_path(file)
                if mapped != file and any(x in mode for x in ('w', 'a', 'x', '+')):
                    raise AssertionError('Unexpected write through a retained remote path')
                return real_open(mapped, mode, *args, **kwargs)

            def offline_read_text(path, *args, **kwargs):
                if str(path) == '/proc/sys/kernel/random/boot_id':
                    return proof['host_boot_id']
                return original_read_text(path, *args, **kwargs)

            real_import_module = importlib.import_module
            real_python_import = __import__
            adapted_v5 = set()

            def adapt_v5_module(imported):
                imported_file = Path(getattr(imported, '__file__', '/missing')).resolve()
                if ('case-post-v5' not in imported_file.parts or not hasattr(imported, 'Path')
                        or id(imported) in adapted_v5):
                    return
                old_path = imported.Path
                remote_root = old_path('/home/ec2-user')
                remote_state = remote_root / module.RUN

                def fixture_v5_path(value='.', _path=old_path):
                    result = _path(value)
                    if result == remote_root:
                        return base.parent.resolve()
                    if result == remote_state or remote_state in result.parents:
                        return base / result.relative_to(remote_state)
                    return result

                changed_attrs.append((imported, 'Path', old_path))
                imported.Path = fixture_v5_path
                adapted_v5.add(id(imported))

            def python_import_with_fixture_root(name, globals=None, locals=None, fromlist=(), level=0):
                result = real_python_import(name, globals, locals, fromlist, level)
                candidate = sys.modules.get(name)
                if candidate is not None:
                    adapt_v5_module(candidate)
                return result

            def import_with_fixture_root(name, package=None):
                imported = real_import_module(name, package)
                imported_file = Path(getattr(imported, '__file__', '/missing')).resolve()
                if name == 'lvms_negative_case_window03_v3':
                    park_path, added_path = imported.park.Path, imported.added.Path
                    remote_root = park_path('/home/ec2-user')
                    remote_state = remote_root / module.RUN

                    def fixture_v3_path(value='.'):
                        result = park_path(value)
                        if result == remote_root:
                            return base.parent.resolve()
                        if result == remote_state or remote_state in result.parents:
                            return base / result.relative_to(remote_state)
                        return result

                    changed_attrs.extend(((imported.park, 'Path', park_path),
                                          (imported.added, 'Path', added_path)))
                    imported.park.Path = fixture_v3_path
                    imported.added.Path = fixture_v3_path
                    original_loader = imported.park.load_local_module

                    def load_with_v5_root(path, local_name):
                        loaded = original_loader(path, local_name)
                        if 'case-post-v5' in Path(path).parts and hasattr(loaded, 'Path'):
                            old_path = loaded.Path
                            remote_root = old_path('/home/ec2-user')
                            remote_state = remote_root / module.RUN

                            def fixture_v5_path(value='.', _path=old_path):
                                result = _path(value)
                                if result == remote_root:
                                    return base.parent.resolve()
                                if result == remote_state or remote_state in result.parents:
                                    return base / result.relative_to(remote_state)
                                return result

                            changed_attrs.append((loaded, 'Path', old_path))
                            loaded.Path = fixture_v5_path
                        return loaded

                    changed_attrs.append((imported.park, 'load_local_module', original_loader))
                    imported.park.load_local_module = load_with_v5_root
                elif (name.startswith('lvms_') and 'case-post-v5' in imported_file.parts
                      and hasattr(imported, 'Path')):
                    adapt_v5_module(imported)
                return imported

            def get_json(_base, args):
                calls.append(tuple(args))
                kind = args[1]
                if kind == 'lvmclusters.lvm.topolvm.io':
                    return {'items': [copy.deepcopy(server['cluster'])]}
                if kind == 'node':
                    return next(row for row in nodes if row['metadata']['name'] == args[2])
                if kind=='lvmcluster':return copy.deepcopy(server['cluster'])
                if kind == 'nodes':return {'items': nodes}
                if kind == 'csv':return raw['live_operator_capture']['csv']
                added_rows=ctx['continuity']['added_readonly']['nodes']
                if kind == 'pods':return {'items':[row['reader'] for row in added_rows.values()]}
                for row in added_rows.values():
                    for resource,capture_key in [('pvc','pvc'),('pv','pv'),('storageclass','storage_class')]:
                        captured=row['capture'][capture_key]
                        if kind==resource and args[2]==captured['metadata']['name']:return captured
                # Deliberately stop at the next I/O boundary. If execution gets
                # here, prerequisite_gate and its actual fixed platform digest
                # comparison have passed, and current_cluster_node completed.
                raise AssertionError('Unexpected API I/O after current_cluster_node: ' + repr(args))

            original_capture = raw['original_volume_capture']

            def json_command(args, timeout=None):
                if args[0]=='findmnt':return {'filesystems':[copy.deepcopy(raw['current_pool_mount'])]}
                if args[:3]==['sudo','python3','-c']:
                    if 'paths=json.loads' in args[3]:
                        requested=json.loads(args[-1]);rows={r['path']:r for r in raw['host']['stat']}
                        if not all(p in rows for p in requested):raise AssertionError('Uncaptured stat path')
                        return [copy.deepcopy(rows[p]) for p in requested]
                    if 'stat.S_IMODE' in args[3]:return next(r['mode'] for r in raw['host']['stat'] if r['path']==args[-1])
                if 'get' not in args:raise AssertionError('Unknown host JSON I/O: '+repr(args))
                kind = args[args.index('get') + 1]
                if kind == 'pvc': return original_capture['pvc']
                if kind == 'pv': return original_capture['pv']
                if kind == 'storageclass': return original_capture['storage_class']
                if kind == 'pods': return {'items': [original_capture['pod']]}
                raise AssertionError('Unknown host/API JSON I/O: ' + repr(args))

            real_current_cluster_node = None
            trace = {}
            try:
                with mock.patch.object(Path, 'read_text', offline_read_text), \
                     mock.patch.object(builtins, 'open', side_effect=fixture_open), \
                     mock.patch.object(os.path, 'samefile', side_effect=lambda a,b: real_samefile(io_path(a),io_path(b))), \
                     mock.patch('builtins.__import__', side_effect=python_import_with_fixture_root), \
                     mock.patch.object(importlib, 'import_module', side_effect=import_with_fixture_root):
                    ctx = module._load_context(base, window_dir, base / 'case-negative-window03-v3',
                        'lvms03-supplemental-offline-followup-v1.json', proof_path.name)
                    o = ctx['original']
                    historical_semantic=o.semantic_guest(ctx['raw']['guest_after'],ctx['plan'],2)
                    modeled_capture=copy.deepcopy(ctx['raw']['guest_after']);modeled_capture['guest']=guest_model
                    modeled_semantic=o.semantic_guest(modeled_capture,ctx['plan'],2)
                    differences=[]
                    for left,right in zip(historical_semantic['protected_disk_inventory'],modeled_semantic['protected_disk_inventory']):
                        changed={k:[left.get(k),right.get(k)] for k in set(left)|set(right) if left.get(k)!=right.get(k)}
                        if changed:differences.append({'path':left.get('path'),'changed':changed})
                    self.assertEqual(differences,[],json.dumps(differences))
                    data_probe = sys.modules.get('lvms_data_probe')
                    if data_probe is not None and hasattr(data_probe, 'Path'):
                        data_probe_path = data_probe.Path
                        changed_attrs.append((data_probe, 'Path', data_probe_path))
                        remote_root = data_probe_path('/home/ec2-user')
                        remote_state = remote_root / module.RUN
                        def mapped_probe_path(value='.'):
                            result = data_probe_path(value)
                            if result == remote_root: return base.parent.resolve()
                            if result == remote_state or remote_state in result.parents:
                                return base / result.relative_to(remote_state)
                            return result
                        data_probe.Path = mapped_probe_path
                        mapped_data_path = data_probe.Path('/home/ec2-user/' + module.RUN +
                            '/lvms02-master-1-data.jsonl')
                        self.assertEqual(mapped_data_path, base / 'lvms02-master-1-data.jsonl')
                    def unmapped_raw_command(args, **kwargs):
                        if args[0]=='ssh':
                            stdout=unmapped_host_command(args,**kwargs)
                            if apply_mode=='ssh_failure':return {'argv':args,'exit':23,'stdout':'partial raw stdout','stderr':'full raw failure'}
                            if apply_mode=='ssh_malformed':return {'argv':args,'exit':0,'stdout':'unparsed malformed raw','stderr':'diagnostic stderr'}
                            return {'argv':args,'exit':0,'stdout':stdout,'stderr':''}
                        if 'patch' in args:
                            dry_run='--dry-run=server' in args
                            self.assertTrue(dry_run or server['allow_apply'],'Only an explicitly enabled fake apply sink may accept mutation')
                            patch=json.loads(args[args.index('-p')+1]);self.assertEqual([p['op'] for p in patch],['test','test','test','remove'])
                            actual=server['cluster']
                            if (patch[0]['value']!=actual['metadata']['uid'] or patch[1]['value']!=actual['metadata']['resourceVersion'] or patch[2]['value']!=actual['spec']):
                                return {'argv':args,'exit':1,'stdout':'','stderr':'Modeled atomic JSON patch test failed'}
                            dry=copy.deepcopy(actual);index=int(patch[3]['path'].split('/')[-1]);self.assertEqual(dry['spec']['storage']['deviceClasses'][index]['name'],'lvms03-missing');del dry['spec']['storage']['deviceClasses'][index]
                            if not dry_run:
                                self.assertTrue((window_dir/'lvms03-cleanup-successor07-apply-intent.json').is_file());server['applies']+=1;server['cluster']=copy.deepcopy(dry)
                            elif server['allow_apply']:
                                server['preapply_dry_runs']+=1
                                if apply_mode=='rv_race':server['cluster']['metadata']['resourceVersion']=str(int(actual['metadata']['resourceVersion'])+1)
                            return {'argv':args,'exit':0,'stdout':json.dumps(dry),'stderr':''}
                        if 'get' not in args:raise AssertionError('Unknown raw command I/O: '+repr(args))
                        kind=args[args.index('get')+1]
                        mapping={'lvmclusters.lvm.topolvm.io':'lvmclusters','lvmvolumegroups.lvm.topolvm.io':'lvmvolumegroups','lvmvolumegroupnodestatuses.lvm.topolvm.io':'lvmvolumegroupnodestatuses','storageclasses':'storageclasses','persistentvolumes':'persistentvolumes','persistentvolumeclaims':'persistentvolumeclaims'}
                        if kind in mapping:
                            resource=mapping[kind];path=current_snapshot/(resource+'.json');resource_origins[resource]='Recorded Window06 qualified platform response'
                            return {'argv':args,'exit':0,'stdout':path.read_text(),'stderr':''}
                        historical={'logicalvolumes.topolvm.io':'logicalvolumes','csistoragecapacities.storage.k8s.io':'csistoragecapacities'}
                        if kind in historical:
                            resource=historical[kind];resource_origins[resource]='Explicit historical Window03 hybrid API fixture; not current Window06 evidence'
                            return old_negative['resources_after']['raw'][resource]
                        raise AssertionError('Unknown raw command I/O: '+repr(args))
                    def unmapped_host_command(args, **kwargs):
                        if args[:3]==['sudo','virsh','domstate']:
                            xml=raw['host']['domains'][args[3]]['live']
                            self.assertIsNotNone(ET.fromstring(xml).get('id'))
                            return 'running\n'
                        if args[:3]==['sudo','virsh','dumpxml']:
                            return raw['host']['domains'][args[3]]['inactive' if '--inactive' in args else 'live']
                        if args[:3]==['lsblk','-ndo','SERIAL']:
                            self.assertEqual(args[-1],raw['current_pool_mount']['source']);return raw['current_pool_serial']+'\n'
                        if args[0]=='ssh':
                            node=ctx['plan']['nodes'][2];self.assertIn('core@'+node['ip'],args);self.assertIn('HostKeyAlias='+module.RUN+'-master-2',args)
                            script=o.guest_script(node,ctx['plan']);encoded=base64.b64encode(script.encode()).decode();expected=['sudo','python3','-c','import base64;exec(base64.b64decode('+repr(encoded)+'))'];self.assertEqual(args[-1],shlex.join(expected))
                            resource_origins['guest_full_lvm_and_absent_path']='Historical03 hybrid, common LVM columns crosschecked against06; not a current06 negative SSH observation'
                            return json.dumps(guest_model)
                        raise AssertionError('Unknown host command I/O: '+repr(args))
                    real_current_cluster_node = o.current_cluster_node

                    def observed_current_cluster_node(*args, **kwargs):
                        result = real_current_cluster_node(*args, **kwargs)
                        trace['helper_returned'] = True
                        trace['cluster_uid'] = result[0]['metadata']['uid']
                        trace['selected_node_uid'] = result[1]['metadata']['uid']
                        return result

                    # The helper remains real; only its API boundary is backed
                    # by the exact captured Window06 singleton and node.
                    with mock.patch.object(o, 'dt', SimpleNamespace(datetime=Window07Clock,
                            timezone=dt.timezone, timedelta=dt.timedelta), create=True), \
                         mock.patch.object(o.park, 'dt', SimpleNamespace(datetime=Window07Clock,
                            timezone=dt.timezone, timedelta=dt.timedelta), create=True), \
                         mock.patch.object(o.added, 'dt', SimpleNamespace(datetime=Window07Clock,
                            timezone=dt.timezone, timedelta=dt.timedelta), create=True), \
                         mock.patch.object(o, 'get_json', side_effect=get_json), \
                         mock.patch.object(o, 'run_capture', side_effect=unmapped_raw_command), \
                         mock.patch.object(o, 'current_cluster_node', side_effect=observed_current_cluster_node), \
                         mock.patch.object(o.park, 'json_command', side_effect=json_command), \
                         mock.patch.object(o.park, 'command', side_effect=unmapped_host_command), \
                         mock.patch.object(o.park, 'capture_timer', return_value=json.loads((window_dir/'final-ha-offline-host-raw-v3.json').read_text())['auto_stop_timer']):
                        if expected_exception is not None:
                            with self.assertRaisesRegex(expected_exception, expected_message):
                                module._read_current(ctx, run_dry_run=True)
                        else:
                            current=module._read_current(ctx, run_dry_run=True)
                            preview_result=module._finish_cleanup_action(ctx,current)
                            self.assertEqual(preview_result['assessment'],'CleanupPreviewed')
                            preview=preview_result['preview'];preview_path=window_dir/preview_result['preview_filename']
                            self.assertEqual(json.loads(preview_path.read_bytes()),preview)
                            encoded=module._canonical(preview);decoded=json.loads(encoded)
                            self.assertEqual(decoded['schema'],'lvms07-cleanup-preview-v1')
                            self.assertEqual(decoded['patch'],current['patch'])
                            self.assertEqual(decoded['patch'][-1]['op'],'remove')
                            self.assertFalse((window_dir/'lvms03-cleanup-successor07-apply-intent.json').exists())
                            self.assertIn('Historical03',resource_origins['guest_full_lvm_and_absent_path'])
                            self.assertTrue(resource_origins['csistoragecapacities'].startswith('Explicit historical'))
                            if apply_mode:
                                server['cluster']['spec']['storage']['deviceClasses'][0]['name']='unexpected-group'
                                with self.assertRaises(ValueError):module._read_current(ctx,run_dry_run=False)
                                self.assertFalse((window_dir/'lvms03-cleanup-successor07-apply-intent.json').exists())
                                server['cluster']=copy.deepcopy(cluster)
                                with mock.patch.object(Window07Clock,'frozen',Window07Clock.frozen+dt.timedelta(seconds=301)):
                                    with self.assertRaises(ValueError):module._read_current(ctx,run_dry_run=False)
                                self.assertFalse((window_dir/'lvms03-cleanup-successor07-apply-intent.json').exists())
                                fresh_current=module._read_current(ctx,run_dry_run=False)
                                server['allow_apply']=True
                                if apply_mode=='rv_race':
                                    with self.assertRaisesRegex(ValueError,'One-shot cleanup patch failed or is uncertain'):
                                        module._finish_cleanup_action(ctx,fresh_current,preview_name=preview_path.name,apply=True)
                                    self.assertEqual(server['applies'],0);self.assertEqual(server['cluster']['spec'],cluster['spec'])
                                else:
                                    applied=module._finish_cleanup_action(ctx,fresh_current,preview_name=preview_path.name,apply=True)
                                    self.assertEqual(applied['assessment'],'CleanupApplied');self.assertEqual(server['applies'],1)
                                    self.assertEqual(server['cluster']['spec'],ctx['intent']['initial_spec'])
                                self.assertTrue((window_dir/'lvms03-cleanup-successor07-apply-intent.json').is_file())
                                with self.assertRaisesRegex(ValueError,'intent/result already exists'):
                                    module._finish_cleanup_action(ctx,fresh_current,preview_name=preview_path.name,apply=True)
                                self.assertEqual(server['applies'],0 if apply_mode=='rv_race' else 1)

            finally:
                for owner, attr, old_value in reversed(changed_attrs):
                    setattr(owner, attr, old_value)
                sys.path[:] = saved_sys_path
                # Restore every project module loaded/replaced during this
                # fixture run, including pre-existing cached project modules.
                project_stems = {path.stem for path in base.rglob('*.py')}
                project_names = {name for name in set(sys.modules) | set(before_modules)
                                 if name in project_stems or name.startswith(('lvms_', 'cleanup_window06_'))}
                for name in project_names:
                    if name in before_modules:
                        sys.modules[name] = before_modules[name]
                    else:
                        sys.modules.pop(name, None)

            self.assertTrue(calls)
            self.assertTrue(trace.get('helper_returned'))
            self.assertEqual(trace['cluster_uid'], cluster['metadata']['uid'])
            self.assertEqual(ctx['continuity']['hashes']['platform_receipt_filename'],
                             proof['platform_receipt_sha256'])
            if expected_exception is None:
                self.assertTrue(preview_path.is_file())
            else:
                self.assertFalse(any('cleanup-successor07-preview' in p.name for p in window_dir.iterdir()))
                if apply_mode in ('ssh_failure','ssh_malformed'):
                    journals=list(window_dir.glob('cleanup07-guest-ssh-*.json'))
                    self.assertEqual(len(journals),1)
                    journal=json.loads(journals[0].read_bytes())
                    self.assertEqual(journal['exit'],23 if apply_mode=='ssh_failure' else 0)
                    self.assertEqual(journal['stdout'],'partial raw stdout' if apply_mode=='ssh_failure' else 'unparsed malformed raw')
                    self.assertEqual(journal['stderr'],'full raw failure' if apply_mode=='ssh_failure' else 'diagnostic stderr')
                    self.assertFalse((window_dir/'lvms03-cleanup-successor07-apply-intent.json').exists())


if __name__ == '__main__':
    unittest.main()
