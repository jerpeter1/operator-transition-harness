import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import datetime,hashlib,json,os,pathlib,re
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');intent=json.loads((b/'actual-image-policy-intent.json').read_bytes());positive=json.loads((b/'actual-image-policy-positive.json').read_bytes());negative=json.loads((b/'actual-image-policy-negative.json').read_bytes());summary=json.loads((b/'actual-image-policy-summary.json').read_bytes());proposal=json.loads((b/'approved-proposal.json').read_bytes());allowed={c['scope'] for c in proposal['changes']}
assert intent['positive'] in allowed and intent['negative'] not in allowed
assert positive['exit']==0 and negative['exit']==125
assert 'Source image rejected: A signature was required, but no signature exists' in negative['stderr']
assert summary['policy_unchanged'] and summary['guest_boot_id']==intent['boot_id'] and summary['policy_sha256']==intent['policy_sha256']
result={'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'qualified':True,'positive_digest':intent['positive'],'negative_digest':intent['negative'],'negative_kind':intent['negative_kind'],'positive_exit':positive['exit'],'negative_exit':negative['exit'],'negative_signature_rejected':True,'reason':'Source image rejected: A signature was required, but no signature exists','durations_seconds':summary['durations_seconds'],'policy_unchanged':True,'image_executed':False,'guest_boot_id':intent['boot_id'],'policy_sha256':intent['policy_sha256'],'classifier_correction':'Original phrase matcher omitted the actual "A signature was required" wording. Original raw command outputs and summary preserved; no pulls replayed.','source_receipts_sha256':{name:hashlib.sha256((b/name).read_bytes()).hexdigest() for name in ['actual-image-policy-intent.json','actual-image-policy-positive.json','actual-image-policy-negative.json','actual-image-policy-summary.json']}}
with (b/'actual-image-policy-qualified-v2.json').open('x') as f:json.dump(result,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(result))
''',40)
with (HERE/'actual-image-policy-qualified-v2.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
