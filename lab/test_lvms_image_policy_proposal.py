import base64
import copy
import json
import unittest

from lvms_image_policy_proposal import PAYLOAD_DIGEST, PAYLOAD_VERSION, propose


class ExactDigestProposalTests(unittest.TestCase):
    def setUp(self):
        self.repo = 'quay.io/openshift-release-dev/ocp-v5.0-art-dev'
        self.image = self.repo + '@sha256:' + 'a' * 64
        signed = [{'type': 'sigstoreSigned', 'keyData': 'PUBLIC-KEY',
                   'signedIdentity': {'type': 'matchRepoDigestOrExact'}}]
        self.policy = {'default': [{'type': 'insecureAcceptAnything'}],
                       'transports': {'docker': {self.repo: copy.deepcopy(signed)},
                                      'atomic': {self.repo: copy.deepcopy(signed)}}}
        self.release = {'digest': PAYLOAD_DIGEST, 'metadata': {'version': PAYLOAD_VERSION},
                        'references': {'spec': {'tags': [{'name': 'component',
                            'from': {'kind': 'DockerImage', 'name': self.image}}]}}}

    def test_only_exact_digest_exception_is_added_and_all_original_rules_remain(self):
        original = copy.deepcopy(self.policy)
        result = propose(self.policy, self.release)
        self.assertFalse(result['authorized'])
        self.assertFalse(result['applied'])
        self.assertEqual(self.policy, original)
        self.assertEqual(result['image_count'], 1)
        self.assertEqual(result['policy']['default'], original['default'])
        self.assertEqual(result['policy']['transports']['atomic'], original['transports']['atomic'])
        self.assertEqual(result['policy']['transports']['docker'][self.repo], original['transports']['docker'][self.repo])
        self.assertEqual(result['policy']['transports']['docker'][self.image], [{'type': 'insecureAcceptAnything'}])
        file = result['machine_config']['spec']['config']['storage']['files'][0]
        self.assertEqual(json.loads(base64.b64decode(file['contents']['source'].split(',', 1)[1])), result['policy'])

    def test_mutable_reference_or_other_repository_or_payload_is_rejected(self):
        for image in (self.repo + ':latest', 'quay.io/other/image@sha256:' + 'a' * 64):
            release = copy.deepcopy(self.release)
            release['references']['spec']['tags'][0]['from']['name'] = image
            with self.subTest(image=image), self.assertRaises(ValueError):
                propose(self.policy, release)
        self.release['digest'] = 'sha256:' + 'b' * 64
        with self.assertRaises(ValueError):
            propose(self.policy, self.release)

    def test_missing_original_policy_is_never_replaced_by_a_permissive_default(self):
        with self.assertRaises(ValueError):
            propose({}, self.release)


if __name__ == '__main__':
    unittest.main()
