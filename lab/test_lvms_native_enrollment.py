import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from lvms_native_enrollment import HostRuntime,OLD_HOST,original_cluster_id

class NativeRunBindingTests(unittest.TestCase):
    def test_reused_scripts_run_against_current_private_root(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);evidence=base/'evidence';evidence.mkdir()
            result=HostRuntime(base,evidence).host_python("import json;print(json.dumps({'root':"+repr(OLD_HOST)+"}))")
            self.assertEqual(result['root'],str(base))
            self.assertEqual(len(list(evidence.glob('command-*.json'))),1)
    def test_original_cluster_identity_is_bound_to_qualified_raw_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);snapshot=base/'qualified';snapshot.mkdir()
            raw=b'{"spec":{"clusterID":"original"}}';capture=snapshot/'clusterversion.json';capture.write_bytes(raw)
            receipt={'run':'lvms-run','snapshot_prerequisites_pass':True,'snapshot':str(snapshot),'snapshot_hashes':{'clusterversion.json':hashlib.sha256(raw).hexdigest()}}
            path=base/'sno-platform-qualified.json';path.write_text(json.dumps(receipt))
            class Strict:
                @staticmethod
                def cluster_id_from_snapshot(value):return value['spec']['clusterID']
            self.assertEqual(original_cluster_id(base,{'run':'lvms-run'},Strict),'original')
            capture.write_text('{"spec":{"clusterID":"replacement"}}')
            with self.assertRaises(ValueError):original_cluster_id(base,{'run':'lvms-run'},Strict)
            capture.write_bytes(raw);receipt['run']='other';path.write_text(json.dumps(receipt))
            with self.assertRaises(ValueError):original_cluster_id(base,{'run':'lvms-run'},Strict)
if __name__=='__main__':unittest.main()
