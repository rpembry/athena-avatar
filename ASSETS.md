# Neural asset contract

Use a separate runtime checkout and provide your own compatible, authorized material. All binary inputs and generated state are outside the source distribution.

| Directory | Required material |
|---|---|
| `static/` | Aligned 16∶9 webcam template `back.jpg`, role images `everyday.png`, `strategist.png`, `pilot.png` and `cartographer.png`, scenery `library.png`, `window.png`, `space.png`, garment mask `neck.png`, accessory art `necklace.png` and `hats.png` |
| `static/gestures/` | Six sequences `0.bin` through `5.bin`. Each frame has a little-endian unsigned 32-bit byte length and a 512-pixel square JPEG. |
| `data/` | Matching `identity.npz`, `bind.npz`, `field.npy` and `normalization.npy`, 24 kHz mono signed 16-bit PCM `sample.wav`, phoneme graph `phone.onnx` with `vocab.json`, and portrait matte graph `matte.onnx` |
| `work/models/ditto_onnx/` | Compatible acoustic, motion and decoder graphs, including the matching warp and decoder versions required by the worker |
| `work/asr/` | Compatible Faster Whisper model directory for local command transcription |
| `work/motion/` | Separately provided compatible registration modules for new portrait preparation. Registration also requires a trusted matching `work/cpu.pkl`. Never load untrusted pickles. |

Use a non-identifying sample suitable for every account, including demo mode. The default sample transcript in `server.py` is “Hello. Choose a role to get started.” Captions use the normal speech pacing logic. The renderer uses fixed tensor dimensions, camera alignment and positional indices for a particular graph layout. Arbitrary images and general ONNX exports are insufficient. Review `rig.py`, `puppeteer.py`, `render3d.py`, `engine.py` and `static/world.js` before adapting a pack. Set the SHA-256 of a fictional, authorized template in `template_sha256` to enable edits to that fictional template. A private couple photo requires its own approval before transmission. See [photo editing and privacy](README.md#editing-a-saved-couple-photo).

For new portraits, use the same application revision on both ends. Configure `fitting_dir` on both systems to refer to a dedicated private exchange. The optional Apple MPS worker is manually started in a directory with the expected ONNX files and an administrator-supplied `admit.py` that checks local resource availability and executes only the fixed worker command. A busy admission check should exit nonzero and print `HOLD:`. The worker handles one job by default, or polls with `--watch`. The data contract and shape checks are in `fitting/contract.py`. Inputs and outputs can reveal a likeness. Protect them accordingly. No worker is required for the library preview.

The full backend also needs independently authorized provider access. Model catalogs, rates, installed software and inference capabilities vary. Price displays are estimates based on available receipts.

The acoustic graph uses `lmdm_v0.4_hubert.onnx` in the same graph directory. Before launching the worker, create the private exchange and its `jobs/` subdirectory with permissions limited to the participating processes. For optional local model discovery, `worker_url` points to an Ollama-compatible API base ending in `/api`, with `/tags`, `/ps`, `/show` and `/chat` available.

## Full-body scenes

A starter tile assumes the face occupies the centered rectangle at x 128, y 80, width 256 and height 352 in a 512-pixel square. Match the rectangle in `static/fullframe.js` to your licensed template pack. Prepared profiles use their own fitted coordinates.

Automatic face placement and isolated portrait crops additionally require a compatible, independently licensed `work/models/ditto_onnx/insightface_det.onnx` and its matching registration adapter in `work/motion/core/aux_models/insightface_det.py`. Neither is distributed or fetched. Without detection, position the boxes manually and choose existing prepared faces. The fabric overlay uses the installed matte model. A saved outfit reference also needs the local face detector. Full-length clothing works best with a single-person reference in the same pose. A close-up reference only previews the top. Test positioning, masks and hair boundaries with synthetic images first.
