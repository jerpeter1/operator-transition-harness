"""Bind expected declarative VG objects without admitting changed disk scope."""
from pathlib import Path
import copy
import importlib.util
import json
import unittest
import sys
import importlib

ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = ROOT / 'lab/private/lvms-full-20261116-policy1/closed-window06-combined'
SOURCE = Path(__file__).with_name('lvms03_cleanup_successor_window06_v3.py')


class GeneratedGroupBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('cleanup06_v3_group_test', SOURCE)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)
        raw = json.loads((EVIDENCE / 'lvms03-case-raw-20261117T025309111219Z.json').read_bytes())
        cls.captured = raw['resources_after']['objects']['lvmvolumegroups']['items']
        cls.current = json.loads((EVIDENCE / 'lvms-cleanup06-before-20261117T063511201807Z/lvmvolumegroups.json').read_bytes())['items']
        cluster = raw['cluster_after']
        cls.arguments = {'expected_names': {x['name'] for x in cluster['spec']['storage']['deviceClasses']},
                         'cluster_uid': cluster['metadata']['uid'], 'cluster_name': cluster['metadata']['name'],
                         'namespace': cluster['metadata']['namespace']}

    def test_actual_original_and_window06_objects_match(self):
        result = self.module.validate_generated_volume_group_objects(
            self.current, self.captured, **self.arguments)
        self.assertEqual(set(result), {'labvg', 'lvms03-missing'})
        self.assertEqual(result['lvms03-missing']['uid'], '9ce07557-6866-4ab4-83de-85dd3d0ad1d6')

    def test_uid_owner_deletion_namespace_and_disk_scope_changes_fail(self):
        mutations = [
            lambda row: row['metadata'].update(uid='replacement-uid'),
            lambda row: row['metadata'].update(namespace='another-namespace'),
            lambda row: row['metadata'].update(deletionTimestamp='2026-11-17T08:00:00Z'),
            lambda row: row['metadata']['ownerReferences'][0].update(uid='another-cluster'),
            lambda row: row['metadata']['ownerReferences'][0].update(controller=False),
            lambda row: row['spec']['deviceSelector'].update(paths=['/dev/vda']),
            lambda row: row['spec']['deviceSelector'].update(forceWipeDevicesAndDestroyAllData=True),
        ]
        for i, mutate in enumerate(mutations):
            current = copy.deepcopy(self.current)
            row = next(x for x in current if x['metadata']['name'] == 'lvms03-missing')
            mutate(row)
            with self.subTest(mutation=i), self.assertRaises(ValueError):
                self.module.validate_generated_volume_group_objects(current, self.captured, **self.arguments)

    def test_missing_extra_and_duplicate_group_objects_fail(self):
        for current in (self.current[:-1], self.current + [self.current[-1]],
                        [self.current[-1], self.current[-1]]):
            with self.subTest(names=[x['metadata']['name'] for x in current]), self.assertRaises(ValueError):
                self.module.validate_generated_volume_group_objects(current, self.captured, **self.arguments)


class RetainedClassDefaultsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('cleanup06_v3_default_test', SOURCE)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)
        cls.source_dir = EVIDENCE / 'case-negative-window03-v3'
        cls.names = {p.stem for p in cls.source_dir.glob('*.py')}
        cls.before = {name: sys.modules.get(name) for name in cls.names}
        cls.old_path = list(sys.path)
        for name in cls.names:sys.modules.pop(name, None)
        sys.path.insert(0,str(cls.source_dir))
        cls.original = importlib.import_module('lvms_negative_case_window03_v3')
        cls.raw = json.loads((EVIDENCE/'lvms03-case-raw-20261117T025309111219Z.json').read_bytes())
        cls.intent = json.loads((EVIDENCE/'lvms03-start-intent.json').read_bytes())
        _,cls.rendered = cls.original.class_expected(cls.raw['cluster_before'],cls.raw['node_after'])

    @classmethod
    def tearDownClass(cls):
        sys.path[:] = cls.old_path
        for name,value in cls.before.items():
            if value is None:sys.modules.pop(name,None)
            else:sys.modules[name]=value

    def test_actual_server_defaults_preserve_exact_initial_spec(self):
        raw_spec = self.raw['cluster_after']['spec']
        self.assertNotEqual(raw_spec,self.original._append_class(self.intent['initial_spec'],self.rendered))
        result=self.module.validate_retained_class_spec(self.original,raw_spec,self.intent['initial_spec'],self.rendered)
        self.assertEqual(result['fstype'],'xfs')
        self.assertEqual(result['storageClassOptions']['reclaimPolicy'],'Delete')

    def test_changed_appended_disk_scope_or_unapproved_defaults_fail(self):
        mutations=[lambda c:c.update(fstype='ext4'),
                   lambda c:c['deviceSelector'].update(paths=['/dev/vda']),
                   lambda c:c['deviceSelector'].update(forceWipeDevicesAndDestroyAllData=True),
                   lambda c:c['storageClassOptions'].update(reclaimPolicy='Retain'),
                   lambda c:c['storageClassOptions'].update(additionalParameters={'unapproved':'value'}),
                   lambda c:c.update(default=True)]
        for i,mutate in enumerate(mutations):
            spec=copy.deepcopy(self.raw['cluster_after']['spec']);mutate(spec['storage']['deviceClasses'][-1])
            with self.subTest(mutation=i),self.assertRaises(ValueError):
                self.module.validate_retained_class_spec(self.original,spec,self.intent['initial_spec'],self.rendered)

    def test_original_class_mutation_or_extra_class_fails(self):
        original_changed=copy.deepcopy(self.raw['cluster_after']['spec'])
        original_changed['storage']['deviceClasses'][0]['deviceSelector']['forceWipeDevicesAndDestroyAllData']=True
        extra_class=copy.deepcopy(self.raw['cluster_after']['spec'])
        extra_class['storage']['deviceClasses'].append(copy.deepcopy(extra_class['storage']['deviceClasses'][-1]))
        for spec in (original_changed,extra_class):
            with self.assertRaises(ValueError):
                self.module.validate_retained_class_spec(self.original,spec,self.intent['initial_spec'],self.rendered)


if __name__ == '__main__':
    unittest.main()
