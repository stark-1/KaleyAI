# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Couche SQLite de Kaley.

Un seul fichier SQLite contient :
  - messages   : le fil unique persistant (comme un contact humain)
  - tasks      : file de tâches avec reprise après arrêt
  - costs      : journal des dépenses LLM (alimente le garde-fou)
  - memory_*   : mémoire long terme indexée FTS5

Connexion partagée, thread-safe via un verrou — suffisant pour la boucle
asyncio (2-3 tâches parallèles) de la Phase 1.
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

_LOCK = threading.RLock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL,
    role       TEXT NOT NULL,            -- user | assistant | system | tool
    content    TEXT NOT NULL,
    meta       TEXT,                      -- JSON optionnel
    session_id INTEGER NOT NULL DEFAULT 1 -- fil de conversation (auto-session / /nouveau)
);

CREATE TABLE IF NOT EXISTS tasks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    title      TEXT NOT NULL,
    level      TEXT NOT NULL DEFAULT 'normal',   -- normal | urgent
    status     TEXT NOT NULL DEFAULT 'pending',  -- pending|in_progress|paused|completed|failed
    payload    TEXT,                              -- JSON: instructions
    result     TEXT,                              -- JSON: sortie
    iterations INTEGER NOT NULL DEFAULT 0,
    cost_usd   REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS costs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    model        TEXT NOT NULL,
    prompt_tok   INTEGER NOT NULL DEFAULT 0,
    completion_tok INTEGER NOT NULL DEFAULT 0,
    cost_usd     REAL NOT NULL DEFAULT 0,
    task_id      INTEGER,
    cache_hit    INTEGER NOT NULL DEFAULT 0
);

-- Mémoire long terme : table de stockage + index FTS5 synchronisé par triggers.
CREATE TABLE IF NOT EXISTS memory_entries (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    ts    TEXT NOT NULL,
    kind  TEXT NOT NULL DEFAULT 'note',   -- note | fact | learning | profile
    text  TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
    text,
    content='memory_entries',
    content_rowid='id'
);

CREATE TRIGGER IF NOT EXISTS memory_ai AFTER INSERT ON memory_entries BEGIN
    INSERT INTO memory_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS memory_ad AFTER DELETE ON memory_entries BEGIN
    INSERT INTO memory_fts(memory_fts, rowid, text) VALUES('delete', old.id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS memory_au AFTER UPDATE ON memory_entries BEGIN
    INSERT INTO memory_fts(memory_fts, rowid, text) VALUES('delete', old.id, old.text);
    INSERT INTO memory_fts(rowid, text) VALUES (new.id, new.text);
END;

CREATE TABLE IF NOT EXISTS reminders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    kind       TEXT NOT NULL,              -- date | cron | interval
    spec       TEXT NOT NULL,              -- ISO datetime | expr cron | secondes
    text       TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'active',  -- active | done | cancelled
    action     INTEGER NOT NULL DEFAULT 0,      -- 1 = EXÉCUTE la tâche à l'heure ; 0 = simple ping
    job_id     TEXT                              -- id du job APScheduler
);

-- Confirmations INTER-PROCESS (revue 16/08 bis) : un outil du process
-- téléphonie/dashboard pose sa question ici ; les boutons partent par HTTP ;
-- le clic est traité par le CERVEAU (handle_callback) qui écrit la réponse ;
-- le demandeur la lit en scrutant la ligne. Avant : confirm.ask hors cerveau
-- répondait « refusé » sans jamais rien demander à Tille.
CREATE TABLE IF NOT EXISTS confirmations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    question   TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending'   -- pending | yes | no
);

CREATE TABLE IF NOT EXISTS alerts (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    key  TEXT NOT NULL,
    ts   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_alerts_key ON alerts(key);

CREATE TABLE IF NOT EXISTS email_drafts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    to_addr    TEXT NOT NULL,
    subject    TEXT NOT NULL,
    body       TEXT NOT NULL,
    sent       INTEGER NOT NULL DEFAULT 0
);

-- Artefacts produits par Kaley (images, PDF, docs) : archivés sur disque pour
-- pouvoir y revenir plus tard (« reprends le PDF d'hier »).
CREATE TABLE IF NOT EXISTS artifacts (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL,
    kind      TEXT NOT NULL,            -- image | pdf | docx | xlsx | pptx
    filename  TEXT NOT NULL,
    path      TEXT NOT NULL,
    summary   TEXT,
    bytes_len INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_artifacts_ts ON artifacts(ts);

-- Suivi de disponibilité : un enregistrement par connecteur à chaque cycle de
-- health-check (heartbeat, def. 15 min). Alimente le tableau de bord santé
-- (sante.py / commande Telegram /sante). ok = 1/0, latency_ms = round-trip.
CREATE TABLE IF NOT EXISTS health_checks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL,
    category   TEXT NOT NULL,            -- mcp | systeme
    connector  TEXT NOT NULL,            -- clé stable (nom serveur MCP ou sous-système)
    ok         INTEGER NOT NULL,
    latency_ms INTEGER,
    detail     TEXT
);
CREATE INDEX IF NOT EXISTS idx_health_conn_ts ON health_checks(connector, ts);
CREATE INDEX IF NOT EXISTS idx_health_ts ON health_checks(ts);

CREATE TABLE IF NOT EXISTS activity_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    source  TEXT,            -- canal (telegram/sms/appel) ou job autonome (heartbeat/initiative/rappel/…)
    system  TEXT,            -- llm | google | web | browser | memory | mcp
    detail  TEXT,
    latency_ms INTEGER       -- durée de l'appel (LLM) si mesurée
);
CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity_log(ts);

-- Sous-agents convoqués (convoquer_agents) : suivi live pour le dashboard, partagé
-- entre le process cerveau (qui écrit) et le process dashboard (qui lit).
CREATE TABLE IF NOT EXISTS agent_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL,          -- running | done | failed
    batch       TEXT,                   -- lot d'une même convocation
    task        TEXT NOT NULL,          -- la sous-tâche
    result      TEXT,                   -- extrait du résultat
    source      TEXT                    -- qui a convoqué (telegram/kaley/…)
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_status ON agent_runs(status, id);

-- Registre d'AUTO-ÉVOLUTION : Kaley y CONSIGNE ses propositions de changement de son
-- propre code. Rien n'est appliqué automatiquement — le registre est exporté, relu par
-- Claude (relecteur senior), et les changements approuvés sont codés puis validés par Tille.
CREATE TABLE IF NOT EXISTS evolution_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    source       TEXT,                      -- qui propose (kaley/initiative/tille)
    title        TEXT NOT NULL,
    goal         TEXT NOT NULL,             -- objectif / problème résolu
    rationale    TEXT,                      -- pourquoi ce changement
    scope        TEXT,                      -- fichiers concernés (JSON list)
    diff         TEXT,                      -- patch proposé (optionnel, brouillon)
    tests        TEXT,                      -- résultat des tests si lancés
    status       TEXT NOT NULL DEFAULT 'proposed',  -- proposed|approved|rejected|applied|rolled_back
    reviewer     TEXT,                      -- claude|tille
    review_notes TEXT,
    reviewed_at  TEXT,
    applied_at   TEXT,
    commit_sha   TEXT
);
CREATE INDEX IF NOT EXISTS idx_evolution_status ON evolution_log(status, id);


-- Dernière valeur de télémétrie par appareil+alias (POST /sensors).
CREATE TABLE IF NOT EXISTS push_sensors (
    node       TEXT NOT NULL,
    alias      TEXT NOT NULL,
    value      REAL,
    unit       TEXT,
    text       TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (node, alias)
);

-- Suivi d'engagements : promesses de Tille (« je dois ») et attentes (« j'attends
-- de X »). Notés par Kaley en conversation (outil engagement_noter) ou extraits
-- la nuit des messages du jour. Relance quotidienne dédupliquée via alerts.
CREATE TABLE IF NOT EXISTS commitments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    direction   TEXT NOT NULL,            -- 'moi' (je dois) | 'eux' (j'attends de qqn)
    qui         TEXT NOT NULL,            -- la personne concernée
    quoi        TEXT NOT NULL,            -- l'engagement, en clair
    source      TEXT NOT NULL DEFAULT 'conversation',  -- conversation | extraction | manuel
    due_at      TEXT,                     -- échéance ISO si connue
    status      TEXT NOT NULL DEFAULT 'open',  -- open | done | dropped
    settled_at  TEXT,                     -- quand réglé/abandonné
    nudge_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_commitments_status ON commitments(status, id);

-- Propositions numérotées du brief du soir : « fais 1 et 3 » → Kaley relit ici
-- l'instruction exacte à exécuter. Un lot par soir (batch_ts).
CREATE TABLE IF NOT EXISTS brief_actions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_ts    TEXT NOT NULL,            -- horodatage ISO du brief (même valeur pour le lot)
    num         INTEGER NOT NULL,         -- numéro affiché à Tille (1, 2, 3…)
    label       TEXT NOT NULL,            -- ligne montrée dans le brief
    instruction TEXT NOT NULL,            -- consigne précise que Kaley exécute avec ses outils
    status      TEXT NOT NULL DEFAULT 'proposed'  -- proposed | done | skipped
);
CREATE INDEX IF NOT EXISTS idx_brief_actions_batch ON brief_actions(batch_ts, num);

-- Routines déléguées (mail) : règles déterministes de Tille, exécutées en
-- autonomie BORNÉE (archiver / label / brouillon — jamais envoyer ni supprimer).
CREATE TABLE IF NOT EXISTS routines (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    nom         TEXT NOT NULL,
    motif       TEXT NOT NULL,            -- requête de recherche Gmail (from:, subject:, …)
    action      TEXT NOT NULL,            -- 'archiver' | 'label:<Nom>' | 'brouillon:<texte modèle>'
    enabled     INTEGER NOT NULL DEFAULT 1,
    last_run    TEXT,
    run_count   INTEGER NOT NULL DEFAULT 0  -- nb de mails traités au total
);

CREATE TABLE IF NOT EXISTS projects (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    updated_at TEXT,
    nom        TEXT NOT NULL,
    objectif   TEXT NOT NULL DEFAULT '',
    notes      TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'actif',   -- actif | pause | termine
    chaine     INTEGER NOT NULL DEFAULT 0       -- étapes enchaînées sans interaction de Tille
);

CREATE TABLE IF NOT EXISTS project_steps (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT,
    ordre      INTEGER NOT NULL DEFAULT 0,
    titre      TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'a_faire', -- a_faire | en_cours | fait | bloque | annule
    resultat   TEXT,
    task_id    INTEGER                           -- tâche runner qui exécute l'étape
);
CREATE INDEX IF NOT EXISTS idx_steps_project ON project_steps(project_id, ordre);
-- Le crochet runner cherche l'étape par task_id à CHAQUE fin de tâche : sans
-- cet index, full scan systématique (revue 16/08).
CREATE INDEX IF NOT EXISTS idx_steps_task ON project_steps(task_id) WHERE task_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS scheduled_sends (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    canal       TEXT NOT NULL,              -- 'sms' | 'appel'
    cible       TEXT NOT NULL,              -- 'owner' | 'tiers'
    dest_nom    TEXT NOT NULL,              -- nom affiché (Tille, Marc…)
    numero      TEXT NOT NULL,              -- E.164 résolu à la programmation
    message     TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'date',    -- date | cron
    spec        TEXT NOT NULL,              -- ISO datetime | expr cron
    status      TEXT NOT NULL DEFAULT 'active',  -- active | done | cancelled
    autorise    INTEGER NOT NULL DEFAULT 0       -- double-contrôle validé à la programmation
);

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_costs_ts ON costs(ts);
CREATE INDEX IF NOT EXISTS idx_messages_ts ON messages(ts);
-- Requête la plus chaude (recent_dialogue) : WHERE session_id=? ORDER BY id DESC.
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with _LOCK:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            # busy_timeout : plusieurs process écrivent (cerveau + dashboard converse +
            # téléphonie). WAL sérialise les écrivains ; sans ce délai, une écriture
            # concurrente lève « database is locked » au lieu d'attendre son tour.
            self._conn.execute("PRAGMA busy_timeout=5000;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(SCHEMA)
            # Migration : ajoute session_id aux bases existantes (idempotent).
            try:
                self._conn.execute("ALTER TABLE messages ADD COLUMN session_id INTEGER NOT NULL DEFAULT 1")
            except sqlite3.OperationalError as exc:
                if "duplicate column name" not in str(exc).lower():
                    raise  # vraie erreur (verrou, disque…) -> ne pas masquer
            try:
                self._conn.execute("ALTER TABLE scheduled_sends ADD COLUMN claimed_at TEXT")
            except sqlite3.OperationalError as exc:
                if "duplicate column name" not in str(exc).lower():
                    raise
            try:
                self._conn.execute("ALTER TABLE reminders ADD COLUMN action INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError as exc:
                if "duplicate column name" not in str(exc).lower():
                    raise
            try:
                self._conn.execute("ALTER TABLE activity_log ADD COLUMN latency_ms INTEGER")
            except sqlite3.OperationalError as exc:
                if "duplicate column name" not in str(exc).lower():
                    raise
            self._conn.commit()

    # --- bas niveau ---
    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with _LOCK:
            cur = self._conn.execute(sql, tuple(params))
            self._conn.commit()
            return cur

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with _LOCK:
            return self._conn.execute(sql, tuple(params)).fetchall()

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # --- messages (fil unique) ---
    def add_message(self, role: str, content: str, meta: str | None = None,
                    session_id: int = 1) -> int:
        cur = self.execute(
            "INSERT INTO messages(ts, role, content, meta, session_id) VALUES (?,?,?,?,?)",
            (now_iso(), role, content, meta, session_id),
        )
        return cur.lastrowid

    def recent_messages(self, limit: int = 20) -> list[sqlite3.Row]:
        rows = self.query(
            "SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)
        )
        return list(reversed(rows))

    def recent_dialogue(self, limit: int = 50, session_id: int | None = None) -> list[sqlite3.Row]:
        """Derniers tours de CONVERSATION (user/assistant) de la session courante,
        sans le bruit des outils. session_id=None → toutes sessions (compat)."""
        if session_id is None:
            rows = self.query(
                "SELECT * FROM messages WHERE role IN ('user','assistant') "
                "ORDER BY id DESC LIMIT ?", (limit,))
        else:
            rows = self.query(
                "SELECT * FROM messages WHERE role IN ('user','assistant') AND session_id=? "
                "ORDER BY id DESC LIMIT ?", (session_id, limit))
        return list(reversed(rows))

    def search_messages(self, query: str, limit: int = 10) -> list[sqlite3.Row]:
        """Cherche dans TOUT le fil (user/assistant), au-delà de la fenêtre récente.

        Recherche par MOTS (pas par phrase entière) : on garde tout message
        contenant AU MOINS un mot, classé par nombre de mots présents puis
        récence. Corrige le raté « liste pdf mail » (aucun message ne contenait
        la phrase exacte, alors que « liste » apparaissait 26 fois)."""
        import re as _re
        q = (query or "").strip()
        if not q:
            return []
        # Mots signifiants (≥ 3 lettres/chiffres) ; à défaut, la requête entière.
        words = [w for w in _re.findall(r"\w+", q.lower()) if len(w) >= 3] or [q.lower()]
        words = words[:8]

        def _like(w: str) -> str:
            return "%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

        likes = [_like(w) for w in words]
        score = " + ".join("(lower(content) LIKE ? ESCAPE '\\')" for _ in words)
        where = " OR ".join("lower(content) LIKE ? ESCAPE '\\'" for _ in words)
        params = likes + likes + [limit]        # score d'abord, puis WHERE, puis LIMIT
        return self.query(
            f"SELECT id, ts, role, content, ({score}) AS score FROM messages "
            f"WHERE role IN ('user','assistant') AND ({where}) "
            f"ORDER BY score DESC, id DESC LIMIT ?", params,
        )

    # --- tâches ---
    def add_task(self, title: str, level: str = "normal", payload: str | None = None) -> int:
        ts = now_iso()
        cur = self.execute(
            "INSERT INTO tasks(created_at, updated_at, title, level, payload) "
            "VALUES (?,?,?,?,?)",
            (ts, ts, title, level, payload),
        )
        return cur.lastrowid

    def update_task(self, task_id: int, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = now_iso()
        cols = ", ".join(f"{k}=?" for k in fields)
        self.execute(
            f"UPDATE tasks SET {cols} WHERE id=?",
            (*fields.values(), task_id),
        )

    def pending_tasks(self) -> list[sqlite3.Row]:
        # urgent d'abord, puis ordre de création.
        return self.query(
            "SELECT * FROM tasks WHERE status IN ('pending','in_progress','paused') "
            "ORDER BY (level='urgent') DESC, id ASC"
        )

    # --- coûts ---
    def add_cost(
        self,
        model: str,
        prompt_tok: int,
        completion_tok: int,
        cost_usd: float,
        task_id: int | None = None,
        cache_hit: bool = False,
    ) -> None:
        self.execute(
            "INSERT INTO costs(ts, model, prompt_tok, completion_tok, cost_usd, task_id, cache_hit) "
            "VALUES (?,?,?,?,?,?,?)",
            (now_iso(), model, prompt_tok, completion_tok, cost_usd, task_id, int(cache_hit)),
        )

    def cost_since(self, iso_ts: str) -> float:
        row = self.query_one(
            "SELECT COALESCE(SUM(cost_usd), 0) AS total FROM costs WHERE ts >= ?",
            (iso_ts,),
        )
        return float(row["total"]) if row else 0.0

    def llm_calls_since(self, iso_ts: str, task_id: int | None = None) -> int:
        if task_id is None:
            row = self.query_one(
                "SELECT COUNT(*) AS n FROM costs WHERE ts >= ?", (iso_ts,)
            )
        else:
            row = self.query_one(
                "SELECT COUNT(*) AS n FROM costs WHERE ts >= ? AND task_id = ?",
                (iso_ts, task_id),
            )
        return int(row["n"]) if row else 0

    # --- santé / disponibilité ---
    def record_health(
        self, category: str, connector: str, ok: bool,
        latency_ms: int | None = None, detail: str | None = None,
    ) -> None:
        self.execute(
            "INSERT INTO health_checks(ts, category, connector, ok, latency_ms, detail) "
            "VALUES (?,?,?,?,?,?)",
            (now_iso(), category, connector, int(ok), latency_ms, detail),
        )

    def health_current(self) -> list[sqlite3.Row]:
        """Dernier état connu de chaque connecteur (1 ligne / connecteur)."""
        return self.query(
            "SELECT h.* FROM health_checks h "
            "JOIN (SELECT connector, MAX(id) mid FROM health_checks GROUP BY connector) last "
            "  ON h.id = last.mid "
            "ORDER BY h.category, h.connector"
        )

    def health_uptime(self, connector: str, since_iso: str) -> tuple[int, int]:
        """(checks OK, total) pour un connecteur depuis since_iso."""
        row = self.query_one(
            "SELECT COALESCE(SUM(ok),0) oks, COUNT(*) n FROM health_checks "
            "WHERE connector = ? AND ts >= ?", (connector, since_iso),
        )
        return (int(row["oks"]), int(row["n"])) if row else (0, 0)

    def health_rows_since(self, since_iso: str) -> list[sqlite3.Row]:
        """Lignes brutes (connector, ts, ok) depuis since_iso — pour la grille jour."""
        return self.query(
            "SELECT connector, category, ts, ok FROM health_checks "
            "WHERE ts >= ? ORDER BY connector, ts", (since_iso,),
        )

    def health_purge(self, before_iso: str) -> int:
        """Rétention : supprime les checks plus vieux que before_iso."""
        cur = self.execute("DELETE FROM health_checks WHERE ts < ?", (before_iso,))
        return cur.rowcount

    def alerts_purge(self, before_iso: str) -> int:
        """Rétention du ledger d'acquittement : au-delà de la plus grande fenêtre de
        dédup (triage = 365 j), une clé d'alerte ne sert plus à rien. Évite que la
        table `alerts` grossisse sans fin."""
        cur = self.execute("DELETE FROM alerts WHERE ts < ?", (before_iso,))
        return cur.rowcount

    # --- mémoire long terme ---
    def add_memory(self, text: str, kind: str = "note") -> int:
        cur = self.execute(
            "INSERT INTO memory_entries(ts, kind, text) VALUES (?,?,?)",
            (now_iso(), kind, text),
        )
        return cur.lastrowid

    def search_memory(self, query: str, limit: int = 5) -> list[sqlite3.Row]:
        # Recherche par TERMES (OR), pas en phrase exacte : « yacht Monaco » doit
        # retrouver « … un yacht à Monaco ». Les accents sont repliés pour coller à
        # l'index FTS (unicode61). Sinon on retombe sur la phrase entière échappée.
        import re
        import unicodedata

        def _fold(s: str) -> str:
            return "".join(c for c in unicodedata.normalize("NFKD", s)
                           if not unicodedata.combining(c))

        toks = [_fold(t) for t in re.findall(r"\w+", query.lower())]
        toks = [t for t in toks if len(t) >= 3][:12]
        if toks:
            match = " OR ".join(f'"{t}"' for t in toks)
        else:
            match = '"' + query.replace('"', '""') + '"'
        return self.query(
            "SELECT e.id, e.ts, e.kind, e.text "
            "FROM memory_fts f JOIN memory_entries e ON e.id = f.rowid "
            "WHERE memory_fts MATCH ? ORDER BY rank LIMIT ?",
            (match, limit),
        )

    def delete_memory(self, entry_id: int) -> bool:
        """Oublie un souvenir (le trigger FTS se met à jour tout seul). Symétrique
        de add_memory : sans ça, un faux souvenir reste gravé à vie."""
        cur = self.execute("DELETE FROM memory_entries WHERE id=?", (entry_id,))
        return cur.rowcount > 0

    # --- artefacts (créations de Kaley) ---
    def add_artifact(self, kind: str, filename: str, path: str,
                     summary: str = "", bytes_len: int = 0) -> int:
        cur = self.execute(
            "INSERT INTO artifacts(ts, kind, filename, path, summary, bytes_len) "
            "VALUES (?,?,?,?,?,?)",
            (now_iso(), kind, filename, path, summary, bytes_len),
        )
        return cur.lastrowid

    def list_artifacts(self, limit: int = 20, query: str = "") -> list[sqlite3.Row]:
        if query.strip():
            like = f"%{query.strip()}%"
            return self.query(
                "SELECT * FROM artifacts WHERE filename LIKE ? OR summary LIKE ? "
                "ORDER BY id DESC LIMIT ?", (like, like, limit),
            )
        return self.query("SELECT * FROM artifacts ORDER BY id DESC LIMIT ?", (limit,))

    def get_artifact(self, ident: str | int) -> sqlite3.Row | None:
        if isinstance(ident, int) or str(ident).isdigit():
            row = self.query_one("SELECT * FROM artifacts WHERE id=?", (int(ident),))
            if row:
                return row
        like = f"%{str(ident).strip()}%"
        return self.query_one(
            "SELECT * FROM artifacts WHERE filename LIKE ? OR summary LIKE ? "
            "ORDER BY id DESC LIMIT 1", (like, like),
        )

    # --- anti-doublon des alertes ---
    def already_alerted(self, key: str, within_hours: int = 24) -> bool:
        from datetime import datetime, timedelta, timezone
        since = (datetime.now(timezone.utc) - timedelta(hours=within_hours)).isoformat()
        row = self.query_one(
            "SELECT 1 FROM alerts WHERE key=? AND ts >= ? LIMIT 1", (key, since)
        )
        return row is not None

    def record_alert(self, key: str) -> None:
        self.execute("INSERT INTO alerts(key, ts) VALUES (?,?)", (key, now_iso()))

    def claim_alert(self, key: str, within_hours: int = 1) -> bool:
        """Réserve une clé d'alerte de façon ATOMIQUE (anti-course). Renvoie True
        si on l'a réservée (action autorisée), False si déjà prise récemment."""
        from datetime import datetime, timedelta, timezone
        since = (datetime.now(timezone.utc) - timedelta(hours=within_hours)).isoformat()
        with _LOCK:
            row = self._conn.execute(
                "SELECT 1 FROM alerts WHERE key=? AND ts >= ? LIMIT 1", (key, since)
            ).fetchone()
            if row:
                return False
            self._conn.execute("INSERT INTO alerts(key, ts) VALUES (?,?)", (key, now_iso()))
            self._conn.commit()
            return True

    def release_alert(self, key: str) -> None:
        """Libère la dernière réservation d'une clé (en cas d'échec d'envoi)."""
        with _LOCK:
            self._conn.execute(
                "DELETE FROM alerts WHERE id = (SELECT MAX(id) FROM alerts WHERE key=?)", (key,)
            )
            self._conn.commit()

    def claim_draft_send(self, draft_id: int) -> bool:
        """Marque un brouillon comme envoyé de façon ATOMIQUE. Renvoie True si on a
        gagné la course (un seul appel concurrent l'obtient)."""
        with _LOCK:
            cur = self._conn.execute(
                "UPDATE email_drafts SET sent=1 WHERE id=? AND sent=0", (draft_id,)
            )
            self._conn.commit()
            return cur.rowcount == 1

    def unclaim_draft_send(self, draft_id: int) -> None:
        self.execute("UPDATE email_drafts SET sent=0 WHERE id=?", (draft_id,))

    def count_alerts(self) -> int:
        return int(self.query_one("SELECT COUNT(*) c FROM alerts")["c"])

    def close(self) -> None:
        with _LOCK:
            self._conn.close()


_db: Database | None = None


def get_db() -> Database:
    """Singleton paresseux basé sur la config. Verrouillé : deux threads qui
    arrivent en même temps ne doivent pas créer deux connexions/migrations."""
    global _db
    if _db is None:
        with _LOCK:
            if _db is None:
                from kaley.config import config
                _db = Database(config.db_path)
    return _db
