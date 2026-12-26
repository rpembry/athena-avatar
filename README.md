# Avatar studio

A browser-based conversation studio with a local photo library, saved outfits and scenes, conversational design proposals, a speech-driven face renderer and an optional expression-fitting worker. Two entry points have different requirements.

## Run the library preview

Use Python 3.11 or later. From the repository root run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python preview.py
```

Open the loopback URL in the terminal. Try changing the sample scenery or adding a test picture. Edit its display name, folder, type and tags, then reload. The local database stores the original bytes. Use `--data-dir` for a separate library or `--port` to specify the listening port. The preview has no paid model calls, microphone or neural renderer. Treat the local library as private and keep it off shared machines.

## Configure the conversational application

The complete interface lives in `static/`. The server binds to loopback. Keep it there. It has no user accounts or network login. The renderer requires separately licensed assets, compatible checkpoints and a GPU with a compatible PyTorch runtime. This source release includes no neural weights, private artwork, fitted likenesses, recorded speech, upstream vendor trees or deployment credentials. See [the asset contract](ASSETS.md).

1. Start with a dedicated Python 3.12 environment. Install the GPU build of PyTorch appropriate to your device, then the additional packages in `requirements-neural.txt`. Provision the asset pack described in the contract.
2. Copy `config.example.json` outside the checkout. Set `AVATAR_CONFIG` to its absolute path. Unset optional paths should be omitted. Use `work_dir` to select an external model directory. Use `weather_zip` only if you want local weather. Entering a ZIP sends that location to weather services.
3. Enable only the providers you intend to use. For OpenAI, provide `OPENAI_API_KEY` through the runtime environment or reference a separate access-restricted dotenv file through `credentials_file`. Keep credentials outside Git. Set the optional Codex executable and catalog paths for the installed CLI. A compatible local model server can be enabled through `worker_url`. Keep it on a trusted network.
4. Run `python server.py` once the dependencies and licensed assets are installed. Use a recent browser with microphone permission. Try Preview with your own configured sample before starting a paid call. If weights or media are unavailable, use the standalone library preview.

### Operation and privacy

- The original portrait, selected role and speech model drive the call. In hands-free mode the microphone stays active while the avatar speaks. Speaking interrupts outgoing playback. The client requests echo cancellation and resets mouth motion to the heard position. End call releases the microphone.
- Voice commands are checked locally. Other conversation turns can send audio, selected photo metadata, enabled memories and saved design descriptions to configured providers. Analysis of image pixels needs its own consent. The settings reset restores model routing only. Review microphone and provider choices before sharing private material.
- Ask to design a jacket, an outdoor scene or a new face. Read the proposed prompt before authorizing a single paid image with the displayed code or approval button. Image costs depend on provider usage. A generated face needs a separate approval for expression preparation. The original portrait stays active until you choose a completed look. The worker receives sensitive derived features. Use only authorized, fully clothed adult portraits of non-public subjects.
- The server keeps runtime data and receipts in ignored directories. Keep backups separately and review all staged changes before publishing. The application does not automatically download models or upgrade the worker.

See [third-party notes](THIRD_PARTY.md) before enabling the optional rendering stack.

### Compute and interruptions

The default shared worker and the optional host GPU prepare expressions and prerender idle motion. Live speech frames are rendered on the host. See [fitting and recovery](fitting/README.md). [Optional Modal setup and cost guard](MODAL.md) covers the disabled-by-default cloud route. No selection silently switches providers. Server-side input transcription is used for command recognition.

During a spoken design review, try “Wear the astronaut suit instead and keep this local.” The studio previews an existing local outfit. Say “Approve local outfit” to apply it. This correction and confirmation stay local. A superseded design can finish and enter the library without replacing your choice. Previous requests already submitted to providers may still be billed. This control applies to the outfit decision. Normal conversations continue to use the providers selected in Settings.

## License

The original application source and documentation are available under the [MIT License](LICENSE). External models, assets, services and dependencies have their own terms. See [third-party notes](THIRD_PARTY.md) before provisioning the rendering stack.
