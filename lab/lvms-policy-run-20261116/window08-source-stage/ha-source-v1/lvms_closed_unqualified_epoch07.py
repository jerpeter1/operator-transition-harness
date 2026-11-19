"""Reproduce closed Window07 physical facts while retaining its unqualified scope.

The literal 03–06 validator is unchanged. This adapter requires its caller's
already validated last guest epoch and explicit host-only intervention facts.
File identity is not content continuity. This module grants no live readiness,
volume/data, authorization or mutation verdict.
"""
import datetime as dt
import hashlib
import json
from pathlib import Path
import lvms_closed_host_epochs as host

RUN = 'lvms-full-20261116-policy1'
BOOT = '27e2a924-96e9-4f65-8533-868248e731ad'
PREVIOUS_HOST = 'f72cd037-e08d-4cc2-8449-d96c450f39e4'
ARCHIVE = '29223f86b5c657483533150a1000a19a8359224bb8b5e47b585c867ee22f70c3'
MANIFEST = 'cff34b7f530bbd4d0add7527305e0df9f08a0675110d29f8b92ea3927f8b0ca2'
STOP = '066e9226dd8b7fc721d5f37aed8c77338e8c91c79e37093783f2296c9ada2065'
RAW = '49e44c39e7bbc4fc387f38dd9a593b00214be108338ba066916e19c4617a43f7'
HOST_SOURCE = '302cbf414ecd0f7a4874bd046065045d82313368f07d226c1727908beaedfbbf'


def require(value, message):
    if not value:
        raise ValueError(message)


def read_input(reference, roots):
    require(isinstance(reference, dict) and set(reference) == {'origin', 'path', 'sha256'} and
            reference['origin'] in roots, 'Malformed epoch07 input reference')
    path = host.safe_file(roots[reference['origin']], reference['path'])
    raw = path.read_bytes()
    require(host.sha(raw) == reference['sha256'], 'Epoch07 input hash changed: ' + reference['path'])
    return raw, path


def validate_closed_unqualified_epoch07(inventory_path, *, inventory_sha256,
                                      archive_root, client_root, prior_host_epoch,
                                      host_only_events):
    """Return physical closure facts, explicitly not a Window07 qualification."""
    require(host.sha(Path(host.__file__).read_bytes()) == HOST_SOURCE,
            'Frozen physical-fact helper source changed')
    raw = Path(inventory_path).read_bytes()
    require(host.sha(raw) == inventory_sha256, 'Epoch07 inventory differs from caller pin')
    inventory = json.loads(raw)
    require(inventory.get('schema') == 'lvms-closed-unqualified-epoch07-inputs-v1' and
            inventory.get('run') == RUN, 'Unexpected epoch07 inventory')
    refs = inventory['inputs']
    require(set(refs) == {'plan','window','cloud_binding','prestart','boot_result','boot_intent','boot_preview',
        'stop_result','stop_intent','stop_preview','stop_raw','ha_source_manifest','cleanup_source_manifest',
        'source_review','outcome','coordinator_result','recovery_result','identity_gate_result','resource_breach',
        'resource_stream','resource_finished','past_guest_stop','past_guest_raw','cloud_stop','archive_manifest',
        'copy_receipt'}, 'Epoch07 input roles are incomplete or unexpected')
    roots = {'combined_archive': archive_root, 'owner_client_workspace': client_root}
    loaded = {role: read_input(ref, roots) for role, ref in refs.items()}
    values = {role: json.loads(pair[0]) for role, pair in loaded.items() if role != 'resource_stream'}
    archive_ref = inventory.get('archive_reference', {})
    require(archive_ref.get('origin') == 'owner_client_workspace' and archive_ref.get('sha256') == ARCHIVE and
            archive_ref.get('path') == 'case-window07-evidence-20261117T090928720174Z.tar.gz' and
            refs['archive_manifest']['sha256'] == MANIFEST,
            'Closed archive/manifest handoff pin differs')
    manifest, copied = values['archive_manifest'], values['copy_receipt']
    file_hashes = manifest.get('files_sha256', {})
    require(manifest.get('schema') == 'lvms-private-case-copy-v1' and manifest.get('run') == RUN and
            len(file_hashes) == copied.get('file_count') == copied.get('locally_reverified_files') == 190 and
            copied.get('archive_sha256') == ARCHIVE and copied.get('manifest_sha256') == MANIFEST and
            copied.get('uncompressed_bytes') == 2514259,
            'Owner-verified closed copy/manifest differs')
    # Recheck every uncompressed file. The compressed archive is a literal handoff
    # reference, not a required runtime transfer or an archive-byte recheck claim.
    for name, digest in file_hashes.items():
        require(host.sha(host.safe_file(archive_root, name).read_bytes()) == digest,
                'Closed epoch07 manifested file changed: ' + name)
    expected_names = {name for name in file_hashes if name.startswith('case-window-07/')}
    actual_names = {p.relative_to(Path(archive_root)).as_posix()
                    for p in (Path(archive_root)/'case-window-07').rglob('*')
                    if p.is_file() and '__pycache__' not in p.parts}
    require(actual_names == expected_names and not any(
            Path(name).name.startswith('lvms03-cleanup-successor07-') for name in expected_names),
            'Epoch07 contains extra evidence or a cleanup preview/apply artifact')
    plan, window, cloud, pre, boot, intent, stop, stop_intent, stopped = (
        values[k] for k in ('plan', 'window', 'cloud_binding', 'prestart', 'boot_result',
                           'boot_intent', 'stop_result', 'stop_intent', 'stop_raw'))
    require(refs['plan']['sha256'] == host.PLAN_SHA and plan.get('run') == RUN and
            window.get('schema') == 'lvms-ha-followon-window-v1' and window.get('run') == RUN and
            window.get('window_id') == 'case-window-07' and window.get('instance_id') == host.INSTANCE and
            window.get('host_boot_id') == BOOT and window.get('previous_host_boot_id') == PREVIOUS_HOST,
            'Epoch07 plan/window/host identity differs')
    events = host_only_events.get('events', [])
    require(host_only_events.get('schema') == 'lvms-host-only-event-facts-v1' and
            host_only_events.get('run') == RUN and host_only_events.get('input_inventory_sha256') ==
                '0a8176b7bd46246d4502a90aa2bc2e546eec8a3b7745e27d460acc551aa2a9fc' and
            [e.get('event_id') for e in events] == ['source-retrieval-20261117-v1','source-retrieval-20261117-v2'] and
            events[0].get('previous_host_boot_id') == prior_host_epoch.get('host_boot_id') and
            events[0].get('host_boot_id') == events[1].get('previous_host_boot_id') ==
                '296943e8-4421-4a95-b1ac-5888f47d2a46' and
            events[1].get('host_boot_id') == PREVIOUS_HOST and
            host.stamp(host_only_events['last_deadline_utc']) == host.stamp(events[1]['deadline_utc']),
            'Epoch07 requires both validated host-only intervention facts')
    require(prior_host_epoch.get('window_id') == 'case-window-06' and
            prior_host_epoch.get('host_boot_id') == window.get('last_guest_epoch_host_boot_id') ==
                '43a0c4e1-f4f5-41b3-ae58-1059497ab387' and
            refs['past_guest_stop']['sha256'] == prior_host_epoch.get('stop_sha256') == window.get('prior_stop_result_sha256') and
            refs['past_guest_raw']['sha256'] == prior_host_epoch.get('raw_sha256') == window.get('prior_host_raw_sha256') and
            host_only_events.get('last_host_boot_id') == PREVIOUS_HOST and
            host.stamp(window['started_utc']) > host.stamp(host_only_events['last_deadline_utc']),
            'Epoch07 omits the last qualified guest stop or intervening host-only events')
    require(cloud.get('instance_id') == host.INSTANCE and cloud.get('instance_type') == 'r7i.2xlarge' and
            cloud.get('state') == 'running' and cloud.get('host_boot_id') == BOOT and
            cloud.get('attachment_set_unchanged') is True and all(
                set(cloud.get(k, [])) == host.VOLUMES for k in
                ('previous_volume_ids', 'current_volume_ids', 'volume_ids')),
            'Epoch07 cloud attachment set differs')
    for value, field, role in (
            (window,'cloud_binding_sha256','cloud_binding'), (pre,'window_sha256','window'),
            (boot,'intent_sha256','boot_intent'), (intent,'preview_sha256','boot_preview'),
            (stop_intent,'preview_sha256','stop_preview'), (stop,'window_sha256','window'),
            (stop,'cloud_binding_sha256','cloud_binding'), (stop,'prestart_capture_sha256','prestart'),
            (stop,'boot_intent_sha256','boot_intent'), (stop,'boot_result_sha256','boot_result'),
            (stop,'intent_sha256','stop_intent'), (stop_intent,'window_sha256','window'),
            (stop_intent,'prestart_capture_sha256','prestart'),
            (stop_intent,'boot_intent_sha256','boot_intent'), (stop_intent,'boot_result_sha256','boot_result')):
        require(value.get(field) == refs[role]['sha256'], 'Epoch07 receipt chain differs: ' + field)
    for role, key in (('ha_source_manifest','ha_source_manifest_sha256'),
                      ('cleanup_source_manifest','cleanup_source_manifest_sha256')):
        require(window.get(key) == refs[role]['sha256'], 'Epoch07 source manifest pin differs')
        host.verify_source_manifest(values[role], loaded[role][1])
    require(window.get('source_review_sha256') == refs['source_review']['sha256'] and
            values['source_review'].get('review_complete') is True,
            'Epoch07 source review binding differs')
    sources = intent.get('source_sha256', {})
    require(sources and all(values['ha_source_manifest']['files_sha256'].get(n) == h for n,h in sources.items()) and
            pre.get('schema') == 'lvms-ha-resume-prestart-capture-v1' and
            pre.get('host_capture_sha256') == host.sha(host.canonical(pre.get('host_capture'))) and
            pre.get('source_sha256') == sources == boot.get('source_sha256') and
            boot.get('schema') == 'lvms-ha-resume-boot-result-v1' and
            intent.get('schema') == 'lvms-ha-resume-boot-intent-v1' and intent.get('one_shot') is True and
            boot.get('old_guests_remain_off') is True and boot.get('permanent_firewall_unchanged') is True and
            boot.get('running_guest_uuids') == {n['name']: n['uuid'].lower() for n in plan['nodes']} and
            boot.get('kubernetes_readiness_or_LVMS_verdict') == 'not evaluated',
            'Epoch07 one-shot boot/source scope differs')
    start, cutoff, deadline = (host.stamp(window[k]) for k in
                               ('started_utc','preparation_cutoff_utc','deadline_utc'))
    require(cutoff == start+dt.timedelta(minutes=30) and deadline == start+dt.timedelta(minutes=45) and
            start <= host.stamp(cloud['observed_utc']) <= host.stamp(intent['created_utc']) <=
            host.stamp(pre['captured_utc']) <= host.stamp(boot['completed_utc']) <=
            host.stamp(stop_intent['created_utc']) <= host.stamp(stop['completed_utc']) <=
            host.stamp(stopped['captured_utc']) < deadline,
            'Epoch07 chronology differs')
    require(refs['stop_result']['sha256'] == STOP and refs['stop_raw']['sha256'] == RAW and
            stop.get('schema') == 'lvms-final-ha-stop-window07-v3-result-v1' and
            stop.get('run') == RUN and stop.get('all_six_domains_off') is True and
            stop.get('destroy_or_force_performed') is False and stop.get('auto_stop_timer_unchanged') is True and
            stopped.get('host_boot_id') == BOOT and
            stop.get('media_sha256') == values['past_guest_stop'].get('media_sha256'),
            'Epoch07 graceful closure differs from the pinned stop/raw/media facts')
    before, after = pre['host_capture'], stopped
    require(before.get('plan_sha256') == after.get('plan_sha256') == host.PLAN_SHA and
            intent.get('revalidation_host_capture_sha256') == host.sha(host.canonical(intent.get('revalidation_host_capture'))),
            'Epoch07 capture plan/revalidation hash differs')
    before_files, after_files = host.file_facts(before), host.file_facts(after)
    before_domains, after_domains = host.domain_facts(before), host.domain_facts(after)
    before_mounts, after_mounts = host.mounts(before), host.mounts(after)
    pools = host.pool_facts(pre)
    for capture in (before, intent['revalidation_host_capture'], after):
        host.bind_current_pool_mount(capture, pools)
    host.compare_files(host.file_facts(intent['revalidation_host_capture']), before_files, cross_boot=False)
    host.compare_files(before_files, after_files, cross_boot=False)
    require(host.domain_facts(intent['revalidation_host_capture']) == before_domains == after_domains and
            host.mounts(intent['revalidation_host_capture']) == before_mounts == after_mounts and
            stop.get('final_backing_file_metadata') == after['backing_file_metadata'] and
            stop.get('domain_uuid') == {n:r['uuid'] for n,r in after_domains.items()} and
            stop.get('final_domain_xml_sha256') == {n:r['xml_sha256'] for n,r in after_domains.items()},
            'Epoch07 intent/prestart/stop physical identities differ')
    host.compare_files(prior_host_epoch['files'], before_files, cross_boot=True)
    host.compare_mounts(prior_host_epoch['mounts'], before_mounts, cross_boot=True)
    host.compare_pools(prior_host_epoch['pools'], pools, cross_boot=True)
    require(prior_host_epoch['domains'] == before_domains, 'Epoch07 changed prior VM definitions/attachments')
    timer = after.get('auto_stop_timer', {})
    require(timer.get('active') is True and timer.get('unit_sha256') == host.TIMER_SHA and
            timer.get('on_boot_interval_us') == 4*60*60*1_000_000 and
            timer.get('target_service') == 'lab-autostop.service' and
            pre.get('timer_definition', {}).get('unit_sha256') == host.TIMER_SHA,
            'Epoch07 native timer identity differs')
    outcome, coordinator, recovery, gate, breach = (values[k] for k in
        ('outcome','coordinator_result','recovery_result','identity_gate_result','resource_breach'))
    require(outcome.get('schema') == 'lvms03-window07-outcome-v1' and outcome.get('assessment') == 'Blocked' and
            outcome.get('window_sha256') == coordinator.get('window_sha256') == refs['window']['sha256'] and
            coordinator.get('schema') == 'lvms03-window07-cleanup-execution-v1' and
            coordinator.get('assessment') == 'Blocked' and coordinator.get('exit') == 2 and
            outcome.get('steps') == coordinator.get('steps') == [] and
            outcome.get('receipts') == coordinator.get('receipts') == [] and
            outcome.get('sources') == coordinator.get('sources') and
            outcome['sources'].get('manifest_sha256') == refs['cleanup_source_manifest']['sha256'] and
            outcome['sources'].get('files_sha256') == values['cleanup_source_manifest']['files_sha256'] and
            outcome.get('phase') == coordinator.get('phase') == 'waiting-for-qualified-ha' and
            recovery.get('exit') == gate.get('exit') == 2 and gate.get('mutation') is False and
            gate.get('reason') == 'Resource breach recorded' and outcome.get('timing_verdict') == 'Not graded',
            'Epoch07 hold scope or no-mutation evidence differs')
    samples = [json.loads(line) for line in loaded['resource_stream'][0].splitlines() if line]
    require(samples and all(s.get('host_boot_id') == BOOT for s in samples) and
            samples[0].get('host_floor_breached') is False and samples[0].get('pool_identity_verified') is True and
            host.stamp(samples[0]['observed_utc']) < host.stamp(intent['created_utc']) and
            breach in samples and breach.get('host_floor_breached') is True and
            breach.get('pool_identity_verified') is True and 0 < breach.get('pool_free_gib',0) < 40 and
            breach.get('host_available_mib',0) >= 4096 and breach.get('host_free_gib',0) >= 40 and
            breach.get('host_oom_kill_delta_since_sampling_start') == 0 and
            host.stamp(breach['observed_utc']) <= host.stamp(coordinator['updated_utc']) <=
            host.stamp(recovery['at']) < host.stamp(stop_intent['created_utc']),
            'Epoch07 original resource sample/breach/hold chronology differs')
    closed = values['cloud_stop']
    require(closed.get('state') == 'stopped' and closed.get('instance_id') == host.INSTANCE and
            closed.get('same_smaller_instance') is True and closed.get('before_fixed_deadline') is True and
            closed.get('all_six_guests_previously_verified_off') is True and
            set(closed.get('retained_volume_ids', [])) == host.VOLUMES and closed.get('stop_result_sha256') == STOP and
            host.stamp(stopped['captured_utc']) <= host.stamp(values['resource_finished']['finished_utc']) <=
            host.stamp(closed['observed_utc']) < deadline,
            'Epoch07 resource/guest/cloud closure chronology or identity differs')
    return {'schema':'lvms-closed-unqualified-epoch07-facts-v1','run':RUN,'window_id':'case-window-07',
            'host_boot_id':BOOT,'stop_sha256':STOP,'raw_sha256':RAW,'deadline':deadline.isoformat(),
            'files':after_files,'domains':after_domains,'mounts':after_mounts,'pools':pools,
            'input_inventory_sha256':host.sha(raw),'archive_reference_sha256':ARCHIVE,
            'archive_bytes_rechecked':False,'manifested_files_rechecked':190,
            'prior_host_epoch_sha256':host.sha(host.canonical(prior_host_epoch)),
            'host_only_interventions_sha256':host.sha(host.canonical(host_only_events)),
            'runtime_qualified':False,'new_data_proof':False,'cleanup_applied':False,
            'scope':'Closed physical identity and resource-held no-mutation facts only; no Window07 HA/runtime/data pass or continuous content proof'}
