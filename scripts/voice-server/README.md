# Running Learning's voice server on a machine of your own

Lumi's voice (Kokoro-82M) and ears (Whisper) run as one small Python server. Frappe Cloud
cannot host it inside a bench, so it runs on a VM and the site talks to it over HTTPS.
No GPU is needed: 4 CPUs and 16 GB of memory are enough to start.

## 1. The machine

Ubuntu 24.04, 4 vCPU, 16 GB RAM, 20 GB disk. Open ports 80 and 443 only.

```sh
sudo apt-get update && sudo apt-get install -y ffmpeg caddy
# "lmsvoice", not "voice": Ubuntu already has a system group called voice.
sudo adduser --disabled-password --gecos "" lmsvoice
sudo -iu lmsvoice bash -c 'curl -LsSf https://astral.sh/uv/install.sh | sh'
```

## 2. The server

```sh
sudo -iu lmsvoice
curl -o kokoro_server.py https://raw.githubusercontent.com/frappe/lms/develop/scripts/kokoro_server.py
cat > voice.env <<ENV
LMS_VOICE_TOKEN=$(openssl rand -hex 24)
LMS_VOICE_HOST=127.0.0.1
LMS_VOICE_PORT=8765
LMS_VOICE_MAX_MB=25
LMS_VOICE_WHISPER=small.en
ENV
chmod 600 voice.env
uv run kokoro_server.py   # first run downloads ~550 MB of models; stop it with Ctrl+C once "Whisper ready" prints
exit
```

Keep the token: the site needs it in step 4.

## 3. Keep it running, behind HTTPS

```sh
sudo cp lms-voice.service /etc/systemd/system/
sudo systemctl enable --now lms-voice
# Memory grows and speech slows with use; restart it every 6 hours.
sudo cp lms-voice-restart.service lms-voice-restart.timer /etc/systemd/system/
sudo systemctl enable --now lms-voice-restart.timer
```

On a machine of its own, Caddy is the front door:

```sh
sudo cp Caddyfile /etc/caddy/Caddyfile     # change voice.example.com to your name first
sudo systemctl reload caddy
curl https://voice.example.com/health       # {"ok": true, "whisper": true}
```

Point the DNS name at the machine before reloading Caddy; it fetches the certificate itself.

On a Frappe Cloud server that already runs sites, nginx owns ports 80 and 443, so use it
instead of Caddy. First a plain HTTP block that serves the certificate challenge and proxies
the rest, then the certificate, then the full `nginx-lms-voice.conf` with your name in place
of `voice.example.com` at `/etc/nginx/conf.d/10-lms-voice.conf` (the steps are at the top of
that file). Pilot writes only `00-pilot.conf` in that folder and leaves other files alone.
The DNS record must point straight at the server: with Cloudflare, "DNS only", not proxied,
because the proxy cuts requests off after 100 seconds.

## 4. The site

In the site's `site_config.json` (Frappe Cloud: Site, Config):

```json
"lms_local_tts_url": "https://voice.example.com",
"lms_voice_token": "<the token from voice.env>"
```

Lumi then speaks with Kokoro, learners' voice input and video lessons are transcribed by
Whisper, and nothing is billed per use.

## Frappe's own voice server

Frappe Cloud sites use `https://learningvoice.frappe.io` with nothing in their config. They prove
who they are with a pass instead of a token (`lms/lms/ai/voice.py` explains how). That server's
`voice.env` has these lines on top of the ones in step 2:

```sh
LMS_VOICE_SIGNING_KEY=<openssl rand -hex 32>   # changing it ends every pass; sites get new ones
LMS_VOICE_LIMIT=3000                            # voice calls a site may make in an hour
LMS_VOICE_SITE_LIMITS=                          # higher limits, e.g. big.m.frappe.cloud=10000
LMS_VOICE_BLOCKED=                              # site names refused, comma separated
```

A site with `deepinfra_api_key` or `sarvam_api_key` keeps that hosted voice and never asks.

`LMS_VOICE_TOKEN` stays only while a site still sends the old token. Each finished hour adds
one line per site to `~/voice-usage.jsonl`: the site's name and its number of calls, nothing else.

## Sizing

- Kokoro returns a sentence in well under a second on CPU.
- Whisper `small.en` writes a 15 second turn in 2 to 4 seconds and an hour of video in about
  15 to 25 minutes. For a busier site use `medium.en` on 4 CPUs, or a second machine.
- Requests queue one at a time per model, so a class of 30 speaking at once will wait a few
  seconds at peak. That is the point to add a machine.

## Updating

```sh
sudo -iu lmsvoice curl -o kokoro_server.py https://raw.githubusercontent.com/frappe/lms/develop/scripts/kokoro_server.py
sudo systemctl restart lms-voice
```
