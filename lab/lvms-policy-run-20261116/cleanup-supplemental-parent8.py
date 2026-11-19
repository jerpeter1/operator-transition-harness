"""{desc} — Window08 offline skeleton (fail-closed)."""
from pathlib import Path
import hashlib, json
CLOSED_WINDOW07_INPUTS_SHA256 = 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b'
GROWTH_RECEIPT_NAME = 'lvms-retained-pool-growth-window08-receipt.json'
def require(o,m):
    if not o:
        raise ValueError(m)
def validate(base: Path):
    p = base / GROWTH_RECEIPT_NAME
    require(p.is_file(), 'Window08 growth receipt missing')
    j = json.loads(p.read_bytes())
    require(j.get('new_size_gib') == 300, 'Not 300 GiB')
    require((base / 'lvms-policy-run-20261116' / 'closed-window07-inputs-v1.json').is_file(), 'Closed Window07 inputs missing')
    raise RuntimeError('Window08 offline skeleton guard: live {name} not yet sealed')
