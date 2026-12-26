# Fieldnotes · Local documentary studio

Produce a narrated MP4 from a topic or your own text. The default workflow searches English Wikipedia, asks Ollama for a cited outline and individual chapters, narrates in English with Atlas using Qwen3-TTS, and renders the video with FFmpeg. Use **Read source in order** to narrate existing material verbatim. Each job also produces subtitles, two thumbnail options, a description, suggested titles, tags, chapter times and an asset ledger.

The studio runs on your computer. There are no paid AI APIs or subscriptions. Internet access is used for initial installation, optional online research and explicitly requested YouTube uploads. Wikipedia receives the search terms. For private projects, use local text files.

## Windows quick start

Use 64-bit Windows with Python 3.12 x64 and its launcher, a full FFmpeg build including ffprobe and libx264, and a current Ollama installation. A CPU is sufficient for the included demo. Allow several GB for model files plus space for intermediates and output. From PowerShell, install missing prerequisites with Windows Package Manager.

```powershell
winget install --id Python.Python.3.12 -e
winget install --id Gyan.FFmpeg -e
winget install --id Ollama.Ollama -e
```

1. Download and extract the GitHub repository or clone it. A short path such as `C:\Fieldnotes` helps with Windows path limits.
2. Open Ollama. In a fresh session double-click **setup.cmd**. It creates a virtual environment, installs Python dependencies, checks FFmpeg, fetches the default voice with SHA-256 verification and downloads a local Qwen model. The browser opens when setup succeeds.
3. Choose **Load example** and **Create video** for the two-minute Moon film. To make your own production, enter a topic, duration of 1–90 minutes, style, narrator, visual treatment, resolution and automation preference. Use **Review script** to inspect sources and edit the script before synthesis.
4. Leave the terminal open. The job page updates automatically and provides the MP4, SRT, metadata and thumbnail downloads. Each subsequent session starts with **start.cmd**. Use Ctrl+C in the console to stop the server.

The site listens on the local machine at port 8765. It supports one active render at a time in the web queue. Job files persist across restarts. If you interrupt a job, reopen the studio and choose **Resume or retry**.

### Run just the demo or use your own script

With Python and FFmpeg installed, the following works independently of Ollama. The first run downloads the Atlas speech model from Hugging Face. Later runs with local sources and cached voices work offline.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m studio doctor
.\.venv\Scripts\python.exe -m studio demo
```

On Linux use `python3 -m venv .venv` and substitute `.venv/bin/python` for the Windows executable. Run all commands in the repository root. The equivalent to setup after Python dependencies are installed is `python -m studio setup`. Start the app with `python -m studio ui`.

### Narration with Atlas

New jobs and the Moon demo default to **Atlas**. [Listen to the narration preview](studio/static/atlas.mp3) or use the player on the studio home page. After updating an existing Windows checkout, run **setup.cmd** once to install the new Python dependencies and speech model. Saved jobs retain their own narrator and timings.

The [original Atlas audition](studio/atlas.wav) is a synthetic voice created with Qwen3-TTS VoiceDesign. Each job encodes that same take and its transcript once, then uses Qwen3-TTS Base to speak new lines locally. A light filter reduces airy high-frequency noise, especially during quiet passages. It preserves the timing of each take. Delivery varies slightly across generations. Speech is cached at 24 kHz per scene, so retrying a render reuses the same takes.

- Allow about 4.5 GB for the speech model in `models/`, plus PyTorch, the separate Ollama model and output files. The installer pins the model revision and verifies both weight files. No account or API key is required.
- CPU synthesis can take several minutes per short scene. Try a short job before starting an hour-long production. With CUDA-enabled PyTorch and at least 6 GiB free on the first CUDA device, the studio selects GPU synthesis automatically. For other systems it uses the CPU. The optional FlashAttention and SoX command-line tools are unnecessary for this workflow.
- For lightweight CPU runs choose `ljspeech` or `lessac` in Narrator, or set `voice` in `config.toml` before setup. Those Piper voices use 22.05 kHz and download from sherpa-onnx. If switching back to Piper, the previous script budget was 175 words per minute.

For a Windows NVIDIA system supported by the [PyTorch 2.6 CUDA 12.4 build](https://pytorch.org/get-started/previous-versions/#v260), close the studio and run the following from the project folder after setup. The check should report `True` before restarting. A CPU-only installation still works.

```powershell
.\.venv\Scripts\python.exe -m pip install torch==2.6.0+cu124 torchaudio==2.6.0+cu124 --index-url https://download.pytorch.org/whl/cu124
.\.venv\Scripts\python.exe -c "import torch; print(torch.cuda.is_available())"
```

### Command line

Examples below assume the virtual environment is activated. Replace JOB with the printed job directory name.

```powershell
python -m studio make "How tides shape a coastline" --minutes 10 --review
python -m studio resume JOB --approve
python -m studio make "Historical astronomy" --source sources/astronomy --writer extract --minutes 30
python -m studio make "Life in a kelp forest" --minutes 60 --style "Quiet natural history" --resolution 1920x1080
python -m studio make "How mountain ranges form" --minutes 90 --source sources/geology --voice lessac
python -m studio resume JOB
python -m studio resume JOB --from-stage assets
python -m unittest discover -s tests -v
```

## Models and hardware

Edit [config.toml](config.toml) for new projects. Each job snapshots these settings in `jobs/JOB/config.json`. The doctor checks FFmpeg, ffprobe, filters, memory, disk space and NVIDIA memory when nvidia-smi is available. Automatic selection uses these estimates.

| Available resources | Ollama tag |
| --- | --- |
| At least 7 GiB free NVIDIA memory or 14 GiB available RAM | qwen2.5:7b |
| At least 5 GiB available RAM | qwen2.5:1.5b |
| Smaller machines | qwen2.5:0.5b |

When creating a job the studio can reuse a smaller installed variant. Ollama manages CPU and GPU placement. These rules estimate capacity. Small models can struggle with long outlines and citation accuracy. Set `model` to a local Ollama tag with structured output support to override the choice. Reload the model with `ollama pull TAG` if it is missing. A GPU is optional for narration, graphic cards and encoding.

The studio targets 155 words per minute by default. Adjust `wpm` for your material or narrator. An hour at the default calls for about 9,300 words. Ninety minutes calls for about 13,950. It measures each WAV, uses a cumulative frame clock to avoid rounding drift, and applies pitch-preserving tempo correction in the range 0.75–1.30. Automatic Ollama jobs can rewrite once using a calibrated word budget. Review jobs and verbatim scripts report a suggested adjustment when speech falls outside that range.

## Sources and visual assets

- Put UTF-8 text under `sources/` and reload the page. Select a file or a directory of text files. Files within a directory are read in filename order. An optional neighboring `name.txt.json` can specify `title`, `source` and `license` for credits. A line beginning with `# ` introduces a chapter. See [the Moon example](examples/moon.txt). Verbatim mode follows source order up to the target length. Supply enough material to avoid a short script. The style field shapes Ollama writing and image prompts.
- Wikipedia research records revision links. The writer limits each chapter to a bounded group of passages and receives the outline and previous ending. Each script passage carries evidence IDs from `research.json`. The studio rejects missing references, unknown IDs, unsupported digits and passages with no shared terms. These checks can miss false claims, quotation issues and contradictions. Review factual work against the originals. Keep author credits, changes, links and applicable share-alike terms when adapting Wikipedia. [Wikimedia reuse terms](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use)
- Place licensed stock footage, public-domain images and your own visuals under `library/`. Supported formats are MP4, MOV, MKV, WebM, JPG, PNG and WebP. Include a sidecar with the full filename and an added `.json` extension. The studio skips uncredited files. Verify the rights yourself. For `coast.mp4`, save `coast.mp4.json` using your actual source, creator, license and tags.

```json
{
  "source": "Original footage by the channel owner",
  "license": "Owned by the channel",
  "tags": ["coast", "coastline", "ocean", "waves"]
}
```

The selector scores tags against the topic, chapter and scene, avoids adjacent reuse and caps each asset at two uses. FFmpeg crops clips to fill the frame, loops short clips and discards their audio. **Editorial** and **Print** use locally drawn title cards for unmatched scenes. These are stylized illustrations with recurring layouts. Provide topic-specific assets when accurate depictions matter.

For local AI images, run AUTOMATIC1111 Stable Diffusion WebUI with `--api` on loopback port 7860, load a checkpoint compatible with your hardware and select **Diffusion**. The studio sends unmatched scene prompts to the local txt2img endpoint and caches generated images and sidecars. Check the checkpoint license before release. This optional server and its weights are installed separately. [WebUI API](https://github.com/AUTOMATIC1111/stable-diffusion-webui/wiki/API)

## Workflow and recovery

| Stage | Responsibility and outputs |
| --- | --- |
| research | Text or English Wikipedia → source records and numbered evidence in research.json |
| script | Ollama outline and per-chapter files or verbatim reading → script.json |
| storyboard | Passages → short scenes, prompts, cuts, fades and camera movements |
| narration | Atlas via Qwen3-TTS or Piper via sherpa-onnx → cached WAVs and measured timings in narration.json |
| assets | Library matching, generated graphics or local diffusion → assets.json |
| render | H.264 scene files, AAC speech normalized toward −16 LUFS, embedded English timed text and subtitles.srt → final.mp4 |
| quality | Input checks, FFprobe stream and timing checks, full decode, black and silence detection → quality.json |
| metadata | Suggested titles, description, source credits, chapter times and tags → metadata.json and two JPEGs |

The modules live under [studio](studio). Python coordinates the work through [workflow.py](studio/workflow.py). Each stage accepts the job configuration and earlier outputs. Replace a provider by keeping its output fields compatible with the next stage. Checkpoint JSON is written atomically. The per-job lock prevents overlapping runs and uploads. A job records progress in `state.json` and time-stamped operations in `execution.log`.

The renderer handles one scene at a time and streams concatenation from disk. Temporary PCM audio, per-scene files, graphics and the final video can require multiple times the size of the export. Keep these files for fast recovery. Subtitle cues use measured scene boundaries and proportional timing within each scene. Quality checks flag truncated audio, duplicate scene narration, reused identical media, gaps, unexpected black intervals, silence of at least three seconds, missing subtitles and duration errors. They cannot judge aesthetics or word-level lip sync.

**Resume** reuses completed stages, chapter files, speech and valid encoded segments. **Restart point** or `--from-stage` invalidates that stage and all later steps. Explicitly restarting render rebuilds scene files. If you edit `script.json` after approval, restart at storyboard. For new source material restart at research. To adjust a running project's settings, stop the job first, update its config snapshot and restart the earliest affected stage.

## YouTube upload

Uploading requires a separate CLI command. The default visibility is private. Every public request requires the explicit approval flag. No Google account is needed to render.

1. In your Google Cloud project enable YouTube Data API v3, configure OAuth consent, and create a **Desktop app** OAuth client. Add your account as a test user if required. [Google setup](https://developers.google.com/youtube/v3/guides/auth/installed-apps)
2. Store the downloaded client file outside the repository at `%USERPROFILE%\youtube-client.json`, or set `YOUTUBE_CLIENT_FILE` to its full path. Protect it with your user account permissions. OAuth tokens are kept in the OS credential store. The uploader accepts Windows Credential Manager, macOS Keychain and Linux Secret Service.
3. Review `metadata.json`. The first title, description and tags are sent. Review licensing, audience settings, synthetic content disclosure and thumbnail choice in YouTube Studio. The uploader sends the MP4 only. The separate SRT and thumbnails are available for manual use.
4. Run one upload command for the completed job and authorize the channel in the browser.

```powershell
python -m studio upload JOB
python -m studio upload JOB --visibility unlisted
python -m studio upload JOB --visibility public --approve-public
```

These commands are alternatives. A successful upload writes `upload.json`. Interrupted uploads leave `uploading.json` to prevent duplicate publication. Check YouTube Studio before clearing an uncertain marker. Uploads use resumable chunks and retry transient errors within the process. A fresh upload after interruption begins from the start. Google enforces quota and may restrict unverified projects to private uploads. [YouTube videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert)

## Components and licenses

- Ollama is MIT licensed. The selected Qwen2.5 0.5B, 1.5B and 7B instruct models use Apache 2.0. Check the model card when swapping weights. [Ollama](https://github.com/ollama/ollama) · [Qwen2.5](https://github.com/QwenLM/Qwen2.5)
- [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS), the [Base checkpoint](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base) and the [VoiceDesign checkpoint](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign) use Apache 2.0. Only Base is needed at runtime.
- sherpa-onnx is Apache 2.0. Piper voices and bundled phonemizer data have separate terms. The LJSpeech model card identifies a public-domain training dataset. Lessac links to separate dataset terms. Review each downloaded `models/*/MODEL_CARD` and applicable distribution terms before commercial use. [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) · [voice releases](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models)
- FFmpeg licensing depends on build options. Builds with libx264 require GPL support. The application invokes locally installed executables. [FFmpeg license](https://ffmpeg.org/legal.html)
- Optional AUTOMATIC1111 is AGPL-3.0. The Google API Python client is Apache 2.0. [WebUI](https://github.com/AUTOMATIC1111/stable-diffusion-webui) · [Google client](https://github.com/googleapis/google-api-python-client)

Keep private files outside Git. The repository ignores model weights, working directories, JSON credentials, tokens and virtual environments. Check staged files before committing.

## Verification

Atlas was tested locally on a Linux CPU with two new passages. One was rendered as an eight-second 1280 × 720 MP4 at 60 fps. All 480 frames, the audio and the subtitles passed validation. Long-form Atlas synthesis and CUDA performance have not been tested.

The development run used Debian x64, Python 3.12, four CPU cores of quota and FFmpeg 7.1. The MP4s below used Piper and passed full decoding, timing, silence, scene and subtitle checks.

| Duration | Resolution | Frames per second | Scenes | Input |
| --- | --- | --- | --- | --- |
| 2 minutes | 1280 × 720 | 24 | 11 | Included Moon script |
| 10 minutes | 640 × 360 | 6 | 56 | Historical astronomy text |
| 30 minutes | 640 × 360 | 6 | 161 | Historical astronomy text |
| 60 minutes | 640 × 360 | 6 | 327 | Historical astronomy text |

The long tests used a reduced frame rate and shared cached speech segments. The source was a historical work and includes outdated descriptions of astronomy. Treat the long outputs as engineering fixtures. [J. Arthur Thomson, The Outline of Science, Volume 1](https://www.gutenberg.org/ebooks/20417)

The 90-minute test exercises text planning only. Windows x64 wheel resolution was checked on Linux. Windows execution and live integrations with Ollama, Wikipedia, Stable Diffusion and YouTube remain to be verified. The automated tests simulate external services and use real FFmpeg for clip rendering.
