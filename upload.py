#!/usr/bin/env python3
"""A small web page for adding and removing ornament photos from a phone.

Run it on the Pi, then open http://<pi-name>.local:8000 in the phone's
browser (the phone must be on the same Wi-Fi). Photos go into the same
folder slideshow.py watches, so they appear on the screen automatically.

Uses only the Python standard library.
"""

import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

# ---- Settings -------------------------------------------------------------
IMAGE_DIR = Path.home() / "screen-images"
PORT = 8000
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
# ---------------------------------------------------------------------------

EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}
CONTENT_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".bmp": "image/bmp", ".gif": "image/gif", ".webp": "image/webp",
}

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ornament photos</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 24px 16px 48px;
    font: 16px/1.4 system-ui, -apple-system, sans-serif;
    background: #10201a; color: #f3efe6;
  }
  main { max-width: 520px; margin: 0 auto; }
  h1 { font-size: 1.4rem; margin: 0 0 4px; }
  p.sub { margin: 0 0 20px; color: #a9b8ae; font-size: .95rem; }
  label.add {
    display: block; padding: 16px; border-radius: 14px; text-align: center;
    background: #c8402f; color: #fff; font-weight: 600; font-size: 1.05rem;
    cursor: pointer;
  }
  label.add:active { background: #a83324; }
  label.add.busy { background: #5b6b62; pointer-events: none; }
  input[type=file] { position: absolute; left: -9999px; }
  #status { min-height: 1.4em; margin: 12px 0 20px; color: #a9b8ae; font-size: .95rem; }
  #status.error { color: #ff9c8c; }
  #grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 20px 16px; }
  figure { margin: 0; text-align: center; }
  figure img {
    width: 100%; aspect-ratio: 1; object-fit: cover; border-radius: 50%;
    border: 3px solid #d8b560; background: #000; display: block;
  }
  figure button {
    margin-top: 8px; padding: 8px 14px; border-radius: 999px;
    border: 1px solid #4a5d52; background: none; color: #f3efe6; font: inherit;
    font-size: .9rem; cursor: pointer;
  }
  #empty { color: #a9b8ae; text-align: center; padding: 32px 0; }
</style>
</head>
<body>
<main>
  <h1>Ornament photos</h1>
  <p class="sub">Photos are cropped to a circle from the centre, as shown.</p>

  <label class="add" id="add">
    Add photos
    <input type="file" id="picker" accept="image/*" multiple>
  </label>
  <div id="status" role="status"></div>

  <div id="grid"></div>
  <div id="empty" hidden>No photos yet. The screen stays black until you add one.</div>
</main>

<script>
const picker = document.getElementById('picker');
const addButton = document.getElementById('add');
const statusLine = document.getElementById('status');
const grid = document.getElementById('grid');
const empty = document.getElementById('empty');
const TARGET = 480;   // the screen is 240px; 480 leaves room to spare

function say(text, isError) {
  statusLine.textContent = text;
  statusLine.className = isError ? 'error' : '';
}

// Shrink the photo in the browser before sending. The Pi Zero is slow at
// opening full-size camera photos, and this also turns iPhone HEIC into JPEG.
function shrink(file) {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, TARGET / Math.min(img.naturalWidth, img.naturalHeight));
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(img.naturalWidth * scale);
      canvas.height = Math.round(img.naturalHeight * scale);
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      canvas.toBlob((blob) => {
        const name = file.name.replace(/\.[^.]*$/, '') + '.jpg';
        resolve(blob ? { blob, name } : { blob: file, name: file.name });
      }, 'image/jpeg', 0.9);
    };
    img.onerror = () => {          // browser can't open it; send it untouched
      URL.revokeObjectURL(url);
      resolve({ blob: file, name: file.name });
    };
    img.src = url;
  });
}

picker.addEventListener('change', async () => {
  const files = [...picker.files];
  if (!files.length) return;
  addButton.classList.add('busy');
  let failed = 0;
  for (let i = 0; i < files.length; i++) {
    say(`Sending ${i + 1} of ${files.length}…`);
    try {
      const { blob, name } = await shrink(files[i]);
      const res = await fetch('/upload?name=' + encodeURIComponent(name), { method: 'POST', body: blob });
      if (!res.ok) throw new Error(await res.text());
    } catch (err) {
      failed++;
    }
  }
  picker.value = '';
  addButton.classList.remove('busy');
  const sent = files.length - failed;
  if (failed) say(`Added ${sent}; ${failed} couldn't be added (not a supported image?).`, true);
  else say(sent === 1 ? 'Added 1 photo.' : `Added ${sent} photos.`);
  refresh();
});

async function remove(name) {
  if (!confirm('Remove this photo from the ornament?')) return;
  const res = await fetch('/delete?name=' + encodeURIComponent(name), { method: 'POST' });
  say(res.ok ? 'Photo removed.' : "Couldn't remove that photo.", !res.ok);
  refresh();
}

async function refresh() {
  let names = [];
  try {
    names = await (await fetch('/list')).json();
  } catch (err) {
    say("Can't reach the ornament. Is it switched on?", true);
    return;
  }
  grid.replaceChildren(...names.map((name) => {
    const figure = document.createElement('figure');
    const img = document.createElement('img');
    img.src = '/img/' + encodeURIComponent(name);
    img.alt = '';
    img.loading = 'lazy';
    const button = document.createElement('button');
    button.textContent = 'Remove';
    button.onclick = () => remove(name);
    figure.append(img, button);
    return figure;
  }));
  empty.hidden = names.length > 0;
}

refresh();
</script>
</body>
</html>
"""


def list_images():
    return sorted(
        (p.name for p in IMAGE_DIR.iterdir()
         if p.is_file() and p.suffix.lower() in EXTENSIONS
         and not p.name.startswith(".")),
        key=str.lower,
    )


def existing_image(name):
    """The path for a name from the browser, only if it's one of our images."""
    if name in list_images():       # exact match against the folder: no ../ tricks
        return IMAGE_DIR / name
    return None


def new_filename(original):
    """A safe, unique filename that sorts in upload order.

    Its hidden .part file is created here, which reserves the name: two
    uploads arriving in the same second can't be given the same one.
    """
    original = Path(original.replace("\\", "/")).name
    suffix = Path(original).suffix.lower()
    if suffix not in EXTENSIONS:
        return None
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(original).stem).strip("_")[:40] or "photo"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for n in range(1000):
        name = f"{stamp}-{n:03d}-{stem}{suffix}"
        temp = IMAGE_DIR / f".{name}.part"
        try:
            open(temp, "xb").close()        # fails if another upload holds it
        except FileExistsError:
            continue
        if (IMAGE_DIR / name).exists():     # checked while holding the .part
            temp.unlink()
            continue
        return name
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "OrnamentUpload"

    def reply(self, code, body=b"", content_type="text/plain; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self.reply(200, PAGE, "text/html; charset=utf-8")
        elif path == "/list":
            self.reply(200, json.dumps(list_images()), "application/json")
        elif path.startswith("/img/"):
            image = existing_image(unquote(path[len("/img/"):]))
            if image is None:
                self.reply(404, "Not found")
            else:
                self.reply(200, image.read_bytes(), CONTENT_TYPES[image.suffix.lower()])
        else:
            self.reply(404, "Not found")

    def do_POST(self):
        url = urlparse(self.path)
        name = parse_qs(url.query).get("name", [""])[0]
        if url.path == "/upload":
            self.upload(name)
        elif url.path == "/delete":
            image = existing_image(name)
            if image is None:
                self.reply(404, "Not found")
            else:
                image.unlink()
                print(f"Removed {name}", flush=True)
                self.reply(200, "Removed")
        else:
            self.reply(404, "Not found")

    def upload(self, original_name):
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self.reply(411, "Missing length")
        if not 0 < length <= MAX_UPLOAD_BYTES:
            self.close_connection = True
            return self.reply(413, "File is empty or too large")
        name = new_filename(original_name)
        if name is None:
            self.close_connection = True
            return self.reply(415, "Not a supported image type")

        # Write under a hidden temporary name, then rename, so the slideshow
        # never sees a half-written file.
        temp = IMAGE_DIR / f".{name}.part"
        try:
            remaining = length
            with open(temp, "wb") as out:
                while remaining:
                    chunk = self.rfile.read(min(remaining, 64 * 1024))
                    if not chunk:
                        raise ConnectionError("upload cut short")
                    out.write(chunk)
                    remaining -= len(chunk)
            temp.rename(IMAGE_DIR / name)
        except Exception as exc:
            temp.unlink(missing_ok=True)
            self.close_connection = True
            return self.reply(400, f"Upload failed: {exc}")
        print(f"Added {name}", flush=True)
        self.reply(200, name)

    def log_message(self, *args):
        pass                        # keep the service log to adds and removes


def main():
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Photo page running on port {PORT}, saving to {IMAGE_DIR}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
