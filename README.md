# Fieldnotes · Local documentary studio

Produce a narrated MP4 from a topic or your own text. The default workflow searches English Wikipedia, asks Ollama for a cited outline and individual chapters, narrates in English with Supertonic 3, and renders the video with FFmpeg. Use **Read source in order** to narrate existing material verbatim. Each job also produces two thumbnail options, a description, suggested titles, tags, chapter times and an asset ledger.

The studio runs on your computer. There are no paid AI APIs or subscriptions. Internet access is used for initial installation, online research, visual scouting and explicitly requested YouTube uploads. Search providers receive the relevant names or query terms. For private projects, use local text files with **Library** and preinstalled models.

## Windows desktop preview

[Download Fieldnotes from GitHub Releases](https://github.com/eta2193/Youtube-Workflow/releases). Choose a Windows preview and download both **Fieldnotes-Setup-x64.exe** and **Fieldnotes-Setup-x64.sha256** under Assets. For updates, close the running studio and install the new version over the previous one.

In PowerShell, open the folder containing both files and run this check before installation.

```powershell
$expected = (Get-Content .\Fieldnotes-Setup-x64.sha256 -TotalCount 1).Split(' ')[0]
if ((Get-FileHash .\Fieldnotes-Setup-x64.exe -Algorithm SHA256).Hash -ne $expected) {
    throw 'Checksum mismatch. Do not run this file.'
}
Write-Host 'Installer checksum matches.'
```

Run **Fieldnotes-Setup-x64.exe** on Windows 10 or 11 x64. This preview is unsigned. Verify the file's SHA-256 against the supplied checksum before opening it. It installs under %LOCALAPPDATA%\Fieldnotes for the current user, adds desktop and Start menu shortcuts, and includes Python, Node.js, yt-dlp and the Supertonic runtime. The studio opens in your browser at http://127.0.0.1:8765. Keep the minimized Fieldnotes console open until all processing finishes.

1. Click **Set up full studio** to check FFmpeg, fetch missing video tools and models, prepare Supertonic M1, install CLIP and set up Ollama with a local writer selected for your hardware. Allow up to 10 GB for downloads, plus space for video work. Check the taskbar for Windows installer prompts. The setup page links to the official installers if Windows Package Manager is unavailable.
2. For a smaller first test choose **Set up video and voice only**. Click **Open studio**, **Load example**, then **Create video** for the two-minute Moon film. This uses the provided script. Return to **Setup & diagnostics** for full topic writing. This preview offers Supertonic M1, M3 and M5. Atlas and Piper remain available in the source installation.
3. Use **Test YouTube search** in **Setup & diagnostics** to check whether yt-dlp can retrieve metadata on your network. For a media test, enter a topic and click **Scout visuals first**. Search success alone cannot confirm download access. Check a reviewed clip via the import form.
4. For a first original essay, try two minutes at 1280×720 with **Review script**. The standard writer now follows a central question, develops it through evidence and consequences, and returns to it in the closing chapter. The sleep preset and read-in-order mode keep their own pacing.
5. Close the console to stop the server. Relaunch from the desktop. If startup fails, check %LOCALAPPDATA%\Fieldnotes\startup.log or setup.log. Individual production logs are in jobs\JOB\execution.log. Close the app before updating. Reinstalling preserves configuration and media. Windows Settings → Apps → Fieldnotes → Uninstall removes app files and keeps projects, settings, model caches and personal assets. Ollama is installed separately.

To build the installer from a clean checkout on Linux, install NSIS 3, uv and Python 3.12 with Pillow. Run python windows/build.py /tmp/fieldnotes-build with a new empty output folder. The build validates a pinned CPython NuGet archive, installs the Windows x64 wheels in windows/requirements.lock and bundles the app with its templates, examples and three voice previews. No local jobs, user assets or credentials are part of the installer. The output directory contains the installer and its SHA-256 checksum.

### Repairing a stopped writer or a missing model

In **Setup & diagnostics**, select **Repair Ollama** to check the local service and prepare the model recommended for current memory. This skips the other setup downloads. The Windows package manager may offer to install Ollama if both the service and executable are absent.

If a production already failed, open it and choose **Last checkpoint → Resume or retry**. Fieldnotes retries with the exact model saved in that job, even when the current recommendation has changed. A refused connection starts the installed Ollama server on loopback. An Ollama response identifying a missing model triggers a check of the installed models and, when necessary, a download of the requested standard Qwen variant (up to 5 GB). Fieldnotes checks it with Ollama before trying the original request again. Custom models must be prepared separately. Existing scripts and **Read source in order** need no model download.

If startup fails, check `ollama-server.log` in the Fieldnotes folder. If you see an HTTP 404 without an Ollama model error, confirm that `http://127.0.0.1:11434/api/tags` returns an Ollama model list. A different local service or incorrect port requires a separate fix.

### Maintaining Windows releases

Use [Windows preview](https://github.com/eta2193/Youtube-Workflow/actions/workflows/windows.yml) → **Run workflow** on the intended branch to test a build without publishing. A GitHub-hosted Windows runner silently installs it, checks the desktop shortcut, loads the installed launcher and setup routes, and runs the desktop regression tests. Its temporary artifact expires after seven days.

To publish a new preview, update the version in `windows/setup.nsi` and `windows/launcher.py`, commit the change to main, then push a new tag of the form `vMAJOR.MINOR.PATCH-windows-preview`. A normal push to main never publishes an installer. The tag triggers a fresh build and test. Only the release job has write access. It creates a draft, uploads both files, downloads and compares them byte for byte, then publishes the prerelease. No personal access token is required. If a network failure interrupts a draft, rerun the failed job in Actions. A published version cannot be overwritten by this workflow.

## Windows quick start from source

Use 64-bit Windows with Python 3.12 x64 and its launcher, a full FFmpeg build including ffprobe and libx264, and a current Ollama installation. A CPU is sufficient for the included demo. Allow several GB for model files plus space for intermediates and output. From PowerShell, install missing prerequisites with Windows Package Manager.

```powershell
winget install --id Python.Python.3.12 -e
winget install --id Gyan.FFmpeg -e
winget install --id Ollama.Ollama -e
```

1. Download and extract the GitHub repository or clone it. A short path such as `C:\Fieldnotes` helps with Windows path limits.
2. Open Ollama. In a fresh session double-click **setup.cmd**. It creates a virtual environment, installs Python dependencies, checks FFmpeg, fetches the default voice with SHA-256 verification and downloads a local Qwen model. Setup creates a **Fieldnotes** shortcut on your Windows desktop and opens the local studio in your default browser.
3. Choose **Load example** and **Create video** for the two-minute Moon film. To make your own production, enter a topic, duration of 1–180 minutes, style, narrator, visual treatment, resolution and automation preference. Use **Review script** to inspect sources and edit the script before synthesis.
4. Leave the terminal open. The job page updates automatically and provides the MP4, metadata and thumbnail downloads. For later sessions, double-click the **Fieldnotes** desktop shortcut or **start.cmd** in the project folder. A second launch reopens the running studio. The app saves each completed video in `jobs/JOB/final.mp4`. GitHub is used for downloads and updates. Use Ctrl+C in the console to stop the server.

The site listens on the local machine at port 8765. It supports one active render at a time in the web queue. Job files persist across restarts. If you interrupt a job, reopen the studio and choose **Resume or retry**.

### Run just the demo or use your own script

With Python and FFmpeg installed, the following works independently of Ollama. The first run downloads the selected speech model from Hugging Face. Later demo runs with local sources and cached voices work offline. The bundled demo uses Editorial illustrations. New productions default to Sourced.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m studio doctor
.\.venv\Scripts\python.exe -m studio demo
```

On Linux use `python3 -m venv .venv` and substitute `.venv/bin/python` for the Windows executable. Run all commands in the repository root. The equivalent to setup after Python dependencies are installed is `python -m studio setup`. Start the app with `python -m studio ui`.

### Sleep documentaries

Choose **Sleep documentary** under **Production preset**. Enter a topic, choose **Sourced** for online still discovery and your library, or **Library** for local visuals only. Choose **Soft ambient**, **Off** or an approved recording. Click **Create video**. The preset uses Supertonic M1, keeps the chosen resolution and frame rate, and produces a caption-free MP4. Standard jobs keep their usual voice, clip selection and sound settings.

```powershell
.venv\Scripts\python.exe -m studio make "A history of London" --preset sleep --minutes 60
.venv\Scripts\python.exe -m studio make "Life on the Thames" --preset sleep --sleep-music off --sleep-wpm 118 --visual Library --minutes 90
```

- **Writing**. The Ollama prompt calls for cited, self-contained passages, familiar details, soft sentence endings and no suspense hooks. Read-source mode keeps the supplied wording. Allow about 7,200 words per hour at 120 WPM, including pauses.
- **Voice**. Supertonic predicts speech duration for the actual script before synthesis. The default speed is 0.85× with up to 0.07 adjustment either way. Sentence and paragraph pauses start at 0.9 and 1.8 seconds and scale together by 0.8–1.15 to fit. Chapters get a slightly longer pause. The final tempo correction is limited to 3%. If timing still fails, Automatic Ollama can rewrite once. Review and verbatim jobs need a revised word budget or target duration. The production page links to `sleep-timing.json` with measured pace, correction, synthesis speed and pause multiplier.
- **Backgrounds**. The editor groups sentences by chapter, aiming for one still every 65 seconds initially and 120 seconds after the first ten minutes. Short chapters and sentence boundaries affect the actual holds. Local CLIP, when enabled, ranks stills against the sentences in each group. The renderer adjusts brightness and saturation, holds the picture steady and overlaps the previous image for four seconds at the start of the next group. Short holds use a shorter dissolve. Source audio, trailer acquisition, social searches, circles, split screens and video inserts are off. Each required moment still needs an eligible still. A coverage gap pauses the job before narration.
- **Sound**. The included stereo pad is synthesized locally with slowly changing harmonics around 108, 216 and 432 Hz. Its two-minute cycle repeats continuously across chapters. The bed fades in and out, and the mix targets −18 LUFS for speech with music 22 LU below it. Quality checks measure final integrated loudness and true peak and flag large frame-to-frame brightness changes. Listen at low volume and review source relevance before publishing.
- **Settings**. Change the `sleep_*` entries in `config.toml` for new jobs. Use `preset = "sleep"` to make it the default. Commands and the interface accept up to 180 minutes. Test your disk space and render throughput before a long 4K job. A long video with many image credits may need a shorter description before upload.

#### Optional local music

Put a recording you may edit and publish in `library/music/`, for example `quiet.wav`. Use a 16-bit PCM WAV at 44.1 or 48 kHz, mono or stereo, 30 seconds to 20 minutes. Create a neighbouring `quiet.wav.json` file. Replace the example details and set `approved` to true once verified.

```json
{
  "title": "Quiet",
  "author": "Creator name",
  "source": "Public credit or source URL",
  "license": "Your actual right to edit and publish this music",
  "approved": false
}
```

Reload the studio to select the file, or use `--sleep-music quiet.wav`. Fieldnotes records the file hash and credit at job creation. A changed file or credit stops the mix until restored. The mixer overlaps the final 12 seconds with the opening 12 seconds and loops that recording under the entire narration. Check the join with your specific music. The description includes the credit. Library and job files stay outside Git.

### Choosing a narrator

New jobs and the Moon demo use **Supertonic M1** on CPU. Try [M1](studio/static/supertonic-m1.mp3), [M3](studio/static/supertonic-m3.mp3) and [M5](studio/static/supertonic-m5.mp3) in the studio, then choose a narrator before creating the job. The CLI names are `supertonic-m1`, `supertonic-m3` and `supertonic-m5`. These are distinct synthetic voices. They share about 400 MB of pinned and checksum-verified weights. The engine generates 44.1 kHz mono speech with eight synthesis steps and two CPU threads. It caches every completed take. Run **setup.cmd** once after updating.

The [Supertonic SDK](https://pypi.org/project/supertonic/1.3.1/) is MIT licensed. The [model and voice styles](https://huggingface.co/Supertone/supertonic-3/blob/724fb5abbf5502583fb520898d45929e62f02c0b/LICENSE) use BigScience Open RAIL-M. Review the use restrictions before publishing. The weights download separately on first use.

### Narration with Atlas

Choose **Atlas** to keep the previous sound. [Listen to the narration preview](studio/static/atlas.mp3) or use the player on the studio home page. After updating an existing Windows checkout, run **setup.cmd** once to install the new Python dependencies and speech model. Saved jobs retain their own narrator and timings.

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

The standard preset targets 140 words per minute by default. Adjust `wpm` for your material or narrator. An hour at the default calls for about 8,400 words. Ninety minutes calls for about 12,600. It measures each WAV, uses a cumulative frame clock to avoid rounding drift, and applies pitch-preserving tempo correction in the range 0.75–1.30. Automatic Ollama jobs can rewrite once using a calibrated word budget. Review jobs and verbatim scripts report a suggested adjustment when speech falls outside that range.

## Finding existing footage and images

New jobs default to **60 minutes**, **3840 × 2160 at 60 fps**, **Sourced** and **Supertonic M1**. The Moon example stays at 720p. Lower frame rate clips repeat frames at the output rate, and smaller images may be upscaled. Native detail depends on the source. Existing jobs keep their previous settings. Rerun setup after updating a Windows checkout.

1. Enter the title and select **Scout visuals first** to see the available material without paying the compute cost of scripting or narration. **Create video** performs the same search using the finished script. Select **Library** to skip remote visual searches and use your own catalog.
2. Open **Review matches and permissions**. Look at the actual shots. Open **Save searchable report** for an offline HTML index of links and credits. The report itself contains no image files. The full job also records the best candidate IDs per scene in `scout.json`.
3. Eligible Commons images import automatically during production. For a restricted image, verify that you may download, edit, reuse across projects and publish it, then select it and enter the public permission or license credit. You can select multiple files with the same terms. Keep private contracts and credentials outside the studio. For a licensed local collection follow the instructions below.
4. Choose **Resume or retry**. If coverage is insufficient, the job pauses at **needs visuals**. `coverage.json` lists missing scenes and durations. The first check estimates lengths before speech synthesis. A second check uses the measured frame counts. Add cleared files and resume. Use the assets restart point to reselect media after a successful run.

```powershell
python -m studio scout "The real reason Doom made Sue Storm his wife in Battleworld"
python -m studio scout "This is why Sheldon is the way he is" --no-model
python -m studio make "Moon" --source examples/moon.txt --writer extract --minutes 1 --visual Sourced
```

### Pausing narration for original speech

For a verified non-trailer recording, choose **Import a video link or photo** and **Video excerpt**. Supply a local file or direct media link with a music-free first audio track. Enter an exact phrase from the narration, a single continuous 0.75–5 second interval and the usage basis covering both picture and speech. Confirm the music-free source and **Pause narration**. Keep **Source sound** on Auto. Watch-page imports and silent studio GIFs cannot supply this option.

The editor reserves time after the matching narration passage. It plays the reviewed picture and speech together at source speed, then resumes narration. Leave the quoted words out of the narration so they play only once. If the cue or interval changes, restart at narration. Mute all clips suppresses this feature. For trailer dialogue use the separate trailer review flow and its shorter limit.

### How the studio decides what to show

- [visuals.toml](visuals.toml) contains editable disambiguation profiles. The example profiles connect the two ages of Sheldon to different series and distinguish the Secret Wars comic from film comparisons. Cues such as school, apartment, comic or trailer influence scene ranking. The Moon profile also distinguishes incompatible phases. Put narrow triggers first. For a title without a profile, the local Ollama writer suggests up to five works or concrete search subjects from the title and excerpts. With `--no-model`, verbatim mode or unavailable Ollama, the fallback looks for named TV characters in Wikipedia introductions and otherwise searches by topic. Such lookups can miss aliases, works or exact scenes. A suggested adaptation is a search lead, never evidence of continuity or plot.
- Remote discovery uses the [TVmaze API](https://www.tvmaze.com/api) for episode stills and descriptions, Disney Movies gallery metadata and official trailer links for supported films, English Wikipedia article images for comics and fallback leads, and [Wikimedia Commons](https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia) for general subjects. Responses are cached locally for 24 hours. For general subjects, a preview searches one page of up to 36 Commons results. A storyboard can expand this to 12 pages per subject. When topic matches tie, the search favors higher resolution photos up to 4K. The service can return fewer results or be temporarily unavailable. A blocked page, missing gallery or changed provider layout can reduce coverage. TVmaze metadata attribution and share-alike terms apply separately from image rights. Article images can be small, and cover art does not establish a specific interior panel.
- Only Commons files identified as public domain, CC0 or CC BY 4.0 with appropriate metadata pass the remote automatic filter. Check the source pages before publishing. A five-second limit confers no rights. Other online material stays in review until authorized. Trailer listings identify official pages. Use the separate trailer importer described below. Approved watch pages can supply video directly when the provider makes an eligible stream available.
- [CLIP](https://huggingface.co/Xenova/clip-vit-base-patch32) runs locally via ONNX Runtime. The first Sourced run with usable files downloads about 156 MB of pinned models and tokenizer data. Library mode uses cached weights only. If unavailable, the job logs the fallback to metadata. Set `vision = false` to opt out or tune `clip_min` in config.toml. CLIP compares the narration to actual frames. Its scores are relative similarities, so inspect the result before publishing. Cached embeddings live in `.cache/vision/`.
- The editor ranks cleared assets by work, character evidence, visual similarity, narration cues and prior usage. Multiple shots can cover one narration segment. A framing effect preserves portrait images and comic pages. Credits are included in the description. Long productions may require an expanded library and editing credits to fit YouTube’s description limit.

### Finding short studio clips

Run **Scout visuals first** in Sourced mode. For example, try
`python -m studio scout "5 things you need to know before watching Avengers Secret Wars in 2027" --no-model`.
The offline profile separates both comic runs from the related films. Punctuation in titles is optional.

With `video_search` enabled, a work in `visuals.toml` can specify a `publisher` (the GIPHY byline), `match` (required lowercase identifying words) and optionally `searches` (up to four queries). The scout checks both the publisher slug and byline. This is a search filter. It cannot verify ownership, identify a particular theatrical cut or grant rights. Availability depends on public search markup. Other providers continue if that search is unavailable.

1. In **Review matches and permissions**, open the silent clip and check the action, adaptation, embedded text and rights. Use the dedicated trailer importer for trailer or teaser excerpts. Avoid reposts and clips with burned-in captions.
2. Select clips with the same usage basis together. Add a brief action description or an exact phrase under **Match this clip to narration**. Only label characters visible throughout. Keep the exact phrase empty for reuse across scripts.
3. Import after review. FFmpeg converts one pass of a landscape GIF to silent H.264, preserving the timing. Exporting at 60 fps does not recover missing frames or detail. The planner requires a specific action or subject match, character evidence or your phrase. It skips sub-second windows and reuses neither an excerpt nor another portion of the same promo in a job.
4. Reuse the local files in **Library** or **Sourced**. Review the selected times in `clips.json`. A unique reviewed cue can resolve ambiguity among works in the current plan. New restricted material still needs a rights decision.

### Downloading a clip from a watch page

On an existing Windows installation, run **setup.cmd** once after updating. It installs yt-dlp and its dependencies, including Node.js on Windows x64. No separate downloader app or account is needed.

1. **Sourced** searches YouTube metadata for configured moments, work names and film trailers. Set `video_search = false` to disable these searches independently of social discovery. A search result is a lead for review. Check that the page actually shows the scene and that you can use it.
2. Choose **Review and download clip** in the source report, or **Import a video link or photo** on the home page. Select **Video excerpt**, paste the single public video URL into **Public source permalink** and leave the local file and direct URL empty. Use **Import an official trailer** for trailers. Record the work, depicted action and usage basis.
3. Leave the times empty to let the editor choose. For a specific moment or narration cue, the local visual model scores shot windows against the description and skips weak matches. With vision disabled, give a specific cue or moment a manual interval. Resume the job and inspect **Selected video excerpts**.

The downloader accepts single HTTPS watch links on YouTube, Vimeo, X, Instagram, Reddit, Disney Video and Wikimedia Commons. Access and available formats vary. It downloads a bounded source file once for local shot detection and reuse. Only direct HTTPS video files up to 512 MiB and 15 minutes are eligible. By default it requests a video-only stream. Confirm **music-free** only after verifying the original contains no music. This allows a combined stream and the importer drops its audio. The downloader skips livestreams, protected formats and playlists. A blocked page, missing stream or unavailable provider can leave a required moment unresolved. The job report or log records the failure.

#### When YouTube is unavailable

**Sourced** searches with yt-dlp and looks for matching public YouTube uploads indexed by Internet Archive. The two searches run independently because a watch page can load while its media host is unavailable. The review report links the original upload and any matching archive record. GIF scouting and credits work as before. To disable online video searches, set `video_search = false`. Use **Library** to work entirely from existing assets.

If yt-dlp returns no search results, the optional YouTube Data API can add leads. Set the environment variable `YOUTUBE_DATA_API_KEY` before launching the app to enable it. This uses the Google project's search quota. The key is sent in a request header. Keep it out of project files and Git. Neither archive search nor archive import requires this key. The API provides metadata only.

After you review the source, verify your usage basis covers the copy and approve the import, the studio tries yt-dlp first. If that fails for a YouTube URL, it checks the archive identifier and recorded original URL against the exact video ID. An ID match cannot establish authorship or permission. Check the actual image, edition and uploader.

- **Ordinary footage** can use a marked interval of 0.75–5 seconds. With both times blank, the archive importer compares up to 12 keyframes with the visual description using the installed local CLIP model. It retains one short shot above the configured similarity threshold. Supply a marked interval if vision is off, the model is missing or the result is unsuitable.
- **Trailer footage** requires a reviewed 1–3 second interval for archive import. Use the trailer form and provide the start and end in seconds. The usual commentary, credit and review rules still apply.
- **Archive limits** include public, unprotected H.264 MP4 files up to 512 MiB and 15 minutes, with a supported sample index and exact HTTP range responses. The importer reads the index and selected picture packets only. It can take several minutes. Only the silent excerpt is saved. Some uploads have no suitable copy. Use an alternative lead, an approved local file or a GIF if the import fails.
- **Verification** is available in the asset sidecar. `source` is the original YouTube URL, `link` points to the archive and `source_window` records the selected source interval. The local excerpt starts at zero. The clip report and trailer audit refer to the original timeline. Inspect resolution and motion before publishing, especially for older copies.

#### Reusing reviewed sources

For unattended reuse, **Sourced** checks `library/clip-sources.json` for approved entries matching the planned work, optional moment ID and narration cue. Use the exact work from the report and set `approved` to true after checking the source. This example starts disabled.

```json
[
  {
    "work": "Clouds",
    "source": "https://commons.wikimedia.org/wiki/File:Arcus_passing_overhead_28_July_2021_Galley_Common.webm",
    "license": "Public domain",
    "label": "Dark grey storm clouds in the sky",
    "cue": "rolling clouds",
    "approved": false
  }
]
```

Add `"window": [20, 24]` to lock a known interval, or leave it out for automatic selection. Use `"moment"` for an event ID defined in `visuals.toml`. The catalogue covers ordinary footage. Trailers have a separate catalogue and review rules below.

### Matching a specific event or social post

Open **Scout visuals first** for the topic, then **Review matches and permissions**. Once a job has a storyboard, **Scene suggestions** includes **Attach a photo or clip**. This fills in the work and narration phrase. Shorten the phrase to the part that identifies the moment if you want to reuse it. The cue limits an asset to matching narration segments. It does not align individual words. A scene with a required moment accepts only material marked for that moment. A longer scene may need both a clip and a still.

- **Sourced** checks public Reddit and Bluesky listings for up to three work names or configured event searches. Set `social_search = false` to turn off those requests. The report also offers manual searches on X, Reddit and the web for Instagram posts. **Library** skips remote discovery. Opening an external link or explicitly looking up a post makes a network request.
- **Import a video link or photo** accepts public X, Reddit and Instagram post URLs. It looks for public preview metadata, Reddit galleries and available media links. Some platforms expose only text, a login page or a thumbnail. If lookup fails, provide a supported direct photo URL, an authorized music-free direct video download or a local file. The studio does not use your logged-in browser, access private posts or bypass restrictions. Check each image and its original context. The studio retains public source details in the library and description without adding an on-screen social credit.
- Still imports accept JPEG, PNG and WebP up to 20 MB and 40 megapixels. Video imports accept MP4, MOV, WebM and MKV up to 512 MiB and 15 minutes. The importer drops sound. Optionally mark a source interval of 0.75–5 seconds for a specific cue or event. A detected cut can shorten the interval. Submit official trailer material through **Import an official trailer**, including trailer reposts.
- Mark unconfirmed material **Unverified or leaked**. A marked file is only eligible for narration using explicit uncertainty such as “alleged” or “unverified”. Social previews and post descriptions do not feed the factual research stage. A repost, a short excerpt or a credit cannot establish authenticity or permission. Verify the origin and basis for use.
- `[[moment]]` entries in [visuals.toml](visuals.toml) define reusable work-specific requirements using English regular expressions for the action, context and optional exclusions. Context can come from the previous narration segment. The included rules distinguish Downey’s 2024 Hall H reveal from the film unmasking. The first has a press photo and a reporter’s post as leads. The second needs its own verified visual. The patterns are editorial rules and can miss paraphrases. Extend them for recurring topics or attach specific media to another scene. A missing required shot pauses a Sourced or Library job before speech synthesis. The old manually edited project remains unchanged.

### Slower cuts and photo emphasis

New jobs start with a five-second preferred still duration. Increase **Preferred still duration** to reduce extra cuts. A still covering a single subject is only split for variety when the line can fit two preferred holds. Actual holds vary with the narration, comparisons, video boundaries and coverage. The studio uses occasional short fades. Ordinary moving stills ease through a 4.5% zoom. For imported photos, choose **Gently zoom** or enter a **Circle** such as `0.6,0.4,0.12` to draw attention to a detail. The coordinates refer to the final frame after cropping. The radius is a fraction of frame height. The circle draws on a stationary image. Change `focus` to control the crop. Check that the chosen detail is visible.

### Selecting video moments

**Sourced** searches for video in addition to photos for general subjects. It checks a Commons video category and falls back to a video search when the category is empty. For a custom profile, set `video_category` on its subject to the part after "Videos of " in the Commons category name. Automatic Commons stock imports are limited to public-domain and CC0 WebM footage with acceptable metadata, at most 64 MB and 180 seconds each. The importer keeps only the video stream. It targets up to three such files per subject. Set `stock_video = false` to disable remote video scouting. **Library** stays local.

For a specific trailer or episode, import a supported watch page or use a cleared local file such as `library/film/trailer.mp4` with the credits below. The workflow can find official trailer links for supported films. It cannot establish reuse rights from those links. Supplying a cleared video once lets future projects select different moments from the same file.

1. FFmpeg detects hard cuts and caches their times. The planner tests candidate excerpts starting at shot boundaries, at one-second intervals and at subtitle cues. It skips shots under 0.75 seconds, keeps each excerpt inside its detected shot, caps it at five seconds and rejects overlapping reuse. Adjacent clips from one file must come from different shots with a break in source continuity.
2. With the local model available, the planner samples twice per second. It prefers videos for action and trailer cues. To locate a spoken line, optionally add a matching UTF-8 `trailer.srt` next to the video. Shared words at the cue start help rank the clip even when the source audio stays muted. Fast cuts, dissolves, indirect references and near-identical shots can confuse these checks.
3. Use **Review matches and permissions → Selected video excerpts** to inspect the script line, source time range and audio decision or jump to the edit in a completed film. The same data is in `clips.json`. Restart at **assets** after changing labels or supplying new subtitles.

### Official trailer reviews

Supertonic M1 remains the default narrator. The trailer path treats excerpts as evidence for criticism or comparison. These are editorial safeguards. Australian fair dealing under Copyright Act 1968 (Cth) s 103A depends on the facts, including the actual purpose, fairness and sufficient acknowledgment. Review any related works separately. A short duration, muting, attribution or approval here cannot guarantee lawful reuse or prevent a Content ID match. Keep the source record and any permissions. The studio never submits disputes.

#### Import once

1. On the home page choose **Import an official trailer**, or use **Import this trailer** next to a supported official listing. Match the exact film name from the source report. Enter the edition, studio or credited maker, public source page and a publishable rights or review basis. Private contracts and authentication details belong outside these fields.
2. For visual excerpts, leave the file and direct download fields empty to fetch the public watch page with yt-dlp. You can also supply a local MP4, MOV, WebM or MKV file you can use, or an authorized, music-free direct HTTPS media download. The same 512 MiB and 15 minute limits apply.
3. Add any verified visual observations and an optional UTF-8 SRT. For relevant titles the Ollama writer receives those observations and a limited selection of short subtitle lines as evidence. An example observation is “In the wide shot the approaching train begins as a small shape between the tracks.” Verbatim mode leaves your input intact.
4. The importer normally removes the entire audio stream. For dialogue, the first audio track must already contain only cleared speech, with no music or effects. Confirm this explicitly, supply its usage basis and include accurately timed subtitles. The studio trusts your declaration. If the file contains a mix, leave this option off. The studio does not isolate voices from soundtracks.
5. Provide other cleared visuals for cutaways. Create a new production, or restart from research for new writer evidence or narration for updated clip selection. Original source files remain untouched.

For repeat productions, **Sourced** can import pre-approved trailers from `library/trailer-sources.json`. For a watch page, put the permalink in `source`, omit `download` and set `approved` to true after review. Leave `music_free` false unless verified. For a direct file, use the two flags in the example below. **Library** never accesses this catalogue online. The example is disabled and uses placeholder URLs. Replace the public fields and check the source before enabling it. Use the studio import form for dialogue.

```json
[
  {
    "work": "Last Train",
    "edition": "Official Trailer",
    "studio": "Example Studio",
    "source": "https://studio.example/last-train",
    "download": "https://media.example/last-train-silent.mp4",
    "license": "Replace with the public use basis",
    "notes": "Verified shot details for the writer",
    "approved": false,
    "music_free": false
  }
]
```

Select **Require a directly analysed trailer excerpt** to prevent a job from proceeding without one. The option works in Sourced and Library modes. Add the trailer with verified observations before research. Optional start and end times restrict the importer to a specific 1–3 second shot. Leave them blank for automatic window selection. If you add observations after scripting, restart at **research** so Ollama can use them. If you edit `script.json` yourself, restart at **storyboard**. **Trailer readiness** in the source report shows indexed files, direct critique lines and selected excerpts. A direct critique with no matching trailer pauses even when the checkbox is off.

#### What earns an excerpt

Write a single English sentence that names the trailer or teaser, identifies a specific device and explains its effect. For example, “The trailer’s wide shot makes the train look tiny, then lets it grow until it dominates the frame.” Simple plot summaries and general mentions are ineligible. These language checks and visual matches are estimates. Ensure every selected moment supports the actual argument.

- One trailer excerpt can open an eligible sentence. It must be under the commentary, within a detected shot, at most three seconds long and followed by at least one second of separate material. Adjacent trailer excerpts and overlapping source reuse fail checks. Supply credited stills, comic panels or independent footage for the remainder. Missing coverage pauses production.
- The first use carries a rendered source label identifying the film, edition and studio. The source video track always plays muted, even if generic sound effects are approved elsewhere.
- To discuss a line, put the exact SRT cue in double quotes at the end of the sentence. For example, `The trailer turns a routine announcement into a warning with one line, "Last train home."` In **Auto**, a qualifying dialogue-only cue of two or more words lasting 0.3–2 seconds can replace M1 reading the quotation. M1 delivers the analysis, pauses, and the recorded line plays over the cutaway with its own caption. If unavailable, M1 reads the text. **Mute all clips** always keeps the narrator.
- Use **Trailer review** to play each actual edit, check the analysis, source, on-screen credit and any dialogue, then approve the batch to finish. If necessary, revise the source or script and restart. In the CLI use `python -m studio resume JOB --approve-trailers` after reviewing the preview and log. This is separate from script approval and never publishes the video.
- The job folder contains `trailer-audit.txt` and `trailer-audit.json` with output times, source intervals, review purpose, commentary, dialogue and MP4 checksum. The **Sources & Attribution** section appears in `description.txt` and `metadata.json`. Upload checks the reviewed audit, video checksum and required trailer credits. Retain the source library, SRT and job files until publication. Rebuild older trailer jobs from storyboard to apply the new checks.


### Sound for ordinary stock footage

**Mute all clips** keeps just the voiceover. **Auto** also defaults to silence for each source clip. A line such as “Listen to the rush of water” can enable separately approved ambience or effects under the narrator. To enable this for your own music-free recording, include this field alongside the source, license, work and tags in the individual `trailer.mp4.json` file. Collection-level sound approval is ignored.

```json
{
  "audio": {
    "kind": "effects",
    "approved": true,
    "music_free": true,
    "license": "Original location recording by the channel owner"
  }
}
```

For background sound use `effects` or `ambience`. The declaration must apply to the entire first audio track. Omit the field for mixed soundtracks, dialogue or uncertain rights. The app trusts this declaration and does not separate music or identify speech. It checks English sound cues within a narration scene, gently fades the selected audio at both ends and mixes it below the voice at the output frame times. Selecting **Mute all clips** overrides file permissions. For CLI jobs set `clip_audio = "mute"` or `"auto"` in config.toml.

### Character-aware shots

Sourced and Library read the actual narration scene by scene. For example, “Doom confronts Reed Richards” favors an image of both in the same frame. “Unlike Mister Fantastic, Victor von Doom…” favors separate shots in that order. Without a shared frame the editor can cut between characters. If only related footage is available, the report lists which characters lack evidence. No cleared coverage still pauses the job.

- The cast sections in [visuals.toml](visuals.toml) map aliases to visual descriptions within a work. The Ollama planner can suggest casts for unfamiliar fictional works. Matching follows names and contextual words, so pronouns, costumes and unusual spellings can cause misses. If the scene names no one in the cast, normal work-level ranking applies.
- On first use the studio indexes character footage locally at two samples per second. It compares the frame and two side regions with CLIP. A predicted shared view needs two distinct matches in one sample. Separate frames do not establish that two characters appear together. This is visual similarity, with no biometric identification. The first pass takes longer than the single-frame view used for general subjects. Repeated runs use cached vectors. `character_min` sets the minimum text similarity.
- In **Review matches and permissions**, optionally label the visible characters on each authorized image at import. A solo label also supplies a visual reference for similar shots in the same work. To correct an existing image, set `"characters": ["Doctor Doom", "Reed Richards"]` in its individual sidecar. For a video use `"character_windows": {"0": ["Doctor Doom"], "5": ["Reed Richards"]}` to label five-second windows starting at those second offsets. List two names in a window only when they appear together throughout the intended excerpt. An empty list suppresses automatic guesses. Collection-level labels, synopses and tags are never treated as direct evidence.
- The **Character matches** section shows requests, actual choices, source offsets, unresolved names, and the evidence type for each match. A completed job links to the corresponding moment in the video. The same data is in `characters.json`. Restart at **assets** after changing labels. The editor times comparisons within the narration scene. It does not perform word-level alignment.

### Local collections

For an episode, set of stills, or exported comic pages, put the files together in a folder such as `library/film/`. One `collection.json` in that same directory can credit the entire set. Replace the placeholders with real information and use the exact work name in the scout report. File-specific sidecars take priority. A license entry declares that you have checked the rights. Set `"approved": false` to exclude a file or collection. Never mix assets with different terms under one license.

```json
{
  "work": "Avengers: Doomsday",
  "kind": "trailer",
  "edition": "Official Trailer",
  "studio": "REPLACE with credited studio",
  "tags": ["Doctor Doom", "trailer", "Victor von Doom"],
  "source": "REPLACE with the source and required credit",
  "license": "REPLACE with the applicable permission",
  "approved": false
}
```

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

The optional legacy styles use tag matching and can loop short stock footage without audio. Keep trailer files marked with `"kind": "trailer"` so they are excluded from these styles. **Editorial** and **Print** draw simple text-free illustrations for unmatched scenes. Headings remain available on thumbnails. To replace older slide graphics, restart at **assets**. Use **Sourced** or **Library** for essays that require specific people, objects or scenes. Both pause on coverage gaps.

### Framing still photographs

Add an optional `"focus": [0.50, 0.32, 1.2]` to an individual photo’s sidecar, such as `portrait.jpg.json`. The first two numbers locate the subject from the left and top edges on a scale of 0 to 1. The third is magnification from 1 to 10. FFmpeg fills the frame, centres the crop as close as possible to this point and holds it still. Large crops reduce effective detail, even on a 4K timeline. Review faces and objects in the output. Collection defaults ignore focus. Leave this field out to retain the usual framing for complete comic panels and other library images.

For a comparison of up to six seconds, the editor can combine two individually framed photos with separate character matches into one split screen. The **Character matches** report distinguishes these from shared source frames. The editor preserves the cut order if combining shots would repeat an adjacent photo. Both files count toward repetition limits and receive credits. Restart at **assets** after changing sidecars.

The two-minute Doom and Stark test used a manually researched script and 39 curated photographs across 48 shots. It tested M1 narration, timed cuts, paired portraits, subtitles and 4K60 output. The selection and framing were supervised. This test does not establish unattended sourcing of film footage.

For local AI images, run AUTOMATIC1111 Stable Diffusion WebUI with `--api` on loopback port 7860, load a checkpoint compatible with your hardware and select **Diffusion**. The studio sends unmatched scene prompts to the local txt2img endpoint and caches generated images and sidecars. Check the checkpoint license before release. This optional server and its weights are installed separately. [WebUI API](https://github.com/AUTOMATIC1111/stable-diffusion-webui/wiki/API)

## Workflow and recovery

| Stage | Responsibility and outputs |
| --- | --- |
| research | Text or English Wikipedia → source records and numbered evidence in research.json |
| script | Ollama outline and per-chapter files or verbatim reading → script.json |
| storyboard | Passages → short scenes, prompts, cuts, fades and camera movements |
| narration | Supertonic 3, Atlas via Qwen3-TTS or Piper via sherpa-onnx → cached WAVs and measured timings in narration.json |
| assets | Source discovery, rights and coverage checks, visual ranking, timed shots → assets.json |
| render | H.264 scene files, AAC speech normalized toward −16 LUFS → final.mp4 |
| quality | Input checks, FFprobe stream and timing checks, full decode, black and silence detection → quality.json |
| metadata | Suggested titles, description, source credits, chapter times and tags → metadata.json and two JPEGs |

The modules live under [studio](studio). Python coordinates the work through [workflow.py](studio/workflow.py). Each stage accepts the job configuration and earlier outputs. Replace a provider by keeping its output fields compatible with the next stage. Checkpoint JSON is written atomically. The per-job lock prevents overlapping runs and uploads. A job records progress in `state.json` and time-stamped operations in `execution.log`.

### Producing an hour in 4K

Open **Fieldnotes**, enter the topic and click **Create video**. FFmpeg handles the edits, motion, cuts, fades and audio. New exports have one video track and one audio track. The studio generates no captions or subtitle files. An optional source transcript helps locate dialogue in an imported clip. On-screen trailer credits remain enabled. Existing exports are unchanged.

Leave `encoder = "auto"` in `config.toml` for automatic selection. FFmpeg tries a short encode at the chosen size and frame rate on available NVIDIA, Intel and AMD encoders, then falls back to CPU. If hardware encoding fails during a job, automatic mode rebuilds the video track on CPU to keep the segments compatible. To force a specific encoder use `libx264`, `h264_nvenc`, `h264_qsv` or `h264_amf`. A forced hardware encoder fails if unavailable. GPU video encoding and CUDA for Atlas are separate capabilities.

For a time and storage estimate, run one minute with representative material first. The job log shows the sample speech generation times and estimated remaining video encoding time. **Render stats** records the chosen encoder, time spent on the video track and final assembly, and file sizes. Cached shots count toward progress, so use a fresh job to estimate throughput. Budget separately for research, media, narration and full decoding. A one-hour 60 fps video contains 216,000 frames. FFmpeg joins encoded shots without another video encode. The studio checks free space before assembly and verifies the output frame rate, duration and decoded frame count.

The renderer handles one scene at a time and streams concatenation from disk. Temporary PCM audio, per-scene files, graphics and the final video can require multiple times the size of the export. Keep these files for fast recovery. Quality checks flag truncated audio, duplicate scene narration, reused identical media, gaps, unexpected black intervals, silence of at least three seconds, unexpected subtitle tracks and duration errors. They cannot judge aesthetics or word-level lip sync.

**Resume** reuses completed stages, chapter files, speech and valid encoded segments. **Restart point** or `--from-stage` invalidates that stage and all later steps. Explicitly restarting render rebuilds scene files. If you edit `script.json` after approval, restart at storyboard. For new source material restart at research. To adjust a running project's settings, stop the job first, update its config snapshot and restart the earliest affected stage.

## YouTube upload

Uploading requires a separate CLI command. The default visibility is private. Every public request requires the explicit approval flag. No Google account is needed to render.

1. In your Google Cloud project enable YouTube Data API v3, configure OAuth consent, and create a **Desktop app** OAuth client. Add your account as a test user if required. [Google setup](https://developers.google.com/youtube/v3/guides/auth/installed-apps)
2. Store the downloaded client file outside the repository at `%USERPROFILE%\youtube-client.json`, or set `YOUTUBE_CLIENT_FILE` to its full path. Protect it with your user account permissions. OAuth tokens are kept in the OS credential store. The uploader accepts Windows Credential Manager, macOS Keychain and Linux Secret Service.
3. Review `metadata.json`. The first title, description and tags are sent. Review licensing, audience settings, synthetic content disclosure and thumbnail choice in YouTube Studio. The uploader sends the MP4 only. The thumbnails are available for manual use.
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
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) uses the Unlicense for its core code. Its dependencies have their own licenses. Windows x64 setup includes a [Node.js](https://github.com/nodejs/node/blob/main/LICENSE) runtime for the extractor.
- FFmpeg licensing depends on build options. Builds with libx264 require GPL support. The application invokes locally installed executables. [FFmpeg license](https://ffmpeg.org/legal.html)
- Optional AUTOMATIC1111 is AGPL-3.0. The Google API Python client is Apache 2.0. [WebUI](https://github.com/AUTOMATIC1111/stable-diffusion-webui) · [Google client](https://github.com/googleapis/google-api-python-client)

Keep private files outside Git. The repository ignores model weights, working directories, JSON credentials, tokens and virtual environments. Check staged files before committing.

## Verification

Sleep preset checks on Linux used disposable test fixtures. A two-minute run with the supplied Moon script, real M1 speech, three solid-colour backgrounds and synthesized ambience completed all eight stages at 640 × 360, 60 fps. It decoded 7,200 frames with only audio and video, measured −18.0 LUFS and used a final tempo multiplier of 1.006. A separate eight-second 4K60 fixture with two backgrounds and test tones passed all 480 frames. Tests also cover 60-, 90-, 132- and 180-minute planning. These checks do not establish full-length 4K render times or real-world media coverage.


The watch-page integration test substitutes a local video for the network transfer, then checks selection, cache reuse and a 240-frame export with only audio and video. A separate live check used the Commons link above. The local model selected seconds 20–24 and the second run reused the download. Availability varies by provider.

The benchmarks below include older builds that generated subtitles.

A four-core Linux CPU generated 114 seconds of new Supertonic M1 speech for the two-minute Moon script in 34.2 seconds including loading. A separate short-line comparison took 2.4 seconds for M1 and 83.9 seconds for Atlas, excluding loading. The processes shared CPU time during that comparison. These timings are hardware and text dependent.

Four 4K60 checks ran on the same machine.

- A 14-second original mock trailer review used CC0 train footage, two three-second excerpts, separate analysis cards, M1 narration and an isolated M5 line. All 840 frames passed decoding. The direct publisher download test used a simulated HTTPS response. No commercial trailer, live platform upload or Content ID check was involved.

- A 12-second M1 demonstration used three public-domain or CC0 Commons clips placed into one unlabeled source reel with an original filtered noise effect. The workflow detected cuts at 6.4 and 12.8 seconds, reordered the moments to follow the script, and enabled the effect only on the waterfall cue. All 720 frames passed full decode. A separate integration test checks for sound in the final AAC track during an approved cue and its absence during a muted scene.

- An 18-second lunar eclipse sample used two cached Atlas takes and four shots selected from imported Commons photos. All 1,080 frames passed full decode and the audio and captions passed checks. Video encoding took 60.7 seconds with libx264, assembly took 1.0 second and the MP4 was 14.7 MB. These times exclude sourcing and speech synthesis.
- An hour-long timing test repeated two short shots across 1,800 edits with cached Piper audio and subtitles. Every one of the 216,000 presentation timestamps matched the 60 fps grid. All three tracks lasted exactly 3,600 seconds. Samples at the start, middle and end decoded successfully. Assembly took 80.5 seconds with both shots already encoded. A full hour of fresh Atlas narration and unique sourced visuals remains untested, as does actual GPU performance.

A separate one-minute 640 × 360, 60 fps visual test used 12 sourced shots, the supplied Moon text and Piper. All 3,600 frames and the audio and subtitle tracks passed validation. A local test clip verified silent excerpt rendering and rejection of cuts exceeding five seconds. Live scouting checked Disney, TVmaze and Wikimedia. Licensed film, TV and comic media were not used in the test render.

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
