# Offline v2 evidence extraction benchmark

Run the v2 link checker against frozen public manufacturer evidence. The rules arm uses `LineExtractor`. The optional local model arm only proposes candidate facts. Both arms use the same `LinkService`, including variant checks, question handling, exact evidence verification, and abstention.

## Run it

From the repository root in the normal development environment, run the provider-free sample.

```sh
python -m experiments.link_replay examples/link-replay.synthetic.json
```

For the model arm, install `mlx-vlm==0.8.5` in a separate environment on Apple Silicon. Download the public `mlx-community/Qwen3.5-4B-MLX-4bit` model at revision `32f3e8ecf65426fc3306969496342d504bfa13f3`. Pass the snapshot directory from the Hugging Face cache. The benchmark loads that directory with Hub access disabled. It needs no provider key. [Pinned model checkpoint](https://huggingface.co/mlx-community/Qwen3.5-4B-MLX-4bit/commit/32f3e8ecf65426fc3306969496342d504bfa13f3)

```sh
python -m experiments.link_replay /local/dev-corpus.json --model-snapshot /local/snapshots/32f3e8ecf65426fc3306969496342d504bfa13f3
```

## Build a corpus

Use the example's schema. Keep the entire manufacturer/product family in one split. Keep gold answers out of extractor inputs. Keep the expected quote, source and conditions separate from the snapshot and record the exact source page URL. Preserve line breaks and surrounding scope. Never rewrite a source sentence into a rule the checker already understands. The replay accepts canonical URLs using the same constraints as the app. Record cases blocked by that contract separately.

The CLI uses only the `dev` split by default. Reserve the `holdout` split until the extractor, validator, snapshots, labels, and comparison criteria are frozen. Share aggregate results and synthetic examples. Keep private context and held-out labels out of public changes.

## Interpret results

An incorrect Fit includes a Fit with missing, wrong, or incomplete expected evidence. Correct resolutions require the expected verdict, exact quote and source, and any labeled conditions. Prompts, abstentions, exact expected evidence and p50/p95 elapsed time are counted separately. Model span counters describe format checks before the shared verifier. A verbatim span can still be irrelevant.

The shared verifier recognizes a deliberately narrow statement format. Better extraction alone cannot make it accept a statement outside that format. If both arms miss the same manufacturer wording, investigate the validator and source representation before fine-tuning. Only train on separately sourced examples if the untuned model makes repeatable extraction errors that the shared verifier could otherwise resolve.

## First development run

Both arms replayed 29 hand-labeled development cases across six product families from the same private evidence excerpts. One reverse-replacement case was skipped because the manufacturer source uses a query parameter that the production URL contract rejects. Ten cases from two other families were reserved and were not run. These results describe a development replay and do not estimate production accuracy.

| Measure | Rules | Local Qwen |
| --- | ---: | ---: |
| Correct outcomes with expected evidence, where applicable | 9 | 9 |
| Correct fits or exclusions | 2 | 2 |
| Incorrect Fits | 2 | 2 |
| Abstentions | 17 | 17 |
| Follow-up prompts | 8 | 8 |
| Exact expected quote and source | 4 of 21 | 4 of 21 |
| p50 per case | 0.013 ms | 1,041 ms |
| p95 per case | 0.041 ms | 1,849 ms |

The model was loaded before the timer. Timing includes verdict and question handling, so some cases never invoked extraction. The model adapter rejected 30 of 52 proposed spans for failing its source-line check. The final decisions and mismatches were identical. Both incorrect Fits returned a quoted condition, but the result did not require the shopper to confirm an unknown or unsatisfied OS requirement first. Fix and test that condition handling before collecting training data or running the holdout.

## Development rerun after requiring confirmation

The same 29 development inputs produced 11 correct outcomes in both arms. Incorrect Fits dropped from two to zero. The unknown requirement produced a source-backed question, and the reported unmet requirement produced an abstention.

| Measure | Rules | Local Qwen |
| --- | ---: | ---: |
| Correct fits or exclusions | 2 | 2 |
| Incorrect Fits | 0 | 0 |
| Abstentions | 18 | 18 |
| Follow-up prompts | 9 | 9 |
| Exact expected quote and source | 5 of 21 | 5 of 21 |
| p50 per case | 0.011 ms | 1,037 ms |
| p95 per case | 0.039 ms | 1,779 ms |

The two arms still made identical decisions. Across 21 extraction calls, ten returned identical candidate sets. The sets shared 21 candidate occurrences, with 42 unique to the rules arm and one unique to the model arm. The model-only candidate failed the whole-statement check. The rules-only candidates did not change a verdict. These results point to the verifier's evidence format and scope limits as the next issue to investigate before starting LoRA training. The reverse-replacement case is still excluded under the same URL policy. The ten reserved cases were left unused.

## Frozen family holdout

The development report above and the one-time holdout used verifier commit `1e9d6f5230316da38960a72508b59ef98a829a69`, the pinned untuned Qwen checkpoint and MLX-VLM version listed above, and the same fixed evidence within each comparison. The holdout bundle and model digest were recorded before either arm ran. The two holdout families were excluded from development.

| Measure | Development rules | Development Qwen | Holdout rules | Holdout Qwen |
| --- | ---: | ---: | ---: | ---: |
| Cases run | 29 | 29 | 5 | 5 |
| Cases excluded before execution | 1 | 1 | 5 | 5 |
| Correct final outcomes | 7 | 7 | 0 | 0 |
| Of which correct abstentions | 5 | 5 | 0 | 0 |
| Correct pending questions | 4 | 4 | 0 | 0 |
| False Fits | 0 | 0 | 0 | 0 |
| Other errors | 18 | 18 | 5 | 5 |
| All abstentions | 18 | 18 | 5 | 5 |
| All pending questions | 9 | 9 | 0 | 0 |
| Per-case p50 | 0.011 ms | 1,037.073 ms | 0.013 ms | 1,112.933 ms |
| Per-case p95 | 0.039 ms | 1,778.694 ms | 0.140 ms | 1,136.946 ms |

Correct finals, correct questions, false Fits, and other errors sum to the number run. Correct finals include correct abstentions. Other errors include any wrong outcome or required evidence mismatch except a false Fit. The two rows of all observed abstentions and questions overlap those grading categories.

One of the two reserved families could not run because its manufacturer document requires a query parameter. The unchanged URL policy also excluded one development case. Both arms abstained on every runnable reserved case. Qwen produced 15 verbatim spans that passed its line-binding check, with no change to the verifier's verdicts. Zero false Fits on this sample reflects zero Fits. The coverage of one holdout family and five cases provides little evidence about broader compatibility. Retrieval and manufacturer discovery were outside this fixed-evidence replay.

For a private reproduction, check out the frozen commit in a separate working directory, supply snapshots in the example schema, and retain exclusions in a separate manifest. Use the same corpus file in both commands. Record per-case p50 and p95 after the model is loaded, with question handling and verification included. On five cases, p95 is the slowest observed case.

```sh
python -m experiments.link_replay /local/frozen-corpus.json --split holdout
HF_HUB_OFFLINE=1 python -m experiments.link_replay /local/frozen-corpus.json --split holdout --model-snapshot /local/snapshots/32f3e8ecf65426fc3306969496342d504bfa13f3
```

The holdout revealed no resolution advantage from local Qwen under this verifier. Keep the evidence extraction and verification limits under review before considering training.
