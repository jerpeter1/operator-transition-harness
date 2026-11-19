import base64
import copy
import gzip
import json
import unittest

from lvms_image_policy_proposal import PAYLOAD_DIGEST, PAYLOAD_VERSION, propose
from lvms_policy_artifact import FULL_MC, POLICY, POST_REBOOT, evaluate
from lvms_setup_reboot_gate import set_gate


def data(raw, compressed=False):
    return {'source': 'data:;base64,' + base64.b64encode(gzip.compress(raw) if compressed else raw).decode(),
            **({'compression': 'gzip'} if compressed else {})}


class InstalledPolicyProofTests(unittest.TestCase):
    def setUp(self):
        repo = 'quay.io/openshift-release-dev/ocp-v5.0-art-dev'
        self.base = {'default': [{'type': 'insecureAcceptAnything'}], 'transports': {
            'docker': {repo: [{'type': 'sigstoreSigned', 'keyData': 'PUBLIC'}]},
            'atomic': {repo: [{'type': 'reject'}]}}}
        release = {'digest': PAYLOAD_DIGEST, 'metadata': {'version': PAYLOAD_VERSION},
                   'references': {'spec': {'tags': [{'from': {'kind': 'DockerImage',
                   'name': repo+'@sha256:'+format(i, '064x')}} for i in range(197)]}}}
        self.proposal = propose(self.base, release)
        self.auth = {'authorized': True, 'image_count': 197, 'payload_digest': PAYLOAD_DIGEST,
                     'proposed_policy_sha256': self.proposal['proposed_policy_sha256'],
                     'allowed_scopes': [x['scope'] for x in self.proposal['changes']]}
        file = self.proposal['machine_config']['spec']['config']['storage']['files'][0]
        master = {'ignition': {'version': '3.2.0'}, 'storage': {'files': [copy.deepcopy(file)]}}
        mc = {'kind': 'MachineConfig', 'metadata': {'name': 'rendered-master-hash'}, 'spec': {'config': copy.deepcopy(master)}}
        master['storage']['files'].append({'path': FULL_MC, 'contents': data(json.dumps(mc).encode())})
        self.final = {'ignition': {'version': '3.2.0', 'config': {'merge': [data(json.dumps(master).encode(), True)]}},
                      'systemd': {'units': [{'name': 'bootkube.service', 'contents': '[Unit]\n'+POST_REBOOT+'\n'}]}}

    def check(self, config=None, proposal=None):
        return evaluate(config or self.final, proposal or self.proposal, self.auth, self.base)

    def test_embedded_compressed_merge_and_full_rendered_master_prove_same_policy(self):
        result = self.check()
        self.assertEqual(result['assessment'], 'Verified', result)
        self.assertEqual(result['approved_image_count'], 197)
        self.assertEqual(result['resolved_outer_policy_files'], 1)

    def test_only_embedded_mc_or_only_outer_policy_is_insufficient(self):
        child = json.loads(gzip.decompress(base64.b64decode(self.final['ignition']['config']['merge'][0]['source'].split(',')[1])))
        for excluded in (POLICY, FULL_MC):
            config = copy.deepcopy(child)
            config['storage']['files'] = [f for f in config['storage']['files'] if f['path'] != excluded]
            config['systemd'] = self.final['systemd']
            self.assertEqual(self.check(config)['assessment'], 'Blocked')

    def test_broad_default_change_or_unapproved_scope_never_qualifies(self):
        proposal = copy.deepcopy(self.proposal)
        proposal['policy']['transports']['atomic'] = {}
        self.assertEqual(self.check(proposal=proposal)['assessment'], 'Blocked')
        self.auth['allowed_scopes'][-1] = 'quay.io/unapproved@sha256:'+'f'*64
        self.assertEqual(self.check()['assessment'], 'Blocked')

    def test_external_merge_initial_bootstrap_and_conflicting_policy_are_rejected(self):
        external = copy.deepcopy(self.final)
        external['ignition']['config']['merge'][0]['source'] = 'https://example.invalid/config'
        initial = copy.deepcopy(self.final)
        initial['systemd']['units'][0]['contents'] = '[Unit]\nDescription=Initial bootstrap\n'
        conflicting = copy.deepcopy(self.final)
        conflicting['storage'] = {'files': [{'path': POLICY, 'mode': 420, 'contents': data(b'{}')}]}
        for cfg in (external, initial, conflicting):
            self.assertEqual(self.check(cfg)['assessment'], 'Blocked')

    def test_empty_default_replace_resource_does_not_mean_replacement(self):
        config = copy.deepcopy(self.final)
        config['ignition']['config']['replace'] = {'verification': {}}
        self.assertEqual(self.check(config)['assessment'], 'Verified')
        config['ignition']['config']['replace']['source'] = 'https://example.invalid/config'
        self.assertEqual(self.check(config)['assessment'], 'Blocked')

    def test_missing_explicit_authorization_cannot_qualify(self):
        self.auth['authorized'] = False
        self.assertEqual(self.check()['assessment'], 'Blocked')

    def test_reboot_and_crash_gate_round_trip_preserves_other_domain_configuration(self):
        import xml.etree.ElementTree as ET
        xml='<domain><name>gobase_master_0</name><uuid>retained</uuid><memory>25165824</memory><on_poweroff>destroy</on_poweroff><on_reboot>restart</on_reboot><on_crash>restart</on_crash><devices><disk><source file="/new/owned.qcow2" /></disk></devices></domain>'
        gated=set_gate(xml, 'retained', True)
        self.assertEqual(ET.fromstring(gated).findtext('on_reboot'), 'destroy')
        restored=set_gate(gated, 'retained', False)
        self.assertEqual(ET.tostring(ET.fromstring(xml)), ET.tostring(ET.fromstring(restored)))
        with self.assertRaises(ValueError):set_gate(gated, 'retained', True)
        with self.assertRaises(ValueError):set_gate(xml, 'wrong', True)


if __name__ == '__main__':
    unittest.main()
