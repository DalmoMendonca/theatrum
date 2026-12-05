# Theatrum

A local-first, noncommercial studio for illustrated performances of public-domain drama. First production: *Trifles* (Susan Glaspell, 1916). The film has not yet been generated or uploaded.

## Setup (Mac or Linux)

Install Python 3.10+ and FFmpeg with libass subtitle support (on Mac: `brew install ffmpeg`).

```sh
git clone https://github.com/DalmoMendonca/theatrum.git
cd theatrum
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m unittest discover -s tests
python theatrum.py plan
```

The plan is free. It imports the Gutenberg edition, parses speaker-labelled dialogue, records stage directions, hashes the source, and creates a shot list. Inspect `output/trifles/source.txt` and `plan.json`; no speech, image or publishing requests are made.

## Generate and render

Put **your own** OpenAI API key (separate billing from ChatGPT) and ElevenLabs API key in the local ignored `.env` file. Do not commit them. API keys must support image generation and text-to-dialogue. Check available ElevenLabs credits and OpenAI pricing before proceeding. Use an OpenAI project with a suitable budget; local request caps are counts, not a guaranteed dollar cap.

```sh
python theatrum.py produce --paid --max-images 65 --max-chars 35000 --quality medium
```

Adjust caps to the numbers printed by the plan. Request limits are persisted conservatively before each paid call. Interrupted jobs reuse existing files; failed attempts count toward limits. If the script or plan changes, use a new output folder. The generated cast and setting references are used for subsequent shots. Voices are selected from available account voices; override in THEATRUM_VOICES. The first pass is a rough cinematic assembly, not a reviewed final production. Check casting, line fidelity, continuity, pacing, timing, framing and pronunciation. The engine uses dialogue batches and timestamps, generates SRT captions, and renders a 1080p H.264 video with slow camera moves and mixed dialogue. The renderer includes title/credit slates and a low-level synthetic room-tone bed. Scene-specific sound effects, score tracks, per-shot artistic QA and actual audio transcription verification are not yet implemented. A fully automatic universal dramaturg is also not implemented; other plays require a JSON config with cast and beat sheet, plus a speaker-labelled source file.

```sh
python theatrum.py render
```

Review `output/trifles/film.mp4`, the clean master and captions. A production has no YouTube URL until upload succeeds.

## Publish

In Google Cloud Console enable YouTube Data API v3; create an OAuth Desktop app client, add your account as test user if needed, and download its JSON as `client_secrets.json` (ignored). The first upload opens Google OAuth locally. For a long video, your YouTube channel may need verification.

```sh
python theatrum.py publish --privacy unlisted
```

The uploader discloses synthetic content, saves a receipt in `output/trifles/youtube.json`, and prints the actual link. Unlisted is the safe review default; use `--privacy public` on a new publication when ready. An existing receipt prevents accidental duplicate uploads. Add the actual verified URL to `site/catalogue.json` after review.

## Screening room

[Deploy the static catalogue to Netlify](https://app.netlify.com/start/deploy?repository=https://github.com/DalmoMendonca/theatrum). No public API keys, cloud rendering, or paid backend. Netlify publishes `site/`; the worker stays local. No fake images or video placeholders are represented as completed work.

Source: [Project Gutenberg, Plays by Susan Glaspell](https://www.gutenberg.org/ebooks/10623). Original play published in 1920, public domain in the United States.

## Run in GitHub Actions (no home server or Codex required)

The [free validation workflow](https://github.com/DalmoMendonca/theatrum/actions/workflows/validate.yml) checks the parser and imports the actual play. The verified initial plan contains 149 dialogue turns, 17,575 spoken characters and 45 shots; 51 image requests including cast and set references. The generation workflow does not start automatically.

1. Add OPENAI_API_KEY and ELEVENLABS_API_KEY as [repository Actions secrets](https://github.com/DalmoMendonca/theatrum/settings/secrets/actions), not as source code. Ensure OpenAI billing is active and image model access is verified.
2. Open [Produce Trifles](https://github.com/DalmoMendonca/theatrum/actions/workflows/produce.yml), choose Run workflow, set caps and check the paid-generation authorization box. The standard runner is free for public repositories, subject to GitHub limits. Actual API costs vary by provider and reference image inputs.
3. Download the resulting production artifact from the run. Inspect the actual film before publishing; the generation workflow never publishes to YouTube on its own. If a run fails, download its checkpoint artifact and resume locally rather than paying for completed calls again.
