# Ideanara Alpha 1 (disposable, local-only)

A simple private place to capture ideas. It runs only on your own computer,
stores everything in PostgreSQL on that computer, and makes no external
network requests. One user, no accounts to manage beyond one database login.

Features: capture (only the idea text is required), edit (every edit is a new
version; old versions are never overwritten), search, tags, links between
ideas, an event log, and export of everything including history as Markdown
or JSON. Removing a tag or link is recorded in history, not erased.

This is a disposable prototype. It is not production software and has no AI,
verdicts, grades, sharing, or multiple users.

## 1. Download the code

On GitHub, open this repository, click **Code → Download ZIP**, and
unzip it somewhere simple, e.g. `Documents\ideanara-alpha1` (Windows) or
`~/ideanara-alpha1` (Mac/Linux). Or, if you use Git:
`git clone https://github.com/leojung7/Ideanara.git`

## 2. Install what it needs (one time)

You need two free programs:

1. **Python 3.10 or newer** — https://www.python.org/downloads/
   (on Windows, tick "Add python.exe to PATH" during install).
2. **PostgreSQL 16 or newer** — https://www.postgresql.org/download/
   During install you will set a password for the `postgres` user. Remember it.

Then open a terminal (Windows: PowerShell; Mac: Terminal), go to the folder,
and run:

```
cd ideanara-alpha1
python -m venv .venv
.venv\Scripts\activate        (Windows)
source .venv/bin/activate     (Mac/Linux)
pip install -r requirements.txt
```

Create the database and its one login (you will be asked for the `postgres`
password you set during install). Pick your own password for `ideanara`
where shown:

```
psql -U postgres -h 127.0.0.1 -c "CREATE USER ideanara WITH PASSWORD 'choose-a-password';"
psql -U postgres -h 127.0.0.1 -c "CREATE DATABASE ideanara OWNER ideanara;"
```

Tell the app how to connect (same terminal; repeat in each new terminal, or
set it permanently in your system environment variables):

```
$env:IDEANARA_DSN = "dbname=ideanara user=ideanara password=choose-a-password host=127.0.0.1"   (Windows PowerShell)
export IDEANARA_DSN="dbname=ideanara user=ideanara password=choose-a-password host=127.0.0.1"     (Mac/Linux)
```

## 3. Start it

```
python app.py
```

Then open **http://127.0.0.1:8765** in your browser. The `127.0.0.1` address
means "this computer only" — other devices cannot connect, and forms carry a per-session token so websites you visit cannot write to it
can reach it.

## 4. Stop it

Click in the terminal window and press **Ctrl+C**. Your ideas stay saved in
the database.

## 5. Where the data is stored

- **Your ideas:** in the PostgreSQL database named `ideanara`, managed by
  PostgreSQL in its own data directory (chosen during PostgreSQL install).
  This is the one real database. Tests never use it.
- **Backups:** wherever you put them — make a folder such as
  `Documents\ideanara-backups` and keep backup files there, separate from
  the code folder.
- **Exports:** downloaded by your browser to your Downloads folder.
- Nothing personal is stored in the code folder, and the code folder is the
  only thing in GitHub.

## 6. Make a backup

```
pg_dump -h 127.0.0.1 -U ideanara -Fc -f ideanara-backup.dump ideanara
```

Move `ideanara-backup.dump` into your backups folder. Add the date to the
file name if you keep several, e.g. `ideanara-2027-01-15.dump`.

## 7. Restore a backup into an empty database

Restore always goes into a **new, empty** database — never over your real
one. First create the empty database, then restore into it:

```
psql -U postgres -h 127.0.0.1 -c "CREATE DATABASE ideanara_restored OWNER ideanara;"
pg_restore -h 127.0.0.1 -U ideanara -d ideanara_restored ideanara-backup.dump
```

To look at the restored copy, start the app with `dbname=ideanara_restored`
in `IDEANARA_DSN`. Your real `ideanara` database is untouched.

## 8. Export Markdown and JSON

With the app running, click **Export Markdown** or **Export JSON** on the
home page. The file downloads and contains every idea with its full version
history, tags (including removed ones), links, and events.

## Tests

```
pip install pgserver
python tests.py
```

Tests run in separate throwaway databases and never touch your real one.
They check capture/edit/search, old versions staying unchanged, removed
tags/links remaining in history, exports containing history, and a backup
restoring into an empty database with matching records.

## Known limitations

- Disposable prototype: no production security, no multiple users, no AI.
- Search is simple text/tag matching.
- If you forget the database password, reset it as the `postgres` user.
- Backups are manual — make one regularly and keep a copy elsewhere.
