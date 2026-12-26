# Optional GPU calibration on Modal

**Off by default. Offline tests only.** The adapter runs one portrait calibration on a private, deployed [Modal Function](https://modal.com/docs/guide/trigger-deployed-functions). The browser still renders a prepared face locally. Choosing a compute backend does not select a conversation, voice, photo analysis or image generation model. The library preview does not require Modal.

A new job sends **sensitive facial features and motion controls** plus their checksum. These can reveal the person's appearance. The original photograph, its filename, library notes and user credentials are excluded. Results include calibrated arrays and idle face frames. Only use a portrait you are authorized to animate and transfer. Temporary-file removal in the worker does not guarantee immediate removal of provider-held inputs, outputs or logs.

## Decide on a budget before connecting

The adapter uses GPU **Function compute**. Modal's [per-token Model APIs](https://modal.com/docs/guide/model-api-pricing) are billed separately and do not accept the credits included with a plan. This function does not call them. Check your own balance and credit terms in the dashboard. The application cannot see or verify your balance.

At the [published Function rates](https://modal.com/pricing) used for this estimate, a single job has the following costs in USD.

| Resource | Quantity | Per second |
| --- | ---: | ---: |
| L4 GPU | 1 | $0.00020600 |
| Physical CPU cores | 4 | $0.00005240 |
| Memory | 16 GiB | $0.00003552 |
| Combined | | $0.00029392 |

A 180-second execution costs about **$0.0529** at those rates. Allowing 60 more seconds for startup and 2 seconds for scale-down gives about **$0.0711**. Up to 160 MiB of result data would add about **$0.0063** at $0.04/GiB if all of it were billed as egress. Image builds, persistent storage, unrelated workloads and other provider costs are excluded. Verify current rates before enabling.

**Two separate controls apply.**

1. In Modal's Usage & Billing settings, review the [workspace budget and spend limit](https://modal.com/docs/guide/budgets). The budget caps usage before applicable credits. The spend limit covers net charges after credits. If you require zero out-of-pocket spend, verify a zero spend limit is active before connecting. These controls apply to the whole workspace.
2. The application requires a separate lifetime budget and reserves **$0.10 per job** before submission. A $0.10 budget permits one attempt. A transaction in `data/compute-modal.sqlite3` checks the cumulative amount and unique job ID together. Every attempt keeps its full reservation, even on failure, timeout, crash or cancellation. This is a local admission limit, not an invoice or a hard limit on provider charges. [Preemptions](https://modal.com/docs/guide/preemption) can cause provider-side restarts, and [timeouts](https://modal.com/docs/guide/timeouts) may overrun.

Preserve this ledger with the private runtime data through upgrades. Deleting or replacing it, or using a second independent installation, loses or splits the local spending record. There is no monthly reset. Reconcile usage with the provider before raising the lifetime limit. Changing the provider settings or resetting conversation models does not clear reservations.

## Owner setup

These steps require separate authorization for provider access, deployment, model provisioning and any charge. Skip them to keep local operation. Use a private workspace and a dedicated environment. Do not publish a web endpoint.

1. In the application's dedicated Python environment and a separate deployment environment, install a reviewed release with `python -m pip install 'modal>=1.7,<2'`. Use the same supported release for both. Version 1.7 introduced the [non-pickle serialization option](https://modal.com/docs/sdk/py/releases). Set `MODAL_ALLOW_PICKLE=0` **before starting the client process**. The Function also specifies `allow_pickle=False`. See [Restricted Functions](https://modal.com/docs/guide/restricted-access).
2. For an interactive owner workstation use [`modal setup`](https://modal.com/docs/guide/getting-started) and finish authentication in a private browser. Keep the SDK profile outside the checkout and restrict its file permissions to the owner. Verify the intended workspace privately with `modal token info`. For an unattended client, where supported, use a dedicated [service user](https://modal.com/docs/guide/service-users) granted only the needed environment access. Inject `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` through the service's protected secret store. Never put either value in JSON, source, command arguments, screenshots, logs or a repository. The SDK manages authentication.
3. Prepare a reviewed private CUDA image containing the matching `fitting` package with `__init__.py`, `avatar_worker.py`, `avatar_volume.py` and `contract.py`, plus CUDA PyTorch, ONNX, NumPy and Pillow. Ensure the package is importable in the image. Provision a dedicated private Volume with the licensed, checksum-matching `warp_network.onnx` and `decoder.onnx` at its root. See [the asset requirements](ASSETS.md). The Function mounts that Volume read-only at `/opt/portrait-models`. No runtime download is performed.
4. In a clean, private deployment process, set `AVATAR_MODAL_APP`, `AVATAR_MODAL_FUNCTION`, `AVATAR_MODAL_IMAGE_ID`, `AVATAR_MODAL_VOLUME` and `MODAL_ENVIRONMENT` to your own reviewed identifiers. Set `AVATAR_MODAL_ENABLED=1` only for that deployment process. Verify the dedicated target has no unrelated deployment with that name. When authorized, run `modal deploy --env "$MODAL_ENVIRONMENT" modal_function.py` from the source root. Record the numeric version from [Deployment History](https://modal.com/docs/guide/managing-deployments). Review the exact deployed code and resource limits before pinning it. Keep these deployment-only variables out of the serving process.
5. Set `AVATAR_CONFIG` to an absolute path outside the checkout. Use a private directory with mode 0700 and a JSON file with mode 0600. Add these fields to that file. Values below are inert placeholders.

```json
{
  "modal_enabled": false,
  "modal_app": "",
  "modal_function": "",
  "modal_environment": "",
  "modal_version": 0,
  "modal_budget_usd": "0.00"
}
```

Use the deployed app, Function and environment names and a positive integer [version pin](https://modal.com/docs/sdk/py/latest/Function#from_name). Use names composed of letters, digits, hyphens and underscores, up to 64 characters. Set the approved budget as a string with two decimal places. Only after reviewing the destination, license, provider controls and costs, change `modal_enabled` to `true` and restart the local application. The deployment switch and the client switch are independent.

## Verify and operate

The selector checks configuration, SDK version, serialization mode and available local budget **without contacting Modal**. Local readiness does not verify credentials, the deployment, available GPU capacity or credits. A missing dependency or exhausted budget blocks a new job. There is no silent fallback.

### First cloud job acceptance check

This check needs separate, explicit approval. Stop if any prerequisite is unknown.

1. **Verify three figures independently** in the intended workspace before submission. Record the current unexpired credits applicable to Function compute, the remaining gross workspace usage allowance before credits, and the net out-of-pocket spend limit after credits. A credit balance alone cannot confirm either limit. Check whether storage or network usage could still be billed. If no cash spending is approved, verify that the net spend limit is zero.
2. **Limit the test to one synthetic portrait and one worker.** Use a new, non-identifying synthetic adult subject. Confirm a single L4, one container maximum, zero warm minimum, zero buffered containers, a 60-second startup timeout, 180-second execution timeout and 255-second client deadline. Set the local budget to permit exactly one additional $0.10 reservation. Disable automatic retries and fallback. If a provider interruption causes a restart, flag it for review and do not submit again.
3. **Approve one transfer.** Review the destination and budget. The request requires both `X-Modal-Consent: yes` and `X-Modal-Budget-USD: 0.10`. Approval is not saved for reuse. The adapter uses [`Function.from_name` and `spawn.aio`](https://modal.com/docs/guide/trigger-deployed-functions). It validates the returned receipt, byte counts and digests. The profile manager validates the fit before accepting it into its durable local cache.
4. **Record cold and warm timings separately.** In a private log, note the cold submission-to-ready duration and available queue, startup, GPU and transfer timings. Restart the application, reopen the same prepared face, time the warm local cache load and verify there was no second submission or reservation. A single-use container does not produce a warm GPU measurement. Record that metric as unavailable unless a separate experiment is approved.
5. **Reconcile the bill.** Once provider usage posts, record actual gross billed compute, any ancillary charges, credits applied and net out-of-pocket cost next to the local $0.10 reservation. Keep the result marked pending if provider figures have not posted. Record whether the cache and cost checks passed before considering additional work. Keep portraits, controls, credentials and private identifiers out of published records.

The Function uses one L4, one container at a time, zero warm containers and zero configured retries. Cancellation attempts to [stop that Function call](https://modal.com/docs/sdk/py/latest/FunctionCall#cancel). A lost connection can leave remote work running. Check the dashboard before authorizing a fresh attempt. To disable new jobs, set `modal_enabled` to `false` and restart. Review any in-flight calls separately. No real account, paid job, GPU execution or portrait transfer has been verified by the offline tests.
