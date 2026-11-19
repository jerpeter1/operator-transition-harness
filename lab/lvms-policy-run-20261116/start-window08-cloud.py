"""Start cloud host for Window08 (offline skeleton)."""
from pathlib import Path
import hashlib, json
def validate(base:Path):
    p=base / 'lvms-retained-pool-growth-window08-receipt.json'
    if not p.is_file(): raise ValueError('Growth receipt missing')
    raise RuntimeError('Window08 start cloud offline guard')
