#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.64.0"]
# ///
"""drive_web.py — Google Drive's own API, called from inside her signed-in Drive tab (the publish browser profile), so no OAuth app,
no API key of ours and no Claude connector is needed (2026-10-17: the terminal `claude` moved to an account without the Google Drive
connector, so lesson_doc.py's connector upload stopped working).

How: drive.google.com's page carries Google's public web key (AIza…) and the SAPISID cookie; a request to clients6.google.com with
`Authorization: SAPISIDHASH <ts>_<sha1(ts SAPISID origin)>` is the same request Drive's own web app makes. Only clients6 answers
(www.googleapis.com wants OAuth). Nothing here changes a setting or grants a permission: it uploads, reads and lists like her own tab.

    with Drive() as d:                                   # or Drive(page=<an open page of the publish profile>)
        fid = d.upload("x.docx", "Lesson name", parent=FOLDER, convert_to="application/vnd.google-apps.document")
        text = d.export(fid, "text/plain").decode()

    uv run workflows/drive_web.py ls <folderId>          # quick check: the files in a folder
"""
import base64, json, re, sys
from pathlib import Path

PROFILE = Path.home() / ".cache/video-editor/publish-profile"
CHROME = Path("/Applications/Google Chrome.app")
API = "https://clients6.google.com"

# A big file (a finished video) cannot cross into the page as ONE base64 argument: a 152 MB final closed the page
# ("Target page closed", 2026-10-30). It goes over in 8 MB pieces kept in the page, then one multipart request
# builds its Blob from the pieces (no single giant string anywhere).
_JS_PIECE = """([i, b64]) => { (window.__dw = window.__dw || [])[i] = Uint8Array.from(atob(b64), c => c.charCodeAt(0)); return i; }"""
_JS_SEND = """async ([key, method, url, meta, ctype]) => {
  const sap = document.cookie.match(/(?:^|; )SAPISID=([^;]+)/);
  if (!sap) return {status: 0, body: 'signed out: no SAPISID cookie on drive.google.com'};
  const ts = Math.floor(Date.now() / 1000);
  const dig = await crypto.subtle.digest('SHA-1', new TextEncoder().encode(`${ts} ${sap[1]} ${location.origin}`));
  const hex = [...new Uint8Array(dig)].map(b => b.toString(16).padStart(2, '0')).join('');
  const headers = {'Authorization': `SAPISIDHASH ${ts}_${hex}`, 'X-Goog-AuthUser': '0'};
  const fd = new FormData();
  fd.append('metadata', new Blob([JSON.stringify(meta)], {type: 'application/json; charset=UTF-8'}));
  fd.append('file', new Blob(window.__dw || [], {type: ctype}));
  window.__dw = [];
  const r = await fetch(url + (url.includes('?') ? '&' : '?') + 'key=' + key, {method, credentials: 'include', headers, body: fd});
  return {status: r.status, body: await r.text()};
}"""
BIG = 20_000_000          # bytes: above this, upload() / replace() send the file in pieces
PIECE = 8 * 1024 * 1024
GDOC = "application/vnd.google-apps.document"
FOLDER = "application/vnd.google-apps.folder"

_JS = """async ([key, method, url, meta, b64, ctype, asText]) => {
  const sap = document.cookie.match(/(?:^|; )SAPISID=([^;]+)/);
  if (!sap) return {status: 0, body: 'signed out: no SAPISID cookie on drive.google.com'};
  const ts = Math.floor(Date.now() / 1000);
  const dig = await crypto.subtle.digest('SHA-1', new TextEncoder().encode(`${ts} ${sap[1]} ${location.origin}`));
  const hex = [...new Uint8Array(dig)].map(b => b.toString(16).padStart(2, '0')).join('');
  const headers = {'Authorization': `SAPISIDHASH ${ts}_${hex}`, 'X-Goog-AuthUser': '0'};
  let body;
  if (b64 !== null) {                                       // multipart upload: metadata JSON + the file's bytes
    const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    const fd = new FormData();
    fd.append('metadata', new Blob([JSON.stringify(meta)], {type: 'application/json; charset=UTF-8'}));
    fd.append('file', new Blob([bytes], {type: ctype}));
    body = fd;
  } else if (meta !== null) {
    headers['Content-Type'] = 'application/json'; body = JSON.stringify(meta);
  }
  const r = await fetch(url + (url.includes('?') ? '&' : '?') + 'key=' + key, {method, credentials: 'include', headers, body});
  if (asText) return {status: r.status, body: await r.text()};
  const buf = new Uint8Array(await r.arrayBuffer());
  let s = ''; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return {status: r.status, b64: btoa(s)};
}"""


class DriveError(RuntimeError):
    pass


class Drive:
    def __init__(self, page=None, headless=True):
        self._own = page is None
        self._pw = self._ctx = None
        if self._own:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
            kw = dict(user_data_dir=str(PROFILE), headless=headless, args=["--disable-blink-features=AutomationControlled"],
                      ignore_default_args=["--enable-automation"])
            if CHROME.exists():
                kw["channel"] = "chrome"
            self._ctx = self._pw.chromium.launch_persistent_context(**kw)
            page = self._ctx.new_page()
        self.page = page
        for k in range(3):                                   # Drive's first load can take > 20 s (the publish browser's default timeout)
            try:
                self.page.goto("https://drive.google.com/drive/my-drive", wait_until="domcontentloaded", timeout=60_000); break
            except Exception:
                if k == 2:
                    raise
                self.page.wait_for_timeout(5000)
        self.page.wait_for_timeout(4000)
        if "accounts.google.com" in self.page.url:
            raise DriveError("the publish profile is signed out of Google Drive (open skool-publish.py --login once)")
        self.key = self._find_key()

    def _find_key(self):
        for k in dict.fromkeys(re.findall(r"AIza[0-9A-Za-z_\-]{35}", self.page.content())):
            r = self.page.evaluate(_JS, [k, "GET", f"{API}/drive/v3/about?fields=user(emailAddress)", None, None, None, True])
            if r["status"] == 200:
                self.user = json.loads(r["body"])["user"]["emailAddress"]
                return k
        raise DriveError("no web key on the Drive page answered (Drive changed its page?)")

    def _call(self, method, path, meta=None, data=None, ctype=None, as_text=True):
        b64 = base64.b64encode(data).decode() if data is not None else None
        r = self.page.evaluate(_JS, [self.key, method, API + path, meta, b64, ctype, as_text])
        if not 200 <= r["status"] < 300:
            raise DriveError(f"{method} {path.split('?')[0]} -> {r['status']}: {(r.get('body') or '')[:300]}")
        return r

    def _call_big(self, method, path, meta, path_on_disk, ctype):
        self.page.evaluate("() => { window.__dw = []; }")
        with open(path_on_disk, "rb") as f:
            i = 0
            while chunk := f.read(PIECE):
                self.page.evaluate(_JS_PIECE, [i, base64.b64encode(chunk).decode()])
                i += 1
        r = self.page.evaluate(_JS_SEND, [self.key, method, API + path, meta, ctype])
        if not 200 <= r["status"] < 300:
            raise DriveError(f"{method} {path.split('?')[0]} -> {r['status']}: {(r.get('body') or '')[:300]}")
        return r

    def json(self, method, path, meta=None):
        return json.loads(self._call(method, path, meta)["body"] or "{}")

    def upload(self, path, name, parent=None, convert_to=None, mime=None):
        """a local file into Drive; convert_to=GDOC makes Drive convert it (a .docx -> a Google Doc). Returns the new file id."""
        meta = {"name": name}
        if parent:
            meta["parents"] = [parent]
        if convert_to:
            meta["mimeType"] = convert_to
        mime = mime or ("application/vnd.openxmlformats-officedocument.wordprocessingml.document" if str(path).endswith(".docx") else "application/octet-stream")
        up = "/upload/drive/v3/files?uploadType=multipart&supportsAllDrives=true&fields=id,name,mimeType"
        r = (self._call_big("POST", up, meta, path, mime) if Path(path).stat().st_size > BIG
             else self._call("POST", up, meta, Path(path).read_bytes(), mime))
        d = json.loads(r["body"])
        if convert_to and d.get("mimeType") != convert_to:
            raise DriveError(f"uploaded but not converted: {d}")
        return d["id"]

    def replace(self, file_id, path, mime=None):
        """new content for an existing file, same id and link (a .docx onto a Google Doc is converted again, Drive keeps the old revision)"""
        mime = mime or ("application/vnd.openxmlformats-officedocument.wordprocessingml.document" if str(path).endswith(".docx") else "application/octet-stream")
        up = f"/upload/drive/v3/files/{file_id}?uploadType=multipart&supportsAllDrives=true&fields=id,mimeType"
        r = (self._call_big("PATCH", up, {}, path, mime) if Path(path).stat().st_size > BIG
             else self._call("PATCH", up, {}, Path(path).read_bytes(), mime))
        return json.loads(r["body"])["id"]

    def rename(self, file_id, name):
        """a new name, same id and link"""
        return self.json("PATCH", f"/drive/v3/files/{file_id}?supportsAllDrives=true&fields=id,name", {"name": name})

    def trash(self, file_id):
        """to Drive's trash (recoverable for 30 days), never a delete"""
        return self.json("PATCH", f"/drive/v3/files/{file_id}?supportsAllDrives=true&fields=id,trashed", {"trashed": True})

    def export(self, file_id, fmt):
        """a Google Doc exported as bytes, fmt = txt / docx / html / pdf. clients6 refuses content downloads («Request unsafe for
        trusted domain»), so this is the Doc's own export URL, fetched with the profile's cookies like a click on File > Download."""
        r = self.page.context.request.get(f"https://docs.google.com/document/d/{file_id}/export?format={fmt}", timeout=60_000)
        if r.status != 200 or "text/html" in r.headers.get("content-type", "") and fmt != "html":
            raise DriveError(f"export {fmt} of {file_id} -> {r.status} {r.headers.get('content-type')}")
        return r.body()

    def ls(self, folder, fields="id,name,mimeType,modifiedTime"):
        q = f"'{folder}' in parents and trashed=false"
        return self.json("GET", f"/drive/v3/files?q={_q(q)}&fields=files({fields})&pageSize=200&orderBy=name")["files"]

    def find(self, name, parent):
        q = f"name='{name.replace(chr(39), chr(92) + chr(39))}' and '{parent}' in parents and trashed=false"
        return self.json("GET", f"/drive/v3/files?q={_q(q)}&fields=files(id,name,mimeType)")["files"]

    def folder(self, name, parent="root"):
        """the folder <name> under <parent>, made if missing; returns its id"""
        hit = [f for f in self.find(name, parent) if f["mimeType"] == FOLDER]
        return hit[0]["id"] if hit else self.json("POST", "/drive/v3/files?fields=id", {"name": name, "mimeType": FOLDER, "parents": [parent]})["id"]

    def meta(self, file_id, fields="id,name,mimeType,parents,webViewLink,permissions(type,role)"):
        return self.json("GET", f"/drive/v3/files/{file_id}?fields={fields}&supportsAllDrives=true")

    def close(self):
        if self._own:
            self._ctx.close(); self._pw.stop()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _q(s):
    from urllib.parse import quote
    return quote(s, safe="")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "ls":
        with Drive() as d:
            print(json.dumps(d.ls(sys.argv[2]), indent=1))
    else:
        sys.exit(__doc__)
