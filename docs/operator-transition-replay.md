# Operator transition replay

The four-minute film and the dashboard’s **Watch the operator transition** player tell the same story from the same scene manifest: a pinned GitOps application moving from one node to three on November 12–13, 2026, and an LVMS writer and independent readback doing so in a separate run on November 16–17. Visuals are reconstructed and time-compressed. The dashboard player is captioned and text-only; the MP4 has locally synthesized narration, burned-in captions, separate SRT and a transcript.

- GitOps: the original convergence check passed in 1,374.576569 seconds against the 1,800-second deadline. The full HTTP observation includes 159 failures and no missed samples. It does not grade availability. The harness interventions are disclosed.
- LVMS: the 10,554 independently verified records include 30 setup records in addition to the 10,524 acknowledged observations; the observer recorded 276 transport failures. In a later continuation after parking and resuming the same cluster, two separate added-node volumes each have a 30-record independent readback. The accepted 5,409.407-second leading resource gap remains unknown coverage; LVMS timing is not graded. Later Window15–18 cleanup receipts are not part of this replay.
- The existing **Engineering demo** remains available and unchanged. Its November 19 read-only shared-harness verdict and synthetic scenarios are separate from the transition replay. Neither replay runs the lab or grants access.

## Reproduce

Dashboard playback requires only the sanitized `dashboard/operator-lab/dist/transition-replay/` text assets. To regenerate the manifest, an evidence owner can run this offline from the repository root. The exporter requires every pinned receipt byte-for-byte, checks chronology and joins, and refuses to overwrite its output. The evidence root is private and must not be uploaded.

```sh
python3 lab/operator_transition_replay.py --evidence-root "$PRIVATE_RECEIPTS" --output /tmp/new-scenes.json
cmp /tmp/new-scenes.json dashboard/operator-lab/dist/transition-replay/scenes.json
```

Render the film on macOS with the installed Samantha voice, `rsvg-convert`, `ffprobe` and `ffmpeg` with libass and H.264 support. Use a new output directory:

```sh
python3 lab/render_operator_transition.py \
  --manifest dashboard/operator-lab/dist/transition-replay/scenes.json \
  --output /tmp/operator-transition-video
```

The transcript cites sanitized receipt IDs and SHA-256 hashes; the private receipt contents and video binary are not in the Site source bundle. The MP4 output is not expected to be byte-identical across encoder and speech stack versions.

## Review prompts

1. Could you tell the difference between a node boot, topology confirmation, and qualified convergence?
2. Did the traffic and storage views distinguish continuity of revision/data from uninterrupted availability?
3. Which missing observation would most improve confidence for your use case?
