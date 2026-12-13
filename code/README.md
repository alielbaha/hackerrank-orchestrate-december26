# Campaign allocation agent

Use Python 3.11 or newer and FFmpeg 7.1 or newer with the `showinfo` filter, PNG decoding, AAC, and `libx264`. Install Tesseract with the relevant language packs for local OCR. On Windows the agent can use Windows OCR when Tesseract is absent. FFmpeg and Tesseract can be on `PATH` or configured with absolute executable paths.

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r code/requirements.txt
export GEMINI_API_KEY=your_key
export OPENAI_API_KEY=your_other_key
python3 code/main.py
python3 code/evaluation/main.py --semantic
```

On Windows, activate the environment with `.venv\Scripts\Activate.ps1` and set `$env:GEMINI_API_KEY` and `$env:OPENAI_API_KEY` in PowerShell. The CLI also reads these two keys from the repository-root `.env`. Environment values take priority. Use `python` if your Python installation provides that executable. Start with the supplied `dataset/` beside `code/`. For a staged archive, extract the runtime files into `code/` so the commands above preserve the documented layout.

The default run reads `dataset/marketing_requests.csv` and writes `output.csv`. The evaluator reads that CSV, the same requests and source databases, and `code/evaluation/run.json` with its linked `trace.jsonl` and `usage_report.md`. It writes `code/evaluation/evaluation.md`. Use `--dataset`, `--requests`, `--output` and `--evaluation` on both entry points to reproduce a scoped development run.

| Environment variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Gemini Developer API credential for native video and audio |
| `OPENAI_API_KEY` | OpenAI API credential for GPT-6 Luna |
| `ORCHESTRATE_NATIVE_MODEL` | Bounded native evidence read, default `gemini-3-flash-preview` |
| `ORCHESTRATE_REASONING_MODEL` | Authority compiler for the optional Gemini-only comparison profile |
| `ORCHESTRATE_VERIFICATION_MODEL` | Authority and evidence review for the Gemini-only profile |
| `ORCHESTRATE_CERTIFICATION_MODEL` | Semantic review for the Gemini-only profile |
| `ORCHESTRATE_FALLBACK_MODEL` | Optional first fallback override. Default fallbacks use the other available Flash-Lite model |
| `ORCHESTRATE_WORKERS` | Concurrent case workers, default 4 |
| `ORCHESTRATE_REQUEST_SPACING` | Minimum seconds between calls per model, default 5 |
| `ORCHESTRATE_FFMPEG` | Optional path to FFmpeg |
| `ORCHESTRATE_TESSERACT` | Optional path to Tesseract |

## Evidence and decisions

The agent joins case scopes and deliveries, queries report revisions available by `as_of`, and applies current spend and capacity terms. GPT-6 Luna compiles exact excerpts of creative authority into explicit conditions. Independent Luna calls check omissions, scope, and whether the factual observations support the predicates. All Luna Responses calls use `high` reasoning effort, strict JSON schemas and stateless requests. Permission requires affirmative proof of the prerequisite. Logical evaluation preserves unknowns and conflicts through negation and alternative branches. The CLI also offers `--profile gemini` for the earlier comparison path.

The provider reads scoped catalog media paths, builds clips from cutoff-visible playback windows, and verifies source frame times. Gemini supplies native video and synchronized audio observations. Luna plans targeted frame checks and verifies original-resolution images and frames. Local OCR can corroborate exact visible words. Luna drafts creative directions only from verified evidence after deterministic allocation. Provider responses and quotas can change between runs.

Completed comparisons use the released arm and delivery links, comparable cohorts, and settled primary and secondary results. Requests for follow-up tests use the available rollout balance and documented delivery and reporting terms. The evaluator verifies the CSV, dated source records, metric arithmetic, creative proof provenance, test feasibility, and constraints. With `--semantic`, a separate Luna context reviews witness evidence without seeing the solver's conclusions. This review emits its own receipts in `evaluation/semantic_audit.jsonl`. An unresolved evidence or analysis obligation receives `REVIEW`. Contradictions with the source or a hard constraint violation receive `FAIL`.

## Artifacts

The usage report derives per-model call and token counts from the production trace and estimates cost using published list prices. Use `--rates` for a JSON map of model IDs to three USD-per-million-token rates ordered as standard input, audio input and output. Actual charges depend on the provider tier. Provider responses without usage appear in the report. [Gemini Developer API pricing](https://ai.google.dev/gemini-api/docs/pricing/) · [OpenAI API pricing](https://developers.openai.com/api/docs/pricing)

Use `python3 code/tools/stage_runtime.py submission-stage` from the checkout for a clean runtime stage. Copy the same run's `evaluation/evaluation.md`, `evaluation/usage_report.md`, `evaluation/trace.jsonl` and `evaluation/run.json` into its `evaluation/` directory. Export coding sessions after they finish and follow [the submission guide](../SUBMISSION.md) for both archive layouts. Phase studies, test fixtures and handwritten reviews are kept outside the runtime allowlist.
