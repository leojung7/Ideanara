#!/usr/bin/env python3
"""Ideanara Alpha 1 — disposable, local-only idea capture.
Plain PostgreSQL, one login, stdlib HTTP server bound to 127.0.0.1.
No external network requests. Append-only history."""
import html, json, os, secrets, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
import psycopg
from psycopg.rows import dict_row

DSN = os.environ.get("IDEANARA_DSN", "dbname=ideanara user=ideanara host=127.0.0.1 port=5432")
PORT = int(os.environ.get("IDEANARA_PORT", "8765"))
CSRF_TOKEN = secrets.token_urlsafe(32)  # per-process; forms must echo it
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS ideas(
  id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS idea_versions(
  id BIGSERIAL PRIMARY KEY, idea_id BIGINT NOT NULL REFERENCES ideas(id),
  version_no INT NOT NULL, text TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE(idea_id, version_no));
CREATE TABLE IF NOT EXISTS tags(
  id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS idea_tags(
  id BIGSERIAL PRIMARY KEY, idea_id BIGINT NOT NULL REFERENCES ideas(id),
  tag_id BIGINT NOT NULL REFERENCES tags(id),
  added_at TIMESTAMPTZ NOT NULL DEFAULT now(), removed_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS links(
  id BIGSERIAL PRIMARY KEY, from_idea BIGINT NOT NULL REFERENCES ideas(id),
  to_idea BIGINT NOT NULL REFERENCES ideas(id),
  added_at TIMESTAMPTZ NOT NULL DEFAULT now(), removed_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS events(
  id BIGSERIAL PRIMARY KEY, idea_id BIGINT REFERENCES ideas(id),
  kind TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now());
"""

def conn():
    return psycopg.connect(DSN, row_factory=dict_row)

def init_db(c):
    c.execute(SCHEMA); c.commit()

def log(c, idea_id, kind, detail=""):
    c.execute("INSERT INTO events(idea_id,kind,detail) VALUES(%s,%s,%s)", (idea_id, kind, detail))

def capture(c, text):
    text = text.strip()
    if not text: raise ValueError("Idea text is required.")
    iid = c.execute("INSERT INTO ideas DEFAULT VALUES RETURNING id").fetchone()["id"]
    c.execute("INSERT INTO idea_versions(idea_id,version_no,text) VALUES(%s,1,%s)", (iid, text))
    log(c, iid, "captured"); c.commit(); return iid

def edit(c, iid, text):
    text = text.strip()
    if not text: raise ValueError("Idea text is required.")
    n = c.execute("SELECT COALESCE(MAX(version_no),0)+1 AS n FROM idea_versions WHERE idea_id=%s", (iid,)).fetchone()["n"]
    c.execute("INSERT INTO idea_versions(idea_id,version_no,text) VALUES(%s,%s,%s)", (iid, n, text))
    log(c, iid, "edited", f"version {n}"); c.commit(); return n

def current(c, iid):
    return c.execute("SELECT * FROM idea_versions WHERE idea_id=%s ORDER BY version_no DESC LIMIT 1", (iid,)).fetchone()

def versions(c, iid):
    return c.execute("SELECT * FROM idea_versions WHERE idea_id=%s ORDER BY version_no", (iid,)).fetchall()

def search(c, q=""):
    rows = c.execute("""SELECT i.id, v.text, v.version_no FROM ideas i
      JOIN LATERAL (SELECT * FROM idea_versions WHERE idea_id=i.id ORDER BY version_no DESC LIMIT 1) v ON true
      WHERE %s='' OR v.text ILIKE '%%'||%s||'%%'
         OR EXISTS (SELECT 1 FROM idea_tags it JOIN tags t ON t.id=it.tag_id
                    WHERE it.idea_id=i.id AND it.removed_at IS NULL AND t.name ILIKE '%%'||%s||'%%')
      ORDER BY i.id DESC""", (q, q, q)).fetchall()
    return rows

def add_tag(c, iid, name):
    name = name.strip().lower()
    if not name: return
    tid = c.execute("INSERT INTO tags(name) VALUES(%s) ON CONFLICT(name) DO UPDATE SET name=EXCLUDED.name RETURNING id", (name,)).fetchone()["id"]
    if not c.execute("SELECT 1 FROM idea_tags WHERE idea_id=%s AND tag_id=%s AND removed_at IS NULL", (iid, tid)).fetchone():
        c.execute("INSERT INTO idea_tags(idea_id,tag_id) VALUES(%s,%s)", (iid, tid))
        log(c, iid, "tag_added", name)
    c.commit()

def remove_tag(c, iid, name):
    c.execute("""UPDATE idea_tags SET removed_at=now() WHERE idea_id=%s AND removed_at IS NULL
                 AND tag_id=(SELECT id FROM tags WHERE name=%s)""", (iid, name.strip().lower()))
    log(c, iid, "tag_removed", name.strip().lower()); c.commit()

def tags_of(c, iid, include_removed=False):
    q = """SELECT t.name, it.added_at, it.removed_at FROM idea_tags it JOIN tags t ON t.id=it.tag_id
           WHERE it.idea_id=%s""" + ("" if include_removed else " AND it.removed_at IS NULL") + " ORDER BY it.id"
    return c.execute(q, (iid,)).fetchall()

def add_link(c, a, b):
    if a == b: raise ValueError("An idea cannot link to itself.")
    if not c.execute("SELECT 1 FROM links WHERE from_idea=%s AND to_idea=%s AND removed_at IS NULL", (a, b)).fetchone():
        c.execute("INSERT INTO links(from_idea,to_idea) VALUES(%s,%s)", (a, b))
        log(c, a, "link_added", f"to idea {b}")
    c.commit()

def remove_link(c, a, b):
    c.execute("UPDATE links SET removed_at=now() WHERE from_idea=%s AND to_idea=%s AND removed_at IS NULL", (a, b))
    log(c, a, "link_removed", f"to idea {b}"); c.commit()

def links_of(c, iid, include_removed=False):
    q = "SELECT * FROM links WHERE (from_idea=%s OR to_idea=%s)" + ("" if include_removed else " AND removed_at IS NULL") + " ORDER BY id"
    return c.execute(q, (iid, iid)).fetchall()

def events(c, iid=None):
    if iid: return c.execute("SELECT * FROM events WHERE idea_id=%s ORDER BY id", (iid,)).fetchall()
    return c.execute("SELECT * FROM events ORDER BY id DESC LIMIT 200").fetchall()

def export_data(c):
    out = {"ideas": []}
    for r in c.execute("SELECT * FROM ideas ORDER BY id").fetchall():
        iid = r["id"]
        out["ideas"].append({
            "id": iid, "created_at": str(r["created_at"]),
            "versions": [{**v, "created_at": str(v["created_at"])} for v in versions(c, iid)],
            "tags": [{**t, "added_at": str(t["added_at"]), "removed_at": str(t["removed_at"]) if t["removed_at"] else None} for t in tags_of(c, iid, True)],
            "links": [{**l, "added_at": str(l["added_at"]), "removed_at": str(l["removed_at"]) if l["removed_at"] else None} for l in links_of(c, iid, True)],
            "events": [{**e, "created_at": str(e["created_at"])} for e in events(c, iid)]})
    return out

def export_markdown(c):
    d = export_data(c); lines = ["# Ideanara export", ""]
    for i in d["ideas"]:
        lines += [f"## Idea {i['id']} (created {i['created_at']})", ""]
        for v in i["versions"]:
            lines += [f"### Version {v['version_no']} — {v['created_at']}", "", v["text"], ""]
        if i["tags"]:
            lines.append("Tags: " + ", ".join(t["name"] + (" (removed)" if t["removed_at"] else "") for t in i["tags"]) + "\n")
        if i["links"]:
            lines.append("Links: " + ", ".join(f"{l['from_idea']}->{l['to_idea']}" + (" (removed)" if l["removed_at"] else "") for l in i["links"]) + "\n")
        lines.append("Events:")
        lines += [f"- {e['created_at']} {e['kind']} {e['detail']}" for e in i["events"]] + [""]
    return "\n".join(lines)

PAGE = """<!doctype html><meta charset=utf-8><title>Ideanara</title>
<style>body{font-family:system-ui;max-width:760px;margin:2rem auto;padding:0 1rem}
textarea{width:100%} .idea{border:1px solid #ccc;border-radius:8px;padding:.7rem;margin:.7rem 0}
small{color:#555}</style><h1>Ideanara</h1>__BODY__"""

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_html(self, body):
        b = PAGE.replace("__BODY__", body).replace("__CSRF__", CSRF_TOKEN).encode(); self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(b)
    def redirect(self, to="/"):
        self.send_response(303); self.send_header("Location", to); self.end_headers()
    def form(self):
        n = int(self.headers.get("Content-Length", 0))
        return {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
    def host_ok(self):
        return (self.headers.get("Host", "").rsplit(":", 1)[0].strip("[]").lower() in ALLOWED_HOSTS)
    def do_GET(self):
        if not self.host_ok():
            self.send_response(403); self.end_headers(); return
        u = urlparse(self.path); q = parse_qs(u.query).get("q", [""])[0]
        with conn() as c:
            if u.path == "/export.md":
                b = export_markdown(c).encode(); self.send_response(200)
                self.send_header("Content-Type", "text/markdown"); self.send_header("Content-Disposition", "attachment; filename=ideanara-export.md")
                self.end_headers(); self.wfile.write(b); return
            if u.path == "/export.json":
                b = json.dumps(export_data(c), indent=2).encode(); self.send_response(200)
                self.send_header("Content-Type", "application/json"); self.send_header("Content-Disposition", "attachment; filename=ideanara-export.json")
                self.end_headers(); self.wfile.write(b); return
            if u.path.startswith("/idea/"):
                iid = int(u.path.split("/")[2]); cur = current(c, iid)
                if cur is None:
                    self.send_html(f"<p>Idea {iid} not found.</p><p><a href='/'>Back</a></p>"); return
                body = f"<p><a href='/'>← all ideas</a></p><h2>Idea {iid}</h2><p>{html.escape(cur['text'])}</p>"
                body += f"""<form method=post action=/edit><input type=hidden name=csrf value='__CSRF__'><input type=hidden name=id value={iid}>
                  <textarea name=text rows=4>{html.escape(cur['text'])}</textarea><br><button>Save new version</button></form>"""
                body += "<h3>Tags</h3>" + "".join(
                    f"<form method=post action=/tag/remove style='display:inline'><input type=hidden name=csrf value='__CSRF__'><input type=hidden name=id value={iid}>"
                    f"<input type=hidden name=name value='{html.escape(t['name'])}'><button>{html.escape(t['name'])} ✕</button></form> "
                    for t in tags_of(c, iid))
                body += f"""<form method=post action=/tag/add><input type=hidden name=csrf value='__CSRF__'><input type=hidden name=id value={iid}>
                  <input name=name placeholder='new tag'><button>Add tag</button></form>"""
                body += "<h3>Links</h3>" + "".join(
                    f"<p>#{l['from_idea']} → <a href='/idea/{l['to_idea']}'>#{l['to_idea']}</a> "
                    f"<form method=post action=/link/remove style='display:inline'><input type=hidden name=csrf value='__CSRF__'><input type=hidden name=id value={iid}>"
                    f"<input type=hidden name=other value={l['to_idea'] if l['from_idea']==iid else l['from_idea']}><button>remove</button></form></p>"
                    for l in links_of(c, iid))
                body += f"""<form method=post action=/link/add><input type=hidden name=csrf value='__CSRF__'><input type=hidden name=id value={iid}>
                  <input name=other type=number placeholder='idea number'><button>Link</button></form>"""
                body += "<h3>History</h3>" + "".join(
                    f"<div class=idea><small>Version {v['version_no']} · {v['created_at']}</small><p>{html.escape(v['text'])}</p></div>"
                    for v in reversed(versions(c, iid)))
                body += "<h3>Events</h3>" + "".join(f"<p><small>{e['created_at']}</small> {e['kind']} {html.escape(e['detail'])}</p>" for e in events(c, iid))
                self.send_html(body); return
            body = """<form method=post action=/capture><input type=hidden name=csrf value='__CSRF__'><textarea name=text rows=3
              placeholder='Type an idea. Only the text is required.'></textarea><br>
              <button>Save idea</button></form>
              <form method=get><input name=q placeholder='Search text or tag' value='%s'><button>Search</button></form>
              <p><a href=/export.md>Export Markdown</a> · <a href=/export.json>Export JSON</a></p>""" % html.escape(q)
            for r in search(c, q):
                tg = ", ".join(t["name"] for t in tags_of(c, r["id"]))
                body += (f"<div class=idea><a href='/idea/{r['id']}'>#{r['id']}</a> "
                         f"{html.escape(r['text'][:300])}<br><small>v{r['version_no']} {html.escape(tg)}</small></div>")
            self.send_html(body)
    def do_POST(self):
        if not self.host_ok():
            self.send_response(403); self.end_headers(); return
        f = self.form()
        if not secrets.compare_digest(f.get("csrf", ""), CSRF_TOKEN):
            self.send_response(403); self.end_headers()
            self.wfile.write(b"Forbidden: bad or missing CSRF token."); return
        with conn() as c:
            try:
                if self.path == "/capture": iid = capture(c, f.get("text", "")); self.redirect(f"/idea/{iid}")
                elif self.path == "/edit": edit(c, int(f["id"]), f.get("text", "")); self.redirect(f"/idea/{f['id']}")
                elif self.path == "/tag/add": add_tag(c, int(f["id"]), f.get("name", "")); self.redirect(f"/idea/{f['id']}")
                elif self.path == "/tag/remove": remove_tag(c, int(f["id"]), f.get("name", "")); self.redirect(f"/idea/{f['id']}")
                elif self.path == "/link/add": add_link(c, int(f["id"]), int(f["other"])); self.redirect(f"/idea/{f['id']}")
                elif self.path == "/link/remove":
                    a, b = int(f["id"]), int(f["other"])
                    remove_link(c, a, b); remove_link(c, b, a); self.redirect(f"/idea/{f['id']}")
                else: self.send_response(404); self.end_headers()
            except Exception as e:
                self.send_html(f"<p>Error: {html.escape(str(e))}</p><p><a href='/'>Back</a></p>")

if __name__ == "__main__":
    with conn() as c: init_db(c)
    print(f"Ideanara running at http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    HTTPServer(("127.0.0.1", PORT), H).serve_forever()
