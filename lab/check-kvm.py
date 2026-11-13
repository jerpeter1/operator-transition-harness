#!/usr/bin/env python3
"""Read-only check that a libvirt domain is using host KVM acceleration."""
import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET


SCOPE = (
    'Actual L2 KVM acceleration only; not nested guest VM, SR-IOV, capacity, '
    'or cluster health qualification.'
)


def evaluate(domain, runner=None, virsh='virsh'):
    failures = []
    observed = {
        'requested_domain': domain,
        'domain_name': None,
        'domain_type': None,
        'qmp_present': None,
        'qmp_enabled': None,
    }
    if not isinstance(domain, str) or not domain or domain.startswith('-') or any(ord(c) < 32 for c in domain):
        return {
            'actual_l2_kvm_pass': False,
            'failures': ['Invalid domain name'],
            'observed': observed,
            'scope': SCOPE,
        }

    run = runner if runner is not None else subprocess.run

    def invoke(args):
        try:
            return run(args, check=False, capture_output=True, text=True, timeout=15, shell=False)
        except FileNotFoundError:
            raise RuntimeError('virsh executable not found')
        except subprocess.TimeoutExpired:
            raise RuntimeError('virsh command timed out')
        except OSError:
            raise RuntimeError('unable to execute virsh')

    dump_command = [virsh, '-c', 'qemu:///system', 'dumpxml', domain]
    try:
        dump = invoke(dump_command)
    except RuntimeError as exc:
        failures.append(str(exc))
        return _result(observed, failures)
    if dump.returncode != 0:
        failures.append(f'virsh dumpxml failed (exit {dump.returncode})')
        return _result(observed, failures)
    try:
        root = ET.fromstring(dump.stdout)
    except (ET.ParseError, TypeError):
        failures.append('domain XML is malformed')
        return _result(observed, failures)
    if root.tag != 'domain':
        failures.append('domain XML root is not <domain>')
        return _result(observed, failures)
    observed['domain_name'] = root.findtext('name')
    observed['domain_type'] = root.get('type')
    if observed['domain_name'] != domain:
        failures.append('domain XML name does not match requested domain')
        return _result(observed, failures)

    qmp_command = [
        virsh, '-c', 'qemu:///system', 'qemu-monitor-command', domain,
        json.dumps({'execute': 'query-kvm'}),
    ]
    try:
        qmp = invoke(qmp_command)
    except RuntimeError as exc:
        failures.append(str(exc))
        return _result(observed, failures)
    if qmp.returncode != 0:
        failures.append(f'query-kvm command failed (exit {qmp.returncode})')
        return _result(observed, failures)
    try:
        response = json.loads(qmp.stdout)
    except (json.JSONDecodeError, TypeError):
        failures.append('query-kvm response is malformed JSON')
        return _result(observed, failures)
    if not isinstance(response, dict) or not isinstance(response.get('return'), dict):
        failures.append('query-kvm response must contain a return object')
        return _result(observed, failures)
    result = response['return']
    observed['qmp_present'] = result.get('present')
    observed['qmp_enabled'] = result.get('enabled')

    if observed['domain_type'] != 'kvm':
        failures.append('domain XML type must be kvm')
    if observed['qmp_present'] is not True:
        failures.append('query-kvm present must be the boolean true')
    if observed['qmp_enabled'] is not True:
        failures.append('query-kvm enabled must be the boolean true')
    return _result(observed, failures)


def _result(observed, failures):
    return {
        'actual_l2_kvm_pass': not failures,
        'failures': failures,
        'observed': observed,
        'scope': SCOPE,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('domain', help='libvirt domain name to inspect on qemu:///system')
    args = parser.parse_args(argv)
    result = evaluate(args.domain)
    print(json.dumps(result, separators=(',', ':')))
    return 0 if result['actual_l2_kvm_pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
