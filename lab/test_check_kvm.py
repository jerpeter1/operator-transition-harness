import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock


MODULE_PATH = Path(__file__).with_name('check-kvm.py')
SPEC = importlib.util.spec_from_file_location('check_kvm', MODULE_PATH)
CHECK_KVM = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECK_KVM)


DOMAIN = 'sno-guest'
XML = f'<domain type="kvm"><name>{DOMAIN}</name></domain>'


def completed(stdout='', returncode=0):
    return type('Completed', (), {'stdout': stdout, 'returncode': returncode})()


class CheckKvmTests(unittest.TestCase):
    def test_enabled_and_present_kvm_passes_with_read_only_argv_calls(self):
        runner = Mock(side_effect=[completed(XML), completed('{"return":{"present":true,"enabled":true}}')])
        result = CHECK_KVM.evaluate(DOMAIN, runner=runner)
        self.assertTrue(result['actual_l2_kvm_pass'])
        self.assertEqual([], result['failures'])
        self.assertEqual(2, runner.call_count)
        dump_args = runner.call_args_list[0].args[0]
        qmp_args = runner.call_args_list[1].args[0]
        self.assertEqual(['virsh', '-c', 'qemu:///system', 'dumpxml', DOMAIN], dump_args)
        self.assertEqual(['virsh', '-c', 'qemu:///system', 'qemu-monitor-command', DOMAIN], qmp_args[:5])
        self.assertEqual({'execute': 'query-kvm'}, json.loads(qmp_args[5]))
        for call in runner.call_args_list:
            self.assertIs(call.kwargs['shell'], False)

    def test_present_but_disabled_kvm_fails(self):
        runner = Mock(side_effect=[completed(XML), completed('{"return":{"present":true,"enabled":false}}')])
        result = CHECK_KVM.evaluate(DOMAIN, runner=runner)
        self.assertFalse(result['actual_l2_kvm_pass'])
        self.assertIn('query-kvm enabled must be the boolean true', result['failures'])
        self.assertIs(result['observed']['qmp_present'], True)
        self.assertIs(result['observed']['qmp_enabled'], False)

    def test_non_kvm_domain_type_fails_even_when_qmp_reports_enabled(self):
        runner = Mock(side_effect=[completed(XML.replace('type="kvm"', 'type="qemu"')),
                                   completed('{"return":{"present":true,"enabled":true}}')])
        result = CHECK_KVM.evaluate(DOMAIN, runner=runner)
        self.assertFalse(result['actual_l2_kvm_pass'])
        self.assertIn('domain XML type must be kvm', result['failures'])
        self.assertEqual(2, runner.call_count)

    def test_domain_name_mismatch_stops_before_monitor_query(self):
        runner = Mock(return_value=completed('<domain type="kvm"><name>other-guest</name></domain>'))
        result = CHECK_KVM.evaluate(DOMAIN, runner=runner)
        self.assertFalse(result['actual_l2_kvm_pass'])
        self.assertIn('domain XML name does not match requested domain', result['failures'])
        runner.assert_called_once()

    def test_dumpxml_command_failure_fails_closed(self):
        runner = Mock(return_value=completed('', returncode=1))
        result = CHECK_KVM.evaluate(DOMAIN, runner=runner)
        self.assertFalse(result['actual_l2_kvm_pass'])
        self.assertIn('virsh dumpxml failed (exit 1)', result['failures'])
        runner.assert_called_once()

    def test_qmp_command_failure_fails_closed(self):
        runner = Mock(side_effect=[completed(XML), completed('', returncode=1)])
        result = CHECK_KVM.evaluate(DOMAIN, runner=runner)
        self.assertFalse(result['actual_l2_kvm_pass'])
        self.assertIn('query-kvm command failed (exit 1)', result['failures'])

    def test_malformed_xml_and_qmp_json_fail_closed(self):
        malformed_xml = CHECK_KVM.evaluate(DOMAIN, runner=Mock(return_value=completed('<domain')))
        self.assertIn('domain XML is malformed', malformed_xml['failures'])
        malformed_qmp = CHECK_KVM.evaluate(
            DOMAIN, runner=Mock(side_effect=[completed(XML), completed('{invalid')]))
        self.assertIn('query-kvm response is malformed JSON', malformed_qmp['failures'])

    def test_qmp_requires_strict_boolean_values(self):
        runner = Mock(side_effect=[completed(XML), completed('{"return":{"present":true,"enabled":"true"}}')])
        result = CHECK_KVM.evaluate(DOMAIN, runner=runner)
        self.assertFalse(result['actual_l2_kvm_pass'])
        self.assertIn('query-kvm enabled must be the boolean true', result['failures'])

    def test_result_scope_is_narrow_and_explicit(self):
        runner = Mock(side_effect=[completed(XML), completed('{"return":{"present":true,"enabled":true}}')])
        result = CHECK_KVM.evaluate(DOMAIN, runner=runner)
        self.assertIn('Actual L2 KVM acceleration only', result['scope'])
        self.assertIn('not nested guest VM', result['scope'])
        self.assertIn('SR-IOV', result['scope'])
        self.assertIn('cluster health qualification', result['scope'])


if __name__ == '__main__':
    unittest.main()
