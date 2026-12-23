# iPhone Shortcut -> Milo Agent Webhook

Goal: say **"Hey Siri, Prep Milo"** or tap **"Getting Ready to Drive"** on your iPhone and have it
reach the Milo AI Agent Lab safely, with the same guardrails as the CLI.

```
iPhone Shortcut  --HTTPS POST-->  webhook endpoint  --verify secret-->  router.route()  --guardrails-->  milo.py
   (Siri / tap)                   (small server)       (HMAC/Bearer)     (dry-run default)
```

## 1. Create a webhook secret (never hard-code it in a shared shortcut)

On the machine that will host the endpoint:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Store it as an environment variable, e.g. `MILO_WEBHOOK_SECRET`, not in the repo.
For HMAC, also keep it only on your own devices.

## 2. Minimal endpoint (reference implementation)

Save as `webhook_server.py` next to `router.py` when you are ready to host it. It is **dry-run by
default**: a request only runs live if the body says `"execute": true` **and** `"confirm": true`,
and even then `MILO_LAB_FORCE_DRY_RUN=1` on the server overrides everything.

```python
import hashlib, hmac, json, os, time
from http.server import BaseHTTPRequestHandler, HTTPServer
import router

SECRET = os.environ["MILO_WEBHOOK_SECRET"].encode()
MAX_SKEW_S = 300  # reject requests older than 5 minutes (replay protection)

def authorized(headers, body: bytes) -> bool:
    auth = headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return hmac.compare_digest(auth[7:].encode(), SECRET)
    sig = headers.get("X-Milo-Signature", "")
    ts = headers.get("X-Milo-Timestamp", "")
    if sig and ts.isdigit() and abs(time.time() - int(ts)) <= MAX_SKEW_S:
        expected = hmac.new(SECRET, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig.removeprefix("sha256="), expected)
    return False

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if not authorized(self.headers, body):
            return self._reply(401, {"error": "unauthorized"})
        try:
            data = json.loads(body or b"{}")
            text = str(data.get("text", ""))[:300]
        except ValueError:
            return self._reply(400, {"error": "invalid json"})
        live = data.get("execute") is True and data.get("confirm") is True
        out = router.route(text, execute_live=live, confirmed=live)
        self._reply(200, out)

    def _reply(self, code, obj):
        raw = json.dumps(router.redact(obj)).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8787), Handler).serve_forever()
```

Expose it only over HTTPS (for example a tunnel such as Cloudflare Tunnel or Tailscale Funnel).
Never expose a plain HTTP port to the internet.

## 3. Build the Shortcut: "Prep Milo"

1. Open **Shortcuts** -> **+** -> name it **Prep Milo**.
2. Add **Text**: `prep Milo` (or `getting ready to drive and send me to <destination>`).
3. Add **Dictionary** with keys:
   - `text` = the Text from step 2
   - `execute` = Boolean `false` (keep false while learning)
   - `confirm` = Boolean `false`
4. Add **Get Contents of URL**:
   - URL: `https://<your-endpoint>/milo`
   - Method: **POST**
   - Headers: `Authorization` = `Bearer <your secret>` and `Content-Type` = `application/json`
   - Request Body: **JSON** (the Dictionary from step 3)
5. Add **Get Dictionary Value** `results` -> **Show Result**, or feed it to **Speak Text** for a
   hands-free readout of the preview.

### "Getting Ready to Drive" variant

- Add **Ask for Input** (Text, prompt "Where to?") and build the text
  `getting ready to drive and take me to [Provided Input]`.
- Optionally add **Get Current Location** and include it in the spoken summary.

## 4. HMAC option (stronger than a bearer token)

A bearer token is sent as-is; HMAC proves the body was not modified and limits replays.

1. In the Shortcut, add **Current Date** and **Format Date** as a Unix timestamp -> `ts`.
2. Compute `HMAC-SHA256(secret, ts + "." + body)`. Shortcuts has no built-in HMAC action, so use
   one of:
   - a **Run Script Over SSH** action to the host: `printf '%s' "$ts.$body" | openssl dgst -sha256 -hmac "$MILO_WEBHOOK_SECRET"`
   - a small helper endpoint you control that signs on your behalf (keep the secret server-side)
3. Send headers `X-Milo-Timestamp: <ts>` and `X-Milo-Signature: sha256=<hex>`.

Test signing on the host:

```bash
ts=$(date +%s); body='{"text":"prep Milo"}'
sig=$(printf '%s' "$ts.$body" | openssl dgst -sha256 -hmac "$MILO_WEBHOOK_SECRET" | awk '{print $2}')
curl -sS -X POST https://<your-endpoint>/milo \
  -H "Content-Type: application/json" -H "X-Milo-Timestamp: $ts" -H "X-Milo-Signature: sha256=$sig" \
  -d "$body"
```

## 5. Safety checklist

- Keep `execute`/`confirm` false in the Shortcut until you have reviewed many dry-run previews.
- Set `MILO_LAB_FORCE_DRY_RUN=1` on the server during development.
- Require confirmation on the phone for live writes: add **Show Alert** "Send to Milo for real?"
  with Cancel, and only set `confirm` true if the user taps OK.
- The daily wake budget in `guardrails.py` still applies to webhook-triggered live writes.
- Rotate the secret if a Shortcut is shared; never put the secret in a shared Shortcut link.
- Log requests (the lab writes `state/audit_log.jsonl`) and review them.
