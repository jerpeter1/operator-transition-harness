"""Use the original byte-bound LVMS01 auditor for later source successors."""
import hashlib
from pathlib import Path
import lvms_park_setup as park


def validate_primary_final_audit(base, plan, archive_name):
    base = Path(base)
    saved = park.read_json(base / 'lvms01-assessment.json', 'Frozen LVMS01 assessment')
    source_dir = base / 'case-post-v5'
    path = source_dir / 'lvms_primary_final_audit.py'
    expected = saved.get('source_sha256', {}).get('lvms_primary_final_audit.py')
    park.require(not source_dir.is_symlink() and not path.is_symlink() and
                 hashlib.sha256(park.read_plain_bytes(path, 'Original frozen auditor')).hexdigest() == expected,
                 'Original frozen LVMS01 auditor source differs from the assessment binding')
    module = park.load_local_module(path, 'lvms_original_frozen_primary_auditor')
    result = module.validate_saved_assessment(base, plan, archive_name)
    return {**result, 'auditor_source_dir': source_dir.name}
