#!/usr/bin/env python3
"""Throwaway-database tests. Never touches the real ideanara database.
Uses pgserver (bundled PostgreSQL) if available, else IDEANARA_TEST_DSN."""
import json, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def main():
    import pgserver
    tmp = tempfile.mkdtemp(prefix="ideanara-test-")
    srv = pgserver.get_server(os.path.join(tmp, "pgdata"))
    base = srv.get_uri()  # postgres db
    def mkdb(name):
        import psycopg
        with psycopg.connect(base, autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{name}"')
        from psycopg.conninfo import make_conninfo
        return make_conninfo(base, dbname=name)
    dsn1, dsn2 = mkdb("throwaway_a"), mkdb("throwaway_b")
    os.environ["IDEANARA_DSN"] = dsn1
    import app
    app.DSN = dsn1
    from psycopg.rows import dict_row
    import psycopg
    c = psycopg.connect(dsn1, row_factory=dict_row); app.init_db(c)

    # 1 capture/edit/search
    a = app.capture(c, "A garden shed that folds flat")
    b = app.capture(c, "Solar kettle for camping")
    app.edit(c, a, "A garden shed that folds flat and locks")
    assert [r["id"] for r in app.search(c, "shed")] == [a], "search"
    print("PASS 1 capture, edit, search")

    # 2 previous version unchanged/retrievable
    vs = app.versions(c, a)
    assert len(vs) == 2 and vs[0]["text"] == "A garden shed that folds flat"
    print("PASS 2 previous version unchanged and retrievable")

    # 3 removed tag/link remain in history
    app.add_tag(c, a, "garden"); app.add_link(c, a, b)
    app.remove_tag(c, a, "garden"); app.remove_link(c, a, b)
    assert app.tags_of(c, a) == [] and app.links_of(c, a) == []
    assert app.tags_of(c, a, True)[0]["removed_at"] is not None
    assert app.links_of(c, a, True)[0]["removed_at"] is not None
    kinds = [e["kind"] for e in app.events(c, a)]
    assert "tag_removed" in kinds and "link_removed" in kinds
    print("PASS 3 removed tag and link remain in history")

    # 5 exports contain history (before backup so both checked on same data)
    md = app.export_markdown(c); js = json.dumps(app.export_data(c))
    assert "folds flat" in md and "Version 1" in md and "(removed)" in md
    assert "Solar kettle" in js and json.loads(js)["ideas"][0]["versions"][0]["text"].endswith("folds flat")
    print("PASS 5 Markdown and JSON exports contain history")

    # 4 backup -> restore into empty database, compare
    bindir = os.path.join(os.path.dirname(pgserver.__file__), "pginstall", "bin")
    dump = os.path.join(tmp, "backup.dump")
    subprocess.run([os.path.join(bindir, "pg_dump"), "-Fc", "-d", dsn1, "-f", dump], check=True)
    subprocess.run([os.path.join(bindir, "pg_restore"), "-d", dsn2, dump], check=True)
    c2 = psycopg.connect(dsn2, row_factory=dict_row)
    for t in ["ideas", "idea_versions", "tags", "idea_tags", "links", "events"]:
        n1 = c.execute(f"SELECT count(*) n FROM {t}").fetchone()["n"]
        n2 = c2.execute(f"SELECT count(*) n FROM {t}").fetchone()["n"]
        assert n1 == n2, (t, n1, n2)
    assert app.versions(c2, a)[0]["text"] == "A garden shed that folds flat"
    print("PASS 4 backup restores into empty database with matching records")
    print("ALL TESTS PASSED")

if __name__ == "__main__":
    main()
