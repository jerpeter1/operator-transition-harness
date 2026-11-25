"""Export a deliberately small, sanitized historical timeline; never operates the lab."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from pathlib import Path

G = 'gitops-full-20261112-serial3h/'
L = 'lvms-full-20261116-policy1/closed-window03-evidence/'
# Private input paths are used only on the evidence owner's machine. Never copied to the replay.
INPUTS = {
    'G01': (G+'fixture-ready.json', '3fff03ecca6fcf1461f3796a35946b80e33fa696dbdee6769f0eb21cc9688cd2', 'GitOps initial pinned application'),
    'G02': (G+'http-baseline-600-result.json', '7176baaaec1f52a4c9471b83c9de35692de0a2bfa556b1c42c45d19f0a453230', 'GitOps baseline HTTP observation'),
    'G03': (G+'boot-added-master-1.json', 'd115693a70a459ed3699613dd5fd34a09c55db7e7edabf471876895cf2edbe84', 'GitOps first addition boot'),
    'G04': (G+'etcd-20261112T224230Z.json', '644730c4c3ea966abebf6fa529c13e869939fd7c3ebc65dadee21b13d46dea7c', 'GitOps two-voter health observation'),
    'G05': (G+'boot-added-master-2.json', '7460fabe7c44c08c1ecdaf0e0f5ac52bf06e531659dbde90a0cf0ce952885f7c', 'GitOps second addition boot'),
    'G06': (G+'topology-confirmation-result.json', 'e03a57be27e1c64ed3b66544912563dc6b4bcc5cffc223bdf4b4b1abf9113615', 'GitOps topology confirmation'),
    'G07': (G+'etcd-20261112T232429Z.json', '84a568defedc7b1cc3ff8abdfaa8989a10879c22baa2c932519f869caf3bc098', 'GitOps final voter health observation'),
    'G08': (G+'resumed-fixture-qualification.json', '6fabcc79be8d82a4751d88a74eb04ab39f76436ac440c844106a5e64fa6e54dc', 'GitOps final pinned application qualification'),
    'G09': (G+'gitops-01-result.json', '011f86079b1d25db0c752eed7ba0aa1feae84f6c372f0d48b3c8b8b0e60ca076', 'GitOps transition evaluator and intervention record'),
    'G10': (G+'final-parking-collection/collected-observation-finish-receipt.json', 'bbc46a6c4d58b3a4e5e0deec651f5962caee9227e4c4edb975e3e3adb755eb87', 'GitOps natural HTTP observation finish'),
    'G11': (G+'post-topology-20261112T232413Z/endpointslices.json', '245f32c6d60d7888052d68fba8388ee124b236bfd5f3623bf792c8a426020323', 'GitOps application serving endpoint snapshot'),
    'G12': (G+'topology-postverification-delivery-check.json', '39049f4bfc49874c9be91a65a89d14b6d1b52737bdf84dc9db34070e5009f8bc', 'GitOps post-verification delivery recovery'),
    'L01': (L+'terminal-baseline-provenance-20261117T012149612504Z.json', 'cc91e6943992e463be3fdf110e87055061922bd863026de79408d5490822d81d', 'LVMS original writer baseline provenance'),
    'L02': (L+'added-master-1-booted.json', '97fb1a5f3770a3c255b6494bc7dcd508e1949d36c185ca98fdc8a6ef30d9f329', 'LVMS first addition boot'),
    'L03': (L+'lvms01-pre-boot2-qualified-20261116T232316444919Z-qualification.json', 'f1b38d4daaef1bcd710a430a82ce9c94dda81bb2fefa55bb53ffac922bb26473', 'LVMS two-node prerequisite check'),
    'L04': (L+'added-master-2-booted.json', 'baf513c23f3cfb0e1fb8cd5b2e3f49bfd29cc3130e4eb7ee01d9c4c21f32c28f', 'LVMS second addition boot'),
    'L05': (L+'lvms-topology-confirmation-result.json', 'e29848b7339c3ceb7d23b201c4d16970b965216bd5f305c0b6b4d4f131e1e714', 'LVMS native topology request'),
    'L06': (L+'lvms01-assessment.json', 'a8a094c9424ed09dd54a95f0824b4c13dc5b5675d239eae2f762e8c85fda2baa', 'LVMS final data, volume identity and resource assessment'),
    'L07': (L+'primary-final-archive-20261117T012126545560Z.binding.json', 'ef3ebe4decf90d271a864836257540f2d7e08dc96da96d9561759e14fd3079cc', 'LVMS independent read-only archive binding'),
    'L08': (L+'primary-final-archive-20261117T012126545560Z.jsonl', '3b4a5c2d373b6e8d0ec6f3ba1ec6eb7c71c822f2be7ba516432246ec4915dd82', 'LVMS read-only data archive (digest only)'),
    'L09': (L+'lvms01-post-window-ha-20261117T012136110869Z-qualification.json', '6c13968fdcef5f75706ecb0b98b94a3a00a0b6d3e094dc84e7f54d95ce24c343', 'LVMS three-node platform check'),
    'L10': (L+'lvms02-assessment.json', '4f5dac535d2e1b29ccbc8d31ba25d52bdea01e516d4be314b73b6b0501a6114b', 'LVMS added-node independent read and volume assessment'),
    'L11': (L+'lvms-resumed-ha-20261117T023552045633Z-qualification.json', 'ad7d232b11e4dc370aad082ca4f85f7af46c1aa993ba83d95affac04585f6a03', 'LVMS continuation after graceful parking'),
}


def require(ok, label):
    if not ok:
        raise ValueError('Evidence check failed: '+label)


def strict_json(raw):
    def pairs(items):
        out = dict(items)
        require(len(items) == len(out), 'duplicate keys')
        return out
    def constant(_):
        raise ValueError('Non-finite number in evidence')
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)


def load(root, inputs=INPUTS):
    out = {}
    for key, (rel, digest, _) in inputs.items():
        file = root / rel
        try:
            data = file.read_bytes()
        except OSError:
            raise ValueError(f'Missing required receipt: {key}') from None
        require(sha256(data).hexdigest() == digest, f'{key} digest mismatch')
        out[key] = strict_json(data) if file.suffix == '.json' else digest
    return out


def time(value):
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(dt.utcoffset() == timezone.utc.utcoffset(dt), 'UTC timestamp')
    return dt


def stamp(value):
    return time(value).strftime('%Y-%m-%d · %H:%M:%S UTC')


def ordered(*values):
    dts = list(map(time, values))
    require(all(a < b for a, b in zip(dts, dts[1:])), 'receipt chronology')


def voters(observation, n):
    c = observation['captures']
    require(all(c[k]['exit'] == 0 for k in ('members', 'health')), 'voter command status')
    m, h = (strict_json(c[k]['stdout']) for k in ('members', 'health'))
    require(len(m['members']) == len(h) == n and
            all(x.get('isLearner', False) is False for x in m['members']) and
            all(x['health'] is True for x in h), 'exact healthy voters')


def build(d):
    b, q, r, end = (d[k] for k in ('G02','G08','G09','G10'))
    c, h, e = r['evidence']['convergence'], r['evidence']['http'], end['summary']
    start, g1, g2 = b['observed_utc'], d['G03']['booted_utc'], d['G05']['booted_utc']
    confirm, done = c['confirmation_utc'], c['converged_utc']
    ordered(d['G01']['observed_utc'], start, g1, d['G04']['observed_utc'], g2, confirm,
            d['G07']['observed_utc'], q['observed_utc'], done, e['finished_utc'])
    voters(d['G04'], 2)
    voters(d['G07'], 3)
    require(b['accepted'] is True and (b['recorded_samples'], b['failed_samples'], b['missing_slots']) == (600,0,0), 'GitOps baseline')
    require(d['G01']['ready'] is True and q['status'] == 'Passed' and
            q['immutable_image_verified'] is True and q['application_sync'] == 'Synced' and
            q['application_health'] == 'Healthy' and
            d['G01']['application_revision'] == q['revision'] == c['application_revision'], 'pinned application continuity')
    endpoint = [ep for item in d['G11']['items']
                if item['metadata'].get('namespace') == 'operator-lab-app' and
                item['metadata'].get('labels',{}).get('kubernetes.io/service-name') == 'operator-lab-http'
                for ep in item['endpoints'] or []]
    require(len(endpoint) == 1 and endpoint[0]['conditions'] ==
            {'ready':True,'serving':True,'terminating':False}, 'ready application endpoint')
    delivery = d['G12']
    ordered(done, delivery['observed_utc'], e['finished_utc'])
    require(time(delivery['verification_result_utc']) == time(done) and delivery['original_controller_exit'] == 1 and
            delivery['canonical_result_rewritten'] is False and delivery['clock_reset'] is False,
            'post-verification delivery recovery')
    elapsed = (time(done)-time(confirm)).total_seconds()
    require(time(d['G06']['confirmed_utc']) == time(confirm) and d['G06']['confirmation_exit_code'] == 0 and
            elapsed == c['convergence_seconds'] < (time(d['G06']['events']['convergence_deadline_utc'])-time(confirm)).total_seconds() == 1800 and c['converged'] is True and
            r['status'] == 'Passed' and r['availability_verdict'] == 'Not graded' and
            len(r['harness_interventions']) == 2, 'GitOps verdict and original timer')
    require(end['intentional_stop'] is False and e['observation_complete'] is True and e['interrupted'] is False and
            e['samples'] == end['samples'] == h['samples'] == 10800 and
            e['failed_samples'] == end['failed_samples'] == h['failed_requests'] == 159 and
            e['successful_samples'] + e['failed_samples'] == e['samples'] and
            e['missed_schedule_slots'] == h['missing_scheduled_samples'] == h['content_mismatches'] == 0, 'GitOps HTTP result')

    v, a, v2, v3 = (d[k] for k in ('L05','L06','L03','L09'))
    p, resource = a['primary'], a['resource_evidence']['recomputed']
    counts = p['counts']
    vstart, v1, v2boot = resource['window_start_utc'], d['L02']['booted_utc'], d['L04']['booted_utc']
    vend, av, vc = resource['window_finish_utc'], a['observed_utc'], v['confirmed_utc']
    probes = list(d['L10']['nodes'].values())
    require(len(probes) == 2, 'two added-node assessments')
    added = max(x['data_verification']['verified_at'] for x in probes)
    resumed = d['L11']
    ordered(vstart, v1, v2['observed_utc'], v2boot, vc, vend, v3['observed_utc'], av, resumed['observed_utc'], added)
    require(resumed['expected_nodes'] == 3 and resumed['snapshot_prerequisites_pass'] is True, 'LVMS continuation')
    natural = d['L01']['natural_finish']
    require(natural['natural_completion'] is True and natural['started_at'] == vstart and
            natural['finished_at'] == vend and d['L01']['baseline_assessment'] == 'Observed' and
            v2['expected_nodes'] == 2 and v2['snapshot_prerequisites_pass'] is True and
            v3['expected_nodes'] == 3 and v3['snapshot_prerequisites_pass'] is True, 'LVMS baseline and platform sequence')
    require(v['confirmed'] is True and v['exit'] == 0 and v['requested_state_observed'] is True and
            v['infrastructure_before']['status']['controlPlaneTopology'] == 'SingleReplica' and
            v['infrastructure_after_confirmation']['spec']['controlPlaneTopology'] == 'HighlyAvailable' and
            a['native_confirmation_sha256'] == INPUTS['L05'][1] and
            a['platform_receipt_sha256'] == INPUTS['L09'][1], 'LVMS confirmation and assessment joins')
    volume = a['original_volume_identity']
    require(volume['verdict'] == 'Observed' and all(volume['before'][k] == volume['after'][k]
            for k in ('pvc_uid','pv_uid','volume_handle')) and len(a['nodes']) == 3 and
            all(any(c['type']=='Ready' and c['status']=='True' for c in node['status']['conditions'])
                for node in a['nodes'].values()) and len(a['etcd_current'][0]['members']) == 3 and
            len(a['etcd_current'][1]) == 3 and all(x['health'] is True for x in a['etcd_current'][1]), 'LVMS continuity and health')
    acknowledgments, transport, records = counts['successful_acknowledgements'], counts['failed_requests'], p['published_records']
    require(a['primary_archive_sha256'] == d['L07']['archive_sha256'] == d['L08'] and
            d['L07']['readonly_mount']['readonly'] is True and p['assessment'] == a['assessment'] == 'Observed' and
            acknowledgments + transport == counts['recorded_slots'] == 10800 and counts['missed_slots'] == 0 and
            records - acknowledgments == 30 and not p['failures'] and not p['problems'] and
            a['timing_verdict'] == 'Not graded' and a['resource_coverage'] == 'Partial', 'LVMS natural observation and read-only archive')
    require(d['L10']['assessment'] == 'Observed' and not d['L10']['problems'] and
            all(x['assessment'] == 'Observed' and x['data_verification']['verified_records'] == 30 and
                x['data_verification']['witness_complete'] is True for x in probes) and
            all(len({probes[0][k], probes[1][k], volume['after'][k]}) == 3
                for k in ('pvc_uid','pv_uid','volume_handle')), 'LVMS added-node reads and distinct volume identities')

    scenes = []
    def add(id, chapter, seconds, date, title, subtitle, phase, nodes, metric, value, detail, narration, *sources):
        scenes.append(dict(id=id, chapter=chapter, duration_s=seconds, date=date, title=title, subtitle=subtitle,
                           phase=phase, node_count=nodes, metric=metric, value=value, detail=detail,
                           narration=narration, sources=list(sources)))
    add('opening','intro',16,'November 12–17, 2026 · two lab runs','One node to three',
        'An application serving traffic. A storage workload writing records.','OVERVIEW',0,
        'REPLAY OF RECORDED LAB EVIDENCE','GitOps + LVMS','Separate historical runs · reconstructed visuals · elapsed time compressed',
        'What happens to a running application and its data when OpenShift moves from one node to three? Watch GitOps and L V M S in two separate lab runs. These are time-compressed reconstructions of recorded observations, not live footage.', 'G09','L06')
    add('gitops-before','gitops',18,stamp(start),'Start with an application on one node',
        'The application is running at a pinned revision before any node is added.','BEFORE',1,
        'BASELINE HTTP PROBE',f"{b['recorded_samples']}/{b['expected_slots']} successful",'No failed, missed or duplicate samples in this baseline.',
        'First, GitOps. The application is running on a single node at a pinned revision. A probe makes six hundred scheduled requests before the first addition. Every request succeeds. That is the baseline, not the result for the whole transition.', 'G01','G02')
    add('gitops-node2','gitops',18,stamp(g1),'Bring up the first addition',
        'The first added node boots. The lab waits for a verified two-voter state.','DURING',2,
        'BEFORE THE NEXT BOOT','2 healthy voters',f"Gate verified at {stamp(d['G04']['observed_utc'])}.",
        'The first added node boots while the application observation continues. The lab does not start the next node just because the guest booted. It waits for a fresh health check confirming exactly two healthy voters in the cluster database.', 'G03','G04')
    add('gitops-confirm','gitops',20,stamp(confirm),'Confirm the topology change',
        f'Final addition booted at {stamp(g2)}.','DURING',3,
        'ORIGINAL CONVERGENCE LIMIT','30 minutes','One actual confirmation · configuration rollout follows · original deadline retained.',
        'After the two-voter check, the second addition boots. The recorded confirmation starts the original thirty-minute convergence clock. The platform rolls out its configuration across the nodes. This view compresses time; it does not make the rollout instant or imply the application never dropped a request.', 'G04','G05','G06','G09')
    add('gitops-after','gitops',22,stamp(done),'The pinned app is healthy after rollout',
        'Three healthy voters, one serving endpoint, and the same revision Synced and Healthy.','AFTER',3,
        'CONFIRMATION TO FINAL VERIFICATION',f'{round(elapsed)//60}m {round(elapsed)%60:02d}s','Exploratory transition check: Passed. Not an uptime verdict.',
        'Final checks confirm three healthy voters, a serving endpoint and a healthy application at the same revision. The elapsed time from confirmation to final verification is about twenty-two minutes and fifty-five seconds, inside the original limit. That passes the exploratory transition check, not an availability target.', 'G06','G07','G08','G09','G11')
    add('gitops-http','gitops',24,stamp(e['finished_utc']),'Show the failed requests too',
        'The original three-hour observation finished naturally without a clock reset.','AFTER',3,
        'FULL HTTP OBSERVATION',f"{e['successful_samples']:,} OK  /  {e['failed_samples']} failed",'Zero missed samples · availability not graded · harness interventions disclosed.',
        'The full probe recorded ten thousand six hundred forty-one successes and one hundred fifty-nine failures, with no missed samples. Availability was not graded. The harness corrected bookkeeping and admission, and staged missing confirmation metadata. After verification the controller failed to report its update; independent readback confirmed it. Neither clock was reset.', 'G06','G09','G10','G12')
    add('lvms-before','lvms',17,stamp(vstart),'Start a writer on the original volume',
        'In a separate run, LVMS backs the volume used by a continuous writer.','BEFORE',1,
        'ORIGINAL DATASET','One volume, one writer','Acknowledged writes are independently checked after the transition.',
        'Now a different run. On one node, a writer writes numbered records to the original L V M S volume. The question is whether the same volume and its acknowledged data can be verified after the cluster changes topology.', 'L01','L06')
    add('lvms-node2','lvms',19,stamp(v1),'Add capacity without replacing the volume',
        'First addition boots; the two-node snapshot passes before the final addition.','DURING',2,
        'TWO-NODE PREREQUISITE','Passed',f"Recorded at {stamp(v2['observed_utc'])}.",
        'The first added node boots. A later snapshot verifies the two-node prerequisites, then the lab boots the final addition. The same writer observation spans those stages. The original volume remains the one to check after the change, rather than creating a replacement and calling that continuity.', 'L01','L02','L03','L04','L06')
    add('lvms-confirm','lvms',18,stamp(vc),'Request the three-node topology',
        f'The final addition booted at {stamp(v2boot)}.','DURING',3,
        'TOPOLOGY REQUEST','Highly Available','Requested state recorded here; three-node health is a later observation.',
        'The recorded confirmation requests the highly available topology. This is the request, not the finished state. The lab keeps the write observation running and checks topology, storage identity and the contents separately once the cluster has converged.', 'L04','L05','L06','L09')
    add('lvms-read','lvms',25,stamp(av),'Read back the original data',
        'Three Ready nodes. The original claim, persistent volume and storage handle match.','AFTER',3,
        'INDEPENDENT READ-ONLY ARCHIVE',f'{records:,} records verified',
        f'{acknowledgments:,} acknowledgements + {records-acknowledgments} setup records · {transport} transport failures · zero missed slots.',
        'The final check sees three Ready nodes and the same claim, persistent volume and storage handle. An independent read-only archive verifies ten thousand five hundred fifty-four records: ten thousand five hundred twenty-four acknowledged during the run, plus thirty setup records. There were also two hundred seventy-six transport failures. Data continuity does not mean uninterrupted access.', 'L06','L07','L08','L09')
    add('lvms-added','lvms',23,stamp(added),'Provision and read on both added nodes',
        'After parking and resuming the same three-node cluster, verify two distinct added volumes.','AFTER',3,
        'DURABLE READBACK','30 + 30 records',
        f"Independent readers passed · original resource sampling began {resource['leading_gap_seconds']:,.3f} seconds late.",
        'In a later continuation on the same cluster, independent readers verify thirty records on each of two new L V M S volumes, with durable write witnesses. The original run had an accepted resource-sampling gap of about ninety minutes. This replay does not fill it, grade storage timing, or show later cleanup.', 'L06','L10','L11')
    add('close','close',20,'November 12–17, 2026 · two lab runs','What made it through?',
        'GitOps: same revision healthy. LVMS: same volume and data verified.','RECAP',0,
        'EXPLORATORY LAB RESULTS','Two distinct proofs','No uptime SLA · no combined-run claim · later cleanup receipts not replayed.',
        'The two proofs answer different questions. GitOps checked that the same application revision was healthy after topology changed. L V M S checked that the original data and volume identity survived, and that both added nodes could provision new volumes. Both runs measured interruptions. Neither is a promise of uninterrupted service.', 'G08','G09','L06','L10','L11')
    manifest = dict(title='One node to three: GitOps and LVMS', chapters=[
        dict(id='intro',label='Opening'),dict(id='gitops',label='GitOps'),dict(id='lvms',label='LVMS'),dict(id='close',label='Recap')],
        scenes=scenes, sources={k:dict(label=label,sha256=digest) for k,(_,digest,label) in INPUTS.items()})

    validate_manifest(manifest)
    return manifest


SCENE_FIELDS = {'id','chapter','duration_s','date','title','subtitle','phase','node_count','metric','value','detail','narration','sources'}
SENSITIVE = re.compile(r'https?://|(?:\d{1,3}\.){3}\d{1,3}|\b(?:i|vol)-[a-f0-9]{8,}|'
                       r'\b[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\b|'
                       r'BEGIN .*PRIVATE KEY|\b(?:token|password|kubeconfig)\b|/home/|/Users/', re.I)


def validate_manifest(m):
    require(set(m) == {'title','chapters','scenes','sources'}, 'top-level allowlist')
    for ch in m['chapters']:
        require(set(ch) == {'id','label'}, 'chapter allowlist')
    chapters = [x['id'] for x in m['chapters']]
    require(chapters == ['intro','gitops','lvms','close'], 'chapter order')
    ids, observed, used, scene_order = set(), [], set(), []
    for s in m['scenes']:
        require(set(s) == SCENE_FIELDS, 'scene allowlist')
        require(s['id'] not in ids and s['chapter'] in chapters, 'unique scene identity')
        ids.add(s['id'])
        if not scene_order or scene_order[-1] != s['chapter']:
            scene_order.append(s['chapter'])
        require(type(s['duration_s']) is int and 10 <= s['duration_s'] <= 30, 'bounded scene length')
        require(type(s['node_count']) is int and 0 <= s['node_count'] <= 3, 'node count')
        require(s['phase'] in {'OVERVIEW','BEFORE','DURING','AFTER','RECAP'}, 'stage label')
        require(isinstance(s['sources'], list) and s['sources'] and set(s['sources']) <= set(m['sources']), 'evidence references')
        used.update(s['sources'])
        if s['chapter'] in {'gitops','lvms'}:
            observed.append(datetime.strptime(s['date'], '%Y-%m-%d · %H:%M:%S UTC'))
        for k in SCENE_FIELDS - {'duration_s','node_count','sources'}:
            require(isinstance(s[k],str) and s[k] and not SENSITIVE.search(s[k]), 'scene text privacy')
    require(scene_order == chapters and len(ids) == 12 and sum(x['duration_s'] for x in m['scenes']) == 240, 'four-minute edit')
    require(all(a < b for a,b in zip(observed,observed[1:])), 'scene chronology')
    require(used == set(m['sources']) == set(INPUTS), 'source coverage')
    for k, entry in m['sources'].items():
        require(set(entry) == {'label','sha256'} and (entry['sha256'],entry['label']) == INPUTS[k][1:], 'source allowlist')
    require(isinstance(m['title'], str) and m['title'] and not SENSITIVE.search(m['title']) and
            all(isinstance(ch['label'], str) and not SENSITIVE.search(ch['label']) for ch in m['chapters']), 'title privacy')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--evidence-root', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    try:
        replay = build(load(args.evidence_root))
        with args.output.open('x', encoding='utf-8') as f:
            f.write(json.dumps(replay, ensure_ascii=False, indent=2)+'\n')
    except (ValueError, KeyError, TypeError, FileExistsError) as exc:
        p.exit(1, f'Replay not exported: {exc}\n' if isinstance(exc, ValueError) else 'Replay not exported: incompatible evidence or existing output.\n')


if __name__ == '__main__':
    main()
