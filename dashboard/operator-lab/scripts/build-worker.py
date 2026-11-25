#!/usr/bin/env python3
"""Dependency-free Worker build; embed only reviewed dashboard assets."""
import json
import mimetypes
from pathlib import Path

root = Path(__file__).resolve().parents[1]
assets = {}
for path in sorted((root / 'dist').rglob('*')):
    if path.is_file() and 'server' not in path.relative_to(root / 'dist').parts and '.openai' not in path.parts:
        assets['/' + path.relative_to(root / 'dist').as_posix()] = {
            'type': mimetypes.guess_type(path.name)[0] or 'application/octet-stream',
            'body': path.read_text(),
        }
output = root / 'dist/server/index.js'
output.parent.mkdir(exist_ok=True)
output.write_text((root / 'worker/handler.mjs').read_text() + '\nconst assets = ' +
                  json.dumps(assets) + ';\nexport default {fetch: (request, env) => handle(request, env, assets)};\n')
metadata = root / 'dist/.openai'
metadata.mkdir(exist_ok=True)
(metadata / 'hosting.json').write_text((root / '.openai/hosting.json').read_text())
