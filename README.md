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

The complete interface lives in `static/`. The full server accepts requests only from a separately configured [authenticated gateway](GATEWAY.md) over a private Unix socket. Use the standalone preview above if you have no gateway. The renderer requires separately licensed assets, compatible checkpoints and a GPU with a compatible PyTorch runtime. This source release includes no neural weights, private artwork, fitted likenesses, recorded speech, upstream vendor trees or deployment credentials. See [the asset contract](ASSETS.md).

1. Start with a dedicated Python 3.12 environment. Install the GPU build of PyTorch appropriate to your device, then the additional packages in `requirements-neural.txt`. Provision the asset pack described in the contract.
2. Copy `config.example.json` outside the checkout. Set `AVATAR_CONFIG` to its absolute path. Unset optional paths should be omitted. Use `work_dir` to select an external model directory. Use `weather_zip` only if you want local weather. Entering a ZIP sends that location to weather services.
3. Enable only the providers you intend to use. For OpenAI, provide `OPENAI_API_KEY` through the runtime environment or reference a separate access-restricted dotenv file through `credentials_file`. Keep credentials outside Git. Set the optional Codex executable and catalog paths for the installed CLI. A compatible local model server can be enabled through `worker_url`. Keep it on a trusted network.
4. Set up the [gateway and private grants](GATEWAY.md), install the dependencies and licensed assets, then run `python server.py`. Open the authenticated gateway URL. Use a recent browser with microphone permission. Try Preview with your own configured sample before starting a paid call. If weights or media are unavailable, use the standalone library preview.

### Operation and privacy

- The original portrait, selected role and speech model drive the call. In hands-free mode the microphone stays active while the avatar speaks. Speaking interrupts outgoing playback. The client requests echo cancellation and resets mouth motion to the heard position. End call releases the microphone.
- Voice commands are checked locally. Other conversation turns can send audio, selected photo metadata, enabled memories and saved design descriptions to configured providers. Analysis of image pixels needs its own consent. The settings reset restores model routing only. Review microphone and provider choices before sharing private material.
- Ask to design a jacket, an outdoor scene or a new face. Review the readback before authorizing one paid image. Image costs depend on provider usage. A generated face needs a separate approval for expression preparation. The original portrait stays active until you choose a completed look. The worker receives sensitive derived features. Use only authorized, fully clothed adult portraits of non-public subjects.
- The server keeps runtime data and receipts in ignored directories. Keep backups separately and review all staged changes before publishing. The application does not automatically download models or upgrade the worker.

See [third-party notes](THIRD_PARTY.md) before enabling the optional rendering stack.

### Compute and interruptions

The default shared worker and the optional host GPU prepare expressions and prerender idle motion. Live speech frames are rendered on the host. See [fitting and recovery](fitting/README.md). [Optional Modal setup and cost guard](MODAL.md) covers the disabled-by-default cloud route. No selection silently switches providers. Server-side input transcription is used for command recognition.

A superseded design can finish and enter the library without replacing your choice. Previous requests already submitted to providers may still be billed. This control applies to the outfit decision. Normal conversations continue to use the providers selected in Settings.

## License

The original application source and documentation are available under the [MIT License](LICENSE). External models, assets, services and dependencies have their own terms. See [third-party notes](THIRD_PARTY.md) before provisioning the rendering stack.

## One or two speakers in a full-body photo

In the authenticated studio choose **Full body** and a private full-length photo, or open it from Photos. Confirm permission from everyone shown. Use fictional subjects or authorized, fully clothed non-public adults. Check the face boxes or place them manually. Assign a distinct name and prepared face to each speaker. Preparing a new face from an isolated crop requires another review. Try a saved outfit or fabric tint, then preview and choose **Use scene**. **Exit scene** returns to the regular studio. The source photograph stays intact. Unsaved drafts and their consent belong to the current page.

Preview replays the same configured recording and alternates speakers. Custom speakers start with the voices set in Settings, initially Cedar and Marin. You can change each voice in the editor. Address a speaker by name to select them. Otherwise the studio favors switching, with at most two consecutive unaddressed turns per speaker. Only one speaker replies per user turn. The other face uses idle motion. The player sets a bounded gain per live utterance in two-speaker scenes to reduce loudness changes. Live provider calls can incur charges. **Reset Models** restores the two default voices in Settings. Saved avatars and couples keep their voices.

Bodies and surroundings are still photographs. The composition places animated face tiles and optional clothing over them. Face angles, clothing edges and overlapping people can affect the result. See [full-body asset requirements](ASSETS.md#full-body-scenes).

## My avatars

Each authenticated account has a private collection. Use **My avatars** to create a character from the main avatar. Pick a distinct name, a ready appearance, a voice, a personality and permissions. Starting a character copies the basic choices from the main avatar and starts with a fresh personality prompt. Its record has its own identifier and revision history. Archive or restore characters without erasing their earlier revisions. Neither action changes the main identity.

**Individual** keeps a separate notebook for the main avatar and each saved character. **Shared** uses another notebook for this account alone. Switching does not copy or merge existing notes. Return to the previous mode to reopen its notes. Memory can be paused for a particular character. Remember that enabled conversations can send recent notes to the configured provider. Saved artifacts remain available throughout the account. Avoid placing secrets in either memories or personality text.

Choose a saved character in either full-body slot to use that character’s name, face and voice. A custom speaker uses the slot’s voice setting. The collection size does not change the limit of two active slots or one reply at a time. A withdrawn or hidden appearance must be replaced or made available before the character can use it again. Sharing a prepared appearance does not include any character record or notes. The demo cannot access the collection.

Keep the per-account avatar database, private vault, visibility preferences and library together in backups. These files, including archived revisions, are private and excluded from the source tree.

### Recovering a two-person photograph

A single portrait fit expects one person. Choose **Use two speakers** in the portrait review or an earlier face-count error to reopen the same saved photo in the full-body editor. Local detection after approval also redirects a pair before submitting a single-face fit. Confirm permission for everyone shown, check the numbered boxes, then choose each speaker's ready avatar or prepare each crop independently. Each new crop requires separate approval. The original photo stays in your library.

### Save and share a couple

Choose **My avatars → New couple**. Name the couple, select or upload a private photo and confirm permission. Check both face positions. Assign each person a saved avatar or choose a prepared face, name and voice. **Save couple** keeps the photo reference, permission, face positions, outfits and speaker choices in your account. Reopen the couple with **Use** or **Edit**. A saved avatar keeps its own voice. Custom speakers keep the voice selected for this couple. Preview uses the same configured recording for both speakers. Hearing different live voices requires a live call on an eligible account.

**Share** sends one permanent private copy of a saved avatar or couple to an existing account. Enter the recipient’s exact sign-in email, check permissions and choose **Share a copy**. No email or invitation is sent. The recipient can keep, edit and share the copy independently. A copy includes names, voice selections, face images and animation features. Couples also include the entire photo, selected outfit images and placement details. Only use media cleared for redistribution. Items from the global catalog cannot be copied this way. Personality text, journals, chat history, original upload metadata and account permissions stay private. Sharing never grants sign-in or paid access. The recipient can refresh **My avatars** to see the copy.

### Switch avatars and dress one speaker

Use **On screen** below the video to switch between saved avatars, couples and prepared faces. Finish the current turn and end an active call before switching. The loading indicator names the selection while it opens. A prepared face changes the main avatar's appearance. Choose a saved avatar to load its own voice and personality.

For a couple, name the person who should wear the item. Try “Put a plain black tee on Alex” or “Give Alex a green linen shirt.” If the intended wearer is unclear, answer the follow-up with one speaker's name. Watch the wardrobe status while the item is prepared and applied. The other speaker keeps their outfit. Say “Restore Alex's original outfit” to show the clothes in the source photo again.

The plain black tee is drawn locally and saved to the private wardrobe without an image charge. An exact saved outfit can also be reused. For a custom design, listen to the readback or review it in chat. Say or type “yes” to authorize one paid image, “no” to cancel, or “make it blue instead” to review a revision. A correction does not order the old version. Say “keep it local” with a wardrobe request to limit the choice to available local options. Voice and conversation services can still incur charges.

For a new garment in a full-body scene or on a custom avatar, image generation receives a clothing description. Keep private details out of it. The studio fits the garment locally without sending the photo to the image generator. The main template can still use its configured fictional wardrobe reference. The result is an overlay. Pose, perspective, hair and overlapping arms can affect the fit. If the generated garment is clipped or cannot be isolated, the current outfit stays in place. Check usage before trying again because the provider may have billed the image.
