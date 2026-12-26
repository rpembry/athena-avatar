# Preparing a portrait for conversation

Use one clear, front-facing adult character with visible eyes and mouth. Choose a fictional character or an authorized likeness of a non-public adult. The detector checks face count, size and angle. It cannot verify identity, age or consent.

The application accepts still JPEG, PNG and WebP images up to 12 MiB and 24 megapixels, at least 256 pixels on both axes. The host detects the face and creates a local display copy without EXIF. The selected backend calibrates an 18-control rig on 821 poses, then renders a 96-frame idle gesture. Live conversation uses the host renderer after calibration. Changing a look keeps its character’s personality.

## Choosing compute

| Choice | How it runs | When unavailable |
|---|---|---|
| Worker, the default | The existing Apple MPS worker reads its private exchange. An admitted process has a 150-second limit. | The job can wait up to 24 hours. Start the monitor using [the worker guide](../ASSETS.md) if needed. |
| Host | A separate process uses this computer’s ROCm GPU and the host models for up to 300 seconds by default. It can slow a live call. | A missing runtime, device or model stops the request. No remote worker receives its packet. |
| Modal | Requires a separately configured cloud deployment and explicit per-job cost approval. The cloud provider receives reconstructible facial features. | Disabled until configured with a local budget. An availability check reads local configuration and accounting only. Remote credentials and credits remain unverified until a real request. |

The host process limit can be changed in the deployment JSON with `host_fit_timeout_seconds`. Use an integer between 16 and 3600. The worker reserves the last 15 seconds for startup and shutdown overhead. The two remote backends retain their own limits.

The studio admits one fit at a time and never changes backends automatically. A registered portrait already fitted for the same character reuses its existing profile, even if you select another backend. Choose a completed look to activate it. A new fit does not interrupt or replace the active character.

## Privacy and recovery

Control packets contain sensitive appearance features from which a face can be reconstructed. The original photo, its display name, call audio and credentials are excluded from those packets. Keep the shared worker exchange and local application data private. Host and cloud staging directories are separate from the shared worker queue. A verified result persists under `data/portraits/<id>`, including the selected backend and its receipt. Existing ready profiles work without any fitting worker.

Cancel prevents a late result from becoming active. An admitted worker may take time to stop. A cloud cancellation or failure can still incur charges. On restart the application checks already submitted jobs and completed receipts without resending a portrait. Interrupted work needs explicit retry approval. A retry preserves the profile ID and uses a fresh job directory. No previous cloud consent is reused.

## Local API

- `GET /profiles` returns profiles, the shared worker heartbeat, the default backend and availability details. `GET /profiles/<id>` returns the current status. A ready profile also includes display URLs, screen geometry and measured fit duration.
- `POST /profiles?name=...&photo_id=...&character=avatar&backend=worker` accepts the exact registered photo bytes. Omit `character` for an independent guest. Omitting `photo_id` permits a standalone upload. Use backend IDs `worker`, `host` or `modal`.
- `POST /profiles/<id>/cancel` cancels a pending fit. `POST /profiles/<id>/retry` accepts an optional backend override. The prior backend remains selected by default. The server retrieves a registered original locally. A standalone retry must supply the same uploaded bytes again.
- Initial and retry requests require `X-Avatar-Consent: yes`. A paid cloud fit additionally needs `X-Modal-Consent: yes` and `X-Modal-Budget-USD` equal to the exact `budget_usd` string shown during approval. All writes require the application origin.

Only validated fits are served to the renderer. The receipt names the actual accelerator, records the input fingerprint and duration, and supplies digests for the deformation field, decoder normalization and idle frames. The geometry uses Canvas 2D matrix order for the 512-pixel face tile. Each idle frame is a little-endian 32-bit byte count followed by one 512-pixel square JPEG.
