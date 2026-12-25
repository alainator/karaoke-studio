# KaraPOW! Studio

<p align="center"><img src="static/karapow-logo.webp" width="330" alt="KaraPOW!"></p>

![KaraPOW! Studio: search, preview with word-by-word lyrics on manuscript paper, and the lyrics editor, where a line is dragged to where it's sung](docs/demo.webp)

<sub>The songs in these pictures are made up: no real music, video or lyrics. The wait while the song is made is cut out.</sub>

Turn an official music video into a karaoke video, with the vocals removed and the lyrics lighting up word by word.

KaraPOW! Studio makes the songs for **KaraPOW!**, the karaoke party app, and the two connect to each other: guests' requests at the party reach the studio, and the songs it publishes come back to the party, with what KaraPOW!'s singing score, guide vocals and duets need. The videos themselves are plain files (an `.mp4` with `.ass` lyrics), so other karaoke apps that play videos with subtitles may play them too.

Type `Artist - Title` (or paste a YouTube link). The studio finds the music video on YouTube and the lyrics on [LRCLIB](https://lrclib.net), removes the vocals on your GPU, and times every word to the singing. You preview it in the browser, fix anything you want, and publish.

<table>
<tr>
<td width="50%"><img src="docs/songs.webp" alt="The Songs page: every song with a comic picture in the style of its singer's country and a Published stamp"></td>
<td width="50%"><img src="docs/storyboard.webp" alt="A film's storyboard on manuscript paper: four shots, each with a field to say what's wrong"></td>
</tr>
<tr>
<td><sub><b>Your songs</b>, each with its own comic picture.</sub></td>
<td><sub><b>A film's storyboard:</b> say what's wrong under a shot, and it's drawn again.</sub></td>
</tr>
</table>

## What it does

- **Finds the right video and lyrics.** Official music videos are preferred over lyric videos, live versions, covers and dance practices. Each suggestion can be opened first: watch the video, read the lyrics. No lyrics online? Paste them from any site; if LRCLIB has a timed version, your words get its timing.
- **Takes a link or a whole list.** Paste a YouTube link and that video is used, the song named from its title (checked against LRCLIB). *Import a list* takes a YouTube playlist (its own videos) or a list of songs pasted one per line (up to 2000), finds timed lyrics (and a video) for each the way party auto-make picks, and shows a review to change, untick or rename before anything is made (`ks import` for agents).
- **Times the lyrics by listening.** It finds the album recording and matches it against the video's music, so skits, scenes in the middle and cuts are found exactly. Talking keeps its sound; only the singing is removed (and when you add a line over a stretch it took for talking, the sound there is mixed again without the singer). Backing vocals in brackets get their own line, so they can overlap the lead.
- **Fixes lyric mistakes.** An optional local AI (via [Ollama](https://ollama.com)) catches dropped or swapped words and wrong Japanese readings, and keeps a change only if it fits the singing better.
- **Lets you edit easily.** A waveform or spectrogram of the vocals with a block per line: drag, stretch, or tap **S** as each line is sung, and starts snap to where notes begin. Move a line and its words follow: on Save the Studio listens to it again and puts each word where it's sung (or press **Fit words**); your start and end stay. Slow playback to 0.5×, loop a line, split or join lines.
- **Times held syllables.** A word sung in pieces ("tra-ge-diiies") lights up piece by piece, the pieces joined: type `|` inside the word in its line's box (`tra|ge|dies`) and drag the pieces in the timeline's syllables lane; a held syllable fills while it's held. Words the melody clearly holds or stretches over several notes are split when the song is made (`ks syllables --auto` for existing songs).
- **Tells you what to fix.** Every song is checked by ear after it's made: lines heard somewhere other than where they sit are marked ⚠ with the reason, the song page lists them, and the song list shows how many each song has left.
- **Colours singers.** Duets, groups of up to 8 named singers, and lines shared mid-way (paint the words of each singer). Pasting a Genius page with headers like `[Chorus: Name]` colours the lines for you.
- **Remakes safely.** Older songs show what a remake would improve. A remake keeps your edits, changes nothing if it finds nothing better, and can be undone.
- **One-click fixes by ear.** 🎧 Check by ear in the editor lists where each ⚠ line is really sung and moves the clear ones for you (`ks autofix` for agents).
- **Works with an agent, or without.** An AI agent (Claude Code, a local model, anything that can run a command) can do the first pass of checking and fixing through `ks`, with only the permissions you give it; every edit is signed and undoable, and the lines it moves wait on the **Review** tab for you to hear the before and after and pick (`ks ask` when it isn't sure where a line goes, or which words are sung). Or do it all by hand.
- **Uses a second GPU.** A PC on your network can take songs when the main GPU is busy, or you can choose which GPU makes each song.
- **Shows every graphics card.** The free memory of each card it can use stands on top of the page: this machine's, the helper PC's and those that draw films.
- **Shares the GPU.** A song waits until the card has room (it says who holds it: Ollama, a game…), and pauses when another program needs the card, then carries on where it was; songs made by hand and party requests go before an import's.
- **Party auto-make.** With your OK (per linked player), a party's request for a missing song is found, made and published by the studio in a few minutes, picked the way the Make page picks; songs below a quality floor wait for a look, and quick makes are marked until someone checks them.
- **Keeps the library tidy.** *Remove from the library…* (a song's page, or any song in the Library tab) deletes exactly that song's files, its versions' too, and keeps the studio copy to publish again; *Refresh library* rebuilds the players' catalog after files were added or removed by hand and says what changed (`ks remove-from-library`, `ks refresh-library`).
- **Draws every song a picture.** Frames of the song's own video, chosen by rule (sharp, bright, a face if there is one) and drawn once like a page from the comics of the singer's country: manga dots for Japan, a tidy album page for France, a woodcut or a photo story elsewhere. KaraPOW! shows them on the TV before you sing. A picture came out badly? *Another frame* on the song's page, or go through *Pictures to look at* on the Review tab. Off until you turn it on (`KARAOKE_PRINTS=1`; see *Players*).
- **Makes a film for a song that has none.** A comic story in the look of the singer's country, drawn and animated on your own card, checked picture by picture by an AI and approved by you ([how](#a-video-of-its-own); optional).
- **Made for KaraPOW!** Link the KaraPOW! party app (or any player that speaks [the contract](contract/ENCORE-STUDIO.md)): guests' song requests land in a Requests list, lyric flags from the party mark the lines to fix, and what was sung counts in the Library. Each published song also gets its sung melody (`.pitch.json`, with the instrumental's loudness) for singing scores and its separated vocals (`.vocals.m4a`) for guide vocals; the studio can also score whether a singer sang the words, and the Library shows each song's best grade.

## Languages

| Language | How the lyrics are shown |
|---|---|
| English and other Latin-alphabet languages (Spanish, French, Vietnamese…) | As written |
| Japanese | Romaji with the Japanese line above it: hand-made from [kara.moe](https://kara.moe) when available, otherwise automatic and checked by listening |
| Korean | Romanized the way it's pronounced, with the Korean line above it |
| Chinese | Pinyin (Mandarin) or jyutping (Cantonese) with the Chinese line above it. Cantonese is picked up when the lyrics are written in spoken Cantonese; otherwise one click on the song page switches, keeping the timing. The characters are shown traditional by default (Taiwan standard for Mandarin, Hong Kong for Cantonese), or simplified, or as the lyrics have them: `KARAOKE_LYRICS_HANZI`, and per song on its page. Only what's shown changes; the pinyin and timing stay as made |
| Russian, Ukrainian and other Cyrillic; Greek | Romanized, with the original line above it |
| Hindi and other Indian scripts, Thai, Georgian, Armenian, Lao, Khmer, Burmese, Amharic | Romanized, with the original line above it (the song carries the font it needs, so the TV can show it) |
| Arabic, Persian, Urdu, Hebrew | In their own script, read and lit from right to left (Latin words and numbers in between from left to right) |
| Mixed (an English song with a chorus in another script) | Each line as above |

Songs with an original-script line can show it five ways (the song page picks what players show first; every way is
published, for players that let the singer pick): the original above the romanized line, the original as the main
line with the romanized line small above it, only the original, only the romanized line, or (Japanese) all in kana.

Tested with one song each in Russian, Ukrainian, Greek, Hindi, Thai, Arabic, Hebrew and Cantonese; the other scripts use the same path.

## Local models, no cloud AI

Making a song needs no API keys and sends nothing to an AI service: every model runs on your own GPU (the internet is
used only to fetch the video and the lyrics). The optional agent (see *Finishing songs*) is the only piece that may be a
cloud service, and only if you choose one.

| Step | Model | Where |
|---|---|---|
| Vocals from music | BS-RoFormer (`model_bs_roformer_ep_317_sdr_12.9755.ckpt`, via [audio-separator](https://github.com/nomadkaraoke/python-audio-separator)) | pipeline |
| Hearing the words | Whisper large-v3 (via [stable-ts](https://github.com/jianfch/stable-ts)) | pipeline |
| Placing every word | MMS forced aligner (`torchaudio.pipelines.MMS_FA`) | pipeline, AI checks |
| Talking vs singing | AST AudioSet classifier (`MIT/ast-finetuned-audioset-10-10-0.4593`) | pipeline |
| Held notes, melody | CREPE (torchcrepe: tiny in the pipeline, full for `.pitch.json`) | pipeline, publish |
| Lead vs backing vocals | Mel-Band RoFormer karaoke (`mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt`) | Keep backing vocals, publish (melody) |
| Who sings (experimental) | SpeechBrain ECAPA (`speechbrain/spkrec-ecapa-voxceleb`) | Detect 2 singers |
| Films: drawing (optional) | Z-Image Turbo | ComfyUI |
| Films: changing a picture, keeping people the same (optional) | FLUX.2 klein 4B | ComfyUI |
| Films: movement (optional) | Wan 2.2 image-to-video 14B with 4-step LoRAs | ComfyUI |
| Lyrics and romaji checks (optional) | any [Ollama](https://ollama.com) model (`OLLAMA_MODEL`) | AI checks |

TODO before a release: each model's weights licence, download size and VRAM, checked against its model card (not yet
verified; don't rely on this table for licensing).

| Model | Weights licence | Download | VRAM |
|---|---|---|---|
| BS-RoFormer | TODO | TODO | TODO |
| Whisper large-v3 | TODO | TODO | TODO |
| MMS_FA | TODO | TODO | TODO |
| AST AudioSet | TODO | TODO | TODO |
| CREPE (torchcrepe) | TODO | TODO | TODO |
| ECAPA (SpeechBrain) | TODO | TODO | TODO |
| Z-Image Turbo, with its text encoder and VAE | Apache 2.0 (model card) | 20.7 GB | TODO |
| FLUX.2 klein 4B, with its VAE (same text encoder) | Apache 2.0 (model card) | 4.4 GB | TODO |
| Wan 2.2 i2v 14B, LoRAs, text encoder and VAE | Apache 2.0 (model card) | 38.0 GB | runs on 24 GB |

## How it works

1. [BS-RoFormer](https://github.com/nomadkaraoke/python-audio-separator) splits the vocals from the music.
2. Whisper ([stable-ts](https://github.com/jianfch/stable-ts), large-v3) transcribes the vocals, and the lyrics are matched against what was actually sung. That gives each line its place in the video, including where the video jumps.
3. The album recording is found on YouTube and matched against the video's music (librosa), giving an exact map of skits, scenes and cuts.
4. A forced aligner (torchaudio MMS) places every word. Lines that fit badly are marked for you to check.
5. The result is an `.ass` subtitle on two alternating rows, so the next line shows before it's sung; lines sung at the same time get a row each.

## Setup

Only the Studio itself is needed; everything else can be added later, in any order. At any time, **`deploy/check-setup.py`** looks at
every part and says what works, what's missing and what to do about it.

| Part | What it's for | Needed? | Where it's set up |
|---|---|---|---|
| **Studio** | finds, makes, edits and publishes songs | yes | step 1 |
| **A song folder** | where published songs go (`.mp4`, `.ass`, `catalog.json`) | yes | step 1 |
| **A login in front** | the Studio has none of its own | when others can reach it | step 2 |
| **KaraPOW!** (the player) | sings the songs, sends guests' requests | to sing | step 3 |
| **Ollama** | finds wrong words and readings in the lyrics | optional | step 4 |
| **An AI agent** with `ks` | first pass of checking and fixing; makes films | optional | step 5 |
| **ComfyUI** and its models | draws films for songs without a video | optional | step 6 |
| **A second PC's GPU** | makes songs, or draws films, when the first is busy | optional | step 7 |

What you need: Linux with an NVIDIA card (9 GB free for a song; 24 GB for films), driver 570 or newer (580 for the films'
container), about 4 GB of disk for the song models and 0.3 GB per song, 63 GB more for the films' models. Other cards aren't tested; see
[CONTRIBUTING.md](CONTRIBUTING.md#hardware).

### 1. The Studio

**With Docker** (needs the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/)):
```sh
git clone https://github.com/alainator/karapow-studio && cd karapow-studio
cp docker-compose.example.yml docker-compose.yml && cp .env.example .env && chmod 600 .env
mkdir -p data                             # songs being made, downloads and models go here
```
In `docker-compose.yml`, put your song folder in place of `/path/to/karaoke/songs`. It and `data` have to be writable for user 1000
(`sudo chown 1000:1000 FOLDER` if they aren't). In `.env`, `STUDIO_ORIGINS` is the address you'll open the Studio at. Then:
```sh
docker compose up -d --build              # the first build takes a while: PyTorch is large
docker compose exec karaoke-studio python -I deploy/check-setup.py
```
The image installs PyTorch for CUDA 12.8; `TORCH_INDEX` in the Dockerfile picks another build.

**Without Docker** (Python 3.12, ffmpeg and Node.js installed):
```sh
git clone https://github.com/alainator/karapow-studio && cd karapow-studio
python3.12 -m venv venv
venv/bin/pip install torch torchaudio torchvision --index-url https://download.pytorch.org/whl/cu128   # match your driver
venv/bin/pip install -r requirements.txt -c constraints.txt
venv/bin/python -I get_renderer.py        # lyric renderer and fonts
cp .env.example .env && chmod 600 .env    # then edit it: at least KARAOKE_LIBRARY
venv/bin/python -I deploy/check-setup.py
venv/bin/python -I app.py
```
`deploy/karaoke-studio.service.example` is a systemd unit that keeps it running.

Open http://127.0.0.1:5570, type a song, pick a video and lyrics, **Make**. The first song also downloads its models.

### 2. Opening it from other devices

The Studio has **no login of its own**: whoever reaches its port can change everything. Keep it on `127.0.0.1`, or put a reverse
proxy with a login in front (Authelia, Authentik, oauth2-proxy…), and set in `.env`:
- `STUDIO_ORIGINS`: the address you open it at, e.g. `https://studio.example.com`
- `STUDIO_PUBLIC_URL`: the same address, for KaraPOW!'s links back
- `STUDIO_PERSON_HEADER`: the header in which your proxy says who is signed in; edits are signed with it
- `AGENT_KEYS_REQUIRED=1` when other programs can reach the port directly

Over https it also installs as an app on a phone or tablet, with a notification for every request. If installing fails behind a login, let these
four addresses through without it; they hold nothing but the app's name and icon: `/manifest.webmanifest`, `/static/pwa/icon-192.png`,
`/static/pwa/icon-512.png`, `/static/pwa/icon-maskable-512.png`.

### 3. KaraPOW! (the player)

On the **Players** tab, *Connect a player* shows an address and a code; type both into KaraPOW!. Everything about it is under
[Players](#players-karapow). Any other player that plays a folder of `.mp4` videos with `.ass` subtitles may work too.

### 4. Lyrics check with Ollama (optional)

With Docker: `OLLAMA_URL=http://ollama:11434` in `.env`, then
```sh
docker compose --profile lyrics-ai up -d
docker compose exec ollama ollama pull gemma4:26b      # or a smaller model: OLLAMA_MODEL in .env
```
Without: install [Ollama](https://ollama.com), pull the model, `OLLAMA_URL=http://127.0.0.1:11434`. It shares the card with the
Studio; a song waits until there's room.

### 5. An AI agent (optional)

An agent works through `ks`, a single file without dependencies, on this or any other machine that reaches the Studio:
1. **Agents** tab: give it a name, tick what it may do, make the key (shown once).
2. On its machine: `tools/ks setup --url http://ADDRESS:5570`, paste the key; put `tools/` on its `PATH`. `ks whoami` says if it works.
3. Start the agent in this folder. [AGENTS.md](AGENTS.md) is its handbook; the playbooks are in `.claude/skills/`.

Claude Code is what we use; anything that can run a command and look at a picture should do.

### 6. Films for songs without a video (optional)

What it does is under [A video of its own](#a-video-of-its-own). It needs ComfyUI with three models, and an agent.
1. **The models** (63 GB, no account needed; cut-off downloads go on where they stopped):
   ```sh
   mkdir -p data/comfyui/models && python3 deploy/get-film-models.py data/comfyui/models
   ```
   You have a ComfyUI already? Give its own `models` folder instead. It has to be a recent one (Wan 2.2, Z-Image and FLUX.2 built in; no
   extra nodes).
2. **ComfyUI**: `COMFYUI_URL=http://comfyui:8188` in `.env`, then `docker compose --profile films up -d`. For one that runs elsewhere,
   its address as the Studio reaches it. ComfyUI has no login either: never open it to a network you don't trust.
3. **The agent**: a key with *read* and *film* (step 5), then `tools/film-agent`: it makes the films that are asked for (with Claude Code
   unless `FILM_AGENT` says otherwise) and ends when they wait for you. To have it start by itself when you press *Make a film*, with nothing
   running in between: `deploy/film-agent.service.example`. It spends your plan or API credit. You can also just tell an agent of yours: "make a film for SONG".
4. Check: `ks film machines`, or `check-setup.py`. The song's page now offers *No music video? Make one*.

### 7. A second GPU (optional)

**For making songs:** a helper on the other PC (Arch/CachyOS):
```sh
curl -fsSLO https://raw.githubusercontent.com/alainator/karapow-studio/main/deploy/install-helper.sh
bash install-helper.sh <studio server IP>
```
It installs about 10 GB and prints a secret. Then, on the studio server:
```sh
venv/bin/python -I deploy/set-helper.py <PC IP> "gaming PC"   # asks for the secret
sudo systemctl restart karaoke-studio
```
The helper only accepts the studio server, and only with the secret. It updates itself from GitHub whenever the studio runs newer code.

On the **Make** tab (and for a remake) you choose the card, or leave it on automatic: whichever is free.

**For drawing films:** ComfyUI with the same models on the other PC, reachable for the Studio only (a firewall rule, a VPN or an ssh
tunnel), and both in `COMFYUI_URL` with names: `Server=http://comfyui:8188, Gaming PC=http://192.168.1.20:8188`. On automatic both draw at
the same time; on a film's page you can choose one. A card on which a game or another program holds memory is left alone.

### Updating

`git pull`, then `docker compose up -d --build` (or restart the service). YouTube changes often; when downloads fail, update yt-dlp:
`docker compose build --build-arg YTDLP_REFRESH=$(date +%s) && docker compose up -d`. For songs made with older versions,
`python -I deploy/check-library.py` checks each one by ear and marks the lines to fix (about 20 s a song, changes only the marks), and
`deploy/reencode-videos.py` fixes their videos for smooth seeking.

### When something doesn't work

| What you see | What to do |
|---|---|
| anything | `deploy/check-setup.py`; the Studio's log is `data/logs/studio.log`, a song's own is *log* on its page |
| "bad origin" | `STUDIO_ORIGINS` isn't the address in your browser's address bar |
| a song says "waiting for the GPU" | it says who holds the card; `MIN_GPU_FREE_MIB` is what it waits for |
| the container sees no card | the NVIDIA Container Toolkit; after a driver update, restart the container |
| no lyrics preview | `python -I get_renderer.py` |
| the page has no *Make one* for films | `COMFYUI_URL` is empty, or the Studio wasn't restarted (`docker compose up -d`) |
| a film stands still | its page says whose turn it is; the AI's: was `tools/film-agent` started (step 6)? |

## A video of its own

![A comic film made by the Studio for a made-up song: an old man rides the last bus home, first watched with its words, then reviewed shot by shot](docs/film.webp)

<sub>Written, drawn, animated, cut and checked by the Studio and its agents on one graphics card; the song is made up.</sub>

A song without a music video can get one: a comic film in the look of the singer's country. Press *No music video? Make one* on the
song's page and say in a sentence what it should be about.

1. An AI agent writes the **story** as shots on the song's clock. **You read it** and say yes, or what should be different. Nothing is drawn before.
2. Your graphics card draws the people and things once, then a picture for every shot, then makes them move, on the card you choose or
   whichever is free. The agent looks at every picture, at every hand enlarged on its own, and says in words what it sees; the Studio
   refuses the next step without that.
3. The Studio cuts the film to the song. **Two other agents**, who made nothing of it, watch it: what is happening, and is it the same person each time?
4. **You watch it** with the song and its words, and say yes, or what's wrong under each shot. What you turn down is put right, and
   remembered as a rule for the next film.
5. Your yes makes it a version of the song; *Publish* is still your button.

The page has a section for your review and one for the AI's. Films wait while a song is being made and while somebody is singing. Expect hours, and
expect limits: local models draw faces, backs, landscapes and vehicles well, and hands at work badly. The rules
([docs/VIDEO-RULES.md](docs/VIDEO-RULES.md)) come from our first film, which was sent back five times.

A film never shows the real singer. A song's words and music belong to others: what you may do with such a film is
your country's law, not ours.

## Players (KaraPOW!)

The studio's songs are plain files (`.mp4`, `.ass`) plus a documented catalog (`catalog.json` in the library root, a
`.words.json`, a `.pitch.json` and a `.vocals.m4a` per song), so any player can use them. KaraPOW! also talks to the studio through the
player API (`/api/encore/`), described with JSON Schemas and sample exchanges in [`contract/`](contract/ENCORE-STUDIO.md)
(this repo has the master copy; `contract/make_fixtures.py` regenerates the samples with the studio's own code).

**Linking a player.** On the **Players** tab, *Connect a player* shows the studio's address and a one-time code (8
characters, 10 minutes, one use). Type both into KaraPOW! (station → System → KaraPOW! Studio). Each player gets its own
key, kept only as a hash here; *Unlink* stops it at once. For a Docker setup without clicking, `ENCORE_TOKEN` in `.env`
(and the same value as `STUDIO_TOKEN` in KaraPOW!'s) is one more player, "preset".

**What players send.** Song requests show on the **Requests** tab (with a count in the menu): *Find and make* opens the
Make tab with the search filled in, and the request then follows that song (being made, ready, published); *We have
it* and *Decline* answer it. Lyric flags ("the words light up late here") put a ⚠ on that line with a note like
"Encore: late (Sam, Friday at Ken's)" and show as *Flagged in KaraPOW!* on the song's page and in *Needs fixing*; they
never change timing or words. Plays count in the Library's *Sung* column and in `catalog.json`.

**Removing a song.** *Remove from the library…* lists the files first: every file the catalog names for the song and
its versions, nothing else. A KaraPOW! reading the library folder drops it at once, a linked one on its next library
sync (every 10 minutes, or *Sync now*). The studio copy stays unless ticked away; Publish puts it back. *Refresh
library* rebuilds `catalog.json` after files were added or removed by hand and lists what changed (videos put there by
hand with no studio song can't be listed: it names those).

**Party auto-make.** Off by default. On the **Players** tab: *Party auto-make* (with limits: songs per hour and per
day, the longest song, only if a graphics card is free within N minutes, the quality floor) and, per linked player,
*May auto-make*. When both are on and the party's host turned *Auto-make missing songs* on in KaraPOW!, a request for a
song the studio doesn't have is searched, picked (`autopick.py`: the Make page's own rules, kept identical by a test),
made and, if at least 60% of its lines were heard in place (the 10th percentile of songs people published; the floor is
a setting) and no lines are crammed, published without review, signed "auto-make for <player>". Songs list:
*quick make, not reviewed* (and a filter) until a person marks it checked. Below the floor it waits as made ("needs a
look"); it never replaces a published song. KaraPOW! sees the stage and an ETA (from the queue and the measured make
times) and keeps the guest's place meanwhile (contract §2.2b). Agents can't turn it on or start it.

**Melody files.** Publishing writes `<name>.pitch.json` in the background (CREPE on the song's separated vocals: about
20 s a song on the GPU, 20 s on the CPU). On the GPU it also splits the vocals into the lead and the backing voices
(the "Keep backing vocals" karaoke model, if it's already downloaded) and follows the lead where a louder lead sings
something else than the voice the tracker locked onto; beside a song being made it writes the plain melody at once
and the lead one when the studio is idle. The waiting songs survive a restart, and the studio also fills in any
published song without an up-to-date pitch file (at startup, then hourly, when nothing is being made). To do
them all at once instead (when nobody is singing): `python -I deploy/write-pitch.py --dry`, then without `--dry`
(`--limit 5` to try a few first; `--force` writes every song's again, e.g. for the lead-following melody). The file also carries
the instrumental's loudness every 0.1 s (`music`); to add it to pitch files written before: `python -I
deploy/write-music.py --dry`, then without `--dry` (ffmpeg only, about a second a song).

**Words scoring.** A linked player can send a singer's recording of a song (Opus, at most 8 MB); the studio aligns the
song's words against it and answers which ones it heard (contract §2.9). It runs after everything else: on the GPU only
when no song is being made or waiting (about a second), else on the CPU (about 30 s), else it answers "busy"
(`KARAOKE_WORDS_CPU=0`: never on the CPU; `KARAOKE_WORDS_SCORE=0`: off). The recording stays in memory, is never written
to disk or logged, and is dropped when it's scored; answers are forgotten after 10 minutes.

**Guide vocals.** Publishing also copies the song's separated lead vocal next to it as `<name>.vocals.m4a` (AAC,
~128 kb/s, 3-5 MB a song, on the video's timeline with any trim applied; versions get the same file), so a player can
play it quietly under the karaoke for singers who want a little help. A trim or remake changes it in the studio; the
published copy follows on the next publish. For songs published before: `python -I deploy/write-vocals.py --dry`,
then without `--dry` (a plain copy, no GPU; songs changed since they were published are skipped: publish them again).

**Loudness.** Publishing also measures the song's loudness (EBU R128 LUFS and true peak of the video's sound, and of it
with the vocals; ffmpeg, about 2 s on the CPU) into the catalog (`loudness`), so players can even out song volumes
without the files changing. For songs published before: `python -I deploy/write-loudness.py --dry`, then without
`--dry` (measured songs are skipped; it stops while a song is being made).

**Comic pictures** (`KARAOKE_PRINTS=1` in `.env`; off by default, and then nothing changes in the library). After a song is
published the studio draws its pictures in the background, never while a song is being made: about 10 s on the processor, no
graphics card, about 0.3 MB a song. They go to `prints/` in the library, one flat folder with an index, `prints.json`, and
the song's catalog entry gets `print` (which pictures there are and how they belong together), `no` (its number, the
same on every player; contract §1.2). A player that doesn't know them ignores them. Which style a song gets
follows the singer's country, then the song's language and year. The country is part of
every song's details, beside album, year and genre, with the pictures switched off too: MusicBrainz is asked once per singer, only with
the name, and only while `ALBUM_LOOKUP` is on. You can correct it on the song's page, for all songs of the singer or only
for this one, and your correction lasts. Songs published before get theirs one after the other while the studio has nothing else to do; all at once does
`deploy/print-songs.py` (740 songs in about 15 minutes with nine workers; its head says how), into a folder of its own or
into the library with `--into-library`. What draws them, and under which licences, stands in
[`comics/README.md`](comics/README.md).

**Networking (Docker).** KaraPOW! reaches the studio over a private network that only the two containers join:
```yaml
# in both compose files
services:
  karaoke-studio:           # (in KaraPOW!'s file: the encore service)
    networks: [karaoke_link]
networks:
  karaoke_link:
    external: true          # made once: docker network create --internal karaoke_link
```
KaraPOW!'s `STUDIO_URL` (or the address typed when linking) is then `http://karaoke-studio:5570`, which is also what
*Connect a player* shows (`ENCORE_STUDIO_ADDRESS`). `--internal` keeps the network off the internet; the studio keeps
its other networks. The studio has no login of its own, and a container on that network can reach all of it, not
only `/api/encore/`. To shut the rest off there, set `ENCORE_ONLY_NETS` to that network's subnet (`docker network
inspect karaoke_link`; give it a fixed `--subnet` when creating it): requests arriving on the studio's address in that
subnet may then only use the player API. Check the web app still answers through your proxy afterwards (if Docker
routes the published port over that network, the proxy gets 403 too; then leave it empty).
A player elsewhere (a party kit on Tailscale) should get a route that forwards only `/api/encore/` to the studio.
Settings: `STUDIO_PUBLIC_URL` (the web app's address, shown in KaraPOW!'s host view), `STUDIO_NAME`, `KARAOKE_DATA`
(where `encore.db` is kept: default the folder above the logs).

**No network: a USB stick** (contract §2.7, `bundle.py`). A player that can't reach the studio syncs by stick.
*Export…* on its row makes a `.karaoke-sync.tar` with the songs it doesn't have yet (by what its last bundle said it
has; or everything) and its requests' answers; *one file* for an exFAT/NTFS stick, or *parts of 3.9 GB* for FAT32
(each part a complete file with whole songs). The first export fingerprints every library file once (sha256, kept in
`bundle-hashes.db`); later ones only read new files. The download has its exact length, so a cut-off copy fails in
the browser. The player imports it, and writes its own file back (its requests, lyric flags and plays, and what it
has): *Import a player's bundle…* applies them with the player API's own code, as that player, except that requests
never start a party auto-make. Each file is signed with that player's key (from its pairing token: nobody else can
make or read-and-change one), so a file from an old link is refused ("export it again"). These are admin pages: the
players-only network (`ENCORE_ONLY_NETS`) never reaches them. Profiles sync over the network only.

## Finishing songs: by hand or with an agent

Every song is checked by ear after it's made, and the lines that may be off are marked ⚠ with the reason. Finishing a
song means going through those: by hand in the web editor, or by letting an agent do the first pass.

**By hand.** Open the song: the ⚠ list jumps to each line; drag, stretch or tap **S** where it's sung, click the ⚠ if
it's fine, Save. **Undo** takes back the last edit; *Undo all edits* goes back to the automatic version. A word sung
in pieces (a stretched syllable): type `|` inside it in the line's box, `tra|ge|dies` (the `|` never shows on
screen); its pieces appear in the timeline's bottom lane, where you drag a piece or its edges, and stretch the last
one to where its note ends. Typing the word without `|` makes it whole again.

**With an agent.** `tools/ks` does what the editor does, from a terminal, and lets an agent "see" a song: the Studio's
by-ear check of the lines as they are now, the words it heard around a line, a picture of the vocals with the line
blocks, and the video frame with the lyrics. On the **Agents** tab, make a key for each agent and tick what it may do:
reading, editing timing and words, notes and making new songs are on by default; clearing ⚠ marks, publishing,
remakes (and trims, custom videos, resets) and deleting are off. The agent leaves notes on lines ("Claude: looks fine: held note") for you
to confirm in the editor, and every edit and note is signed with its name (people's with their login name). Undo
works the same whoever made the edit, and the song page says who edited it last. [AGENTS.md](AGENTS.md) is the guide
for agents (setup, rules, notes, the quality bar); `.claude/skills/` has the playbooks, which Claude Code loads as
skills.

**The video check.** After a song is made, its page says what the Studio found out about the video: the language it
listened in (and whether that's the lyrics' language), whether the album recording was found and used to time scenes
and cuts, lyrics timestamps that run past the video, lyrics left out (a shortened edit), and how many lines were heard
where they sit. Party auto-make and `ks make --auto` (batches) publish a song by themselves only when its check
passes; a song listened to in the wrong language is made again once, by itself; anything else waits with the reason.
A song nobody could sing (silent, or all its lines within a few seconds) never passes, and Publish asks before it puts
one into the library.

`ks` needs only Python 3: `ks setup --url http://<studio>:5570` stores the address and the key (asked for, never
shown), or set `STUDIO_URL` and `STUDIO_AGENT_KEY`.

## UltraStar export

`python -I deploy/export-ultrastar.py OUT_DIR [--q TEXT] [--copy]` writes the published songs as an UltraStar song
library (one folder per song: `song.txt`, the instrumental, the guide vocals, the video and the cover), for singing
games that read UltraStar files (UltraStar Deluxe, Vocaluxe, Performous, AllKaraoke). The notes are the Studio's own
melody, cut at each word, a 40 ms beat grid with no tempo guessing; a word the Studio has no melody for is freestyle
(shown, not scored). Media are hard links on the same drive (no extra space), copies otherwise. See `ultrastar.py`.

## Logs

- `data/logs/studio.log`: what the studio did and when (queued, started on which card, finished, failed and why, published).
- Each song's **log ↗** link: everything the pipeline printed while making it, every run.

## Security

**The studio has no login of its own**, and it can change your karaoke library. Keep it on `127.0.0.1`, or put it behind a reverse proxy that requires a login (Authentik, Authelia, oauth2-proxy…), and set `STUDIO_ORIGINS` to the address you use. Agent keys (see Finishing songs) are checked on every call; set `AGENT_KEYS_REQUIRED=1` so that API calls without your proxy's login header need one (for when other programs can reach the studio's port; the login header named by `STUDIO_PERSON_HEADER` is trusted as sent, so only the proxy may reach the port). The player API (`/api/encore/`) has its own keys (see Players): wrong keys get 401 and are rate-limited, pairing tries are limited to 5 a minute per address and a code dies after 5 wrong tries, and keys and codes are never logged.

## Notes

- You're responsible for what you download and how you use it. This is meant for karaoke at home.
- LRCLIB is a free community service; please keep `STUDIO_USER_AGENT` meaningful.
- The lyric renderer is [JavascriptSubtitlesOctopus](https://github.com/libass/JavascriptSubtitlesOctopus).
- Lyrics come from [LRCLIB](https://lrclib.net) and [kara.moe](https://kara.moe) (Karaoke Mugen). Romanization uses [uroman](https://github.com/isi-nlp/uroman), [cutlet](https://github.com/polm/cutlet), [PyThaiNLP](https://github.com/PyThaiNLP/pythainlp) and [ToJyutping](https://github.com/CanCLID/ToJyutping). Traditional / simplified Chinese characters use [OpenCC](https://github.com/BYVoid/OpenCC)'s dictionaries via [opencc-python-reimplemented](https://github.com/yichen0831/opencc-python) (Apache-2.0). The lyrics are set in [Noto Sans](https://notofonts.github.io) (SIL Open Font License), in the cuts the song's letters need, embedded in the subtitle file; each font is downloaded once and checked by its SHA-256 (`fonts.py`). The web app uses [Atkinson Hyperlegible Next](https://www.brailleinstitute.org/freefont/) and [Bricolage Grotesque](https://github.com/ateliertriay/bricolage) (SIL Open Font License; licence files in `static/fonts/`), the same as KaraPOW!.
- The comic pictures find faces with [YuNet](https://github.com/opencv/opencv_zoo) (MIT) and set Japanese and Chinese titles in [Dela Gothic One](https://github.com/syakuzen/DelaGothic) (SIL Open Font License); see [`comics/README.md`](comics/README.md).

## License

MIT, see [LICENSE](LICENSE).
