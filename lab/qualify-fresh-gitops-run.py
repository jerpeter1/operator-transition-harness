#!/usr/bin/env python3
"""Combine fresh-run evidence; missing evidence never becomes qualification.

The result covers exploratory GITOPS-01 only. HTTP outages are measured without
an availability SLA. Separate drift, GitOps HA, delivery and compute parking are
required independently before the wider qualification task is complete.
"""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path

HERE=Path(__file__).resolve().parent
DIGEST='sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c'
RUN='gitops-full-20261112'

def load_module(name,file):
 spec=importlib.util.spec_from_file_location(name,HERE/file);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

def utc(value):
 stamp=dt.datetime.fromisoformat(value.replace('Z','+00:00'))
 if stamp.tzinfo is None:raise ValueError('Evidence timestamp lacks timezone')
 return stamp.astimezone(dt.timezone.utc)

def z(value):return utc(value).isoformat().replace('+00:00','Z')

def evaluate(directory):
 failures=[];details={}
 def read(name):return json.loads((directory/name).read_text())
 def need(value,message):
  if not value:raise ValueError(message)
 try:
  marker=read('first-mutation.json');events=read('case-events-progress.json');topology=read('topology-completion-verified.json');confirmation=read('topology-confirmation-result.json')
  need(marker['run']==events['run']==RUN and marker['prior_observation_interrupted'] is False,'Fresh uninterrupted run binding missing')
  need(marker['first_mutation_utc']==events['first_mutation_utc']==topology['first_mutation_utc']==confirmation['first_mutation_utc'],'First mutation differs across authoritative receipts')
  need(events['confirmed_utc']==topology['confirmed_utc']==confirmation['confirmed_utc'] and confirmation['confirmation_exit_code']==0,'Successful original topology confirmation is not bound')
  need(topology['interventions_during_topology']==[] and confirmation['interventions_during_topology']==[],'Topology required an assisted intervention')
  first=utc(marker['first_mutation_utc']);confirmed=utc(confirmation['confirmed_utc']);verified=utc(topology['verified_utc'])
  need(first<=confirmed<=verified and (verified-confirmed).total_seconds()<=1800,'Final topology verification exceeded the original convergence clock')
  baseline=marker['gates']['baseline'];need(baseline['accepted'] is True and baseline['complete'] is True and [baseline[k] for k in ['window_seconds','expected_slots','recorded_samples','failed_samples','missing_slots','duplicate_slots']]==[600,600,600,0,0,0],'Healthy first-600 baseline not proven')
  pre=Path(marker['gates']['qualification']['snapshot']);post=Path(topology['snapshot'])
  core_events={'first_mutation_utc':z(marker['first_mutation_utc']),'confirmed_utc':z(confirmation['confirmed_utc']),'converged_utc':z(topology['verified_utc']),'confirmation_exit_code':0,'interventions':[]}
  convergence=load_module('fresh_convergence','check-gitops-01-convergence.py').evaluate(pre,post,HERE/'gitops-01-contract.json',DIGEST,core_events)
  details['convergence']=convergence;need(convergence['converged'] is True,'Full SNO-to-HA convergence evaluator refused evidence: '+str(convergence['blockers']))
  need(topology['within_original_1800_second_limit'] is True,'Original convergence deadline not verified')
  for index in (1,2):
   boot=read(f'boot-added-master-{index}.json');need(boot['run']==RUN and boot['node_index']==index and boot['domain_running'] is True and boot['retained_uuid_verified'] is True and boot['disk_has_no_backing_file'] is True and boot['old_nvram_unchanged'] is True,'Fresh retained added-node boot not proven')
   need(boot['plan_sha256']==marker['plan_sha256'] and boot['first_mutation_utc']==marker['first_mutation_utc'] and boot['first_mutation_sha256']==hashlib.sha256((directory/'first-mutation.json').read_bytes()).hexdigest(),'Added-node boot does not bind the immutable start marker')
   need(first<=utc(boot['booted_utc'])<=confirmed,'Added-node boot outside marked provisioning interval')
   serving=read(f'serving-consumed-master-{index}.json');need(serving['status']=='Passed' and serving['tls_chain_hostname_time_verified'] is True,'Issued serving certificate not consumed')
  fixture=read('resumed-fixture-qualification.json');need(fixture['status']=='Passed' and fixture['ha_enabled'] is False and fixture['immutable_image_verified'] is True and fixture['scc']=='restricted-v2' and fixture['positive_arbitrary_uid'] is True,'Pinned non-HA fixture/security verification missing')
  need(utc(fixture['observed_utc'])>=utc(topology['converged_utc']) and utc(fixture['observed_utc'])<=verified,'Fixture check does not bind final topology verification')
  rows=[json.loads(line) for line in (directory/'http-continuous.jsonl').read_text().splitlines()]
  need(rows[0]['duration_seconds']==7200 and rows[0]['model']=='fixed-cadence-bounded' and rows[0]['max_in_flight']==6,'Original full fixed-cadence window is not bound')
  contract=json.loads((HERE/'gitops-01-contract.json').read_text())
  http=load_module('fresh_http','summarize-transition-http.py').summarize(rows,contract,marker['first_mutation_utc'],topology['verified_utc']);details['http']=http
  need(http['coverage']=='Complete sampled window' and http['issues']==[],'Continuous full-case HTTP coverage incomplete')
  need(http['content_mismatches']==0,'Application returned an unexpected successful response body')
  natural=read('http-natural-completion.json');need(natural['sha256']==hashlib.sha256((directory/'http-continuous.jsonl').read_bytes()).hexdigest() and natural['summary']==rows[-1],'Natural HTTP completion does not bind the raw record')
  # Resource observations cover the marked operation and final verification.
  resources=[json.loads(line) for line in (directory/'resource-observations.jsonl').read_text().splitlines()]
  times=[utc(r['observed_utc']) for r in resources];need(times==sorted(set(times)) and times[0]<=first and times[-1]>=verified,'Resource observation span is incomplete')
  bracket_indices={i for i in range(len(times)-1) if times[i]<=verified and times[i+1]>=first}
  selected_indices=sorted(bracket_indices|{i+1 for i in bracket_indices})
  selected=[resources[i] for i in selected_indices]
  need(len(selected)>1,'Resource observation series missing')
  need(all((utc(b['observed_utc'])-utc(a['observed_utc'])).total_seconds()<=90 for a,b in zip(selected,selected[1:])),'Resource observation has an unknown gap above 90 seconds')
  need(all(r['host_floor_breached'] is False and r['host_available_mib']>=4096 and r['host_free_gib']>=40 and r['pool_identity_verified'] is True and r['pool_free_gib']>=40 and r['host_oom_kill_delta']==0 for r in selected),'Measured host/storage floor or identity violation')
  details['resources']={'samples_in_case':len(selected),'min_host_available_mib':min(r['host_available_mib'] for r in selected),'min_root_free_gib':min(r['host_free_gib'] for r in selected),'min_pool_free_gib':min(r['pool_free_gib'] for r in selected),'scope':'Observed host floors only; no combined-load, stress, or production-capacity qualification'}
 except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError) as exc:failures.append(str(exc))
 return {'case':'GITOPS-01','run':RUN,'status':'Passed' if not failures else 'Incomplete','evaluated_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'failures':failures,'evidence':details,'availability_verdict':'Not graded','scope':'Fresh OS on retained virtual hardware; exploratory pinned release only. Recorded HTTP failures remain measured failures; no availability SLA or production support claim.'}

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run-directory',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
 result=evaluate(args.run_directory)
 fd=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:json.dump(result,f,indent=2);f.write('\n')
 print(json.dumps({'case':result['case'],'status':result['status'],'failures':result['failures']}));return 0 if result['status']=='Passed' else 2

if __name__=='__main__':raise SystemExit(main())
