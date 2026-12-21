-- Схема БД «Гусятник». Применяется при каждом старте (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS games (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id           INTEGER NOT NULL,
    title             TEXT    NOT NULL,
    status            TEXT    NOT NULL,
    budget            TEXT,
    event_at          TEXT,
    reg_deadline      TEXT,
    invite_code       TEXT    NOT NULL UNIQUE,
    created_by        INTEGER NOT NULL,
    created_at        TEXT    NOT NULL,
    drawn_at          TEXT,
    draw_seed         TEXT,
    invite_message_id INTEGER
);

CREATE INDEX IF NOT EXISTS idx_games_chat ON games (chat_id, status);
CREATE INDEX IF NOT EXISTS idx_games_creator ON games (created_by, status);

CREATE TABLE IF NOT EXISTS participants (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id      INTEGER NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    user_id      INTEGER NOT NULL,
    username     TEXT,
    display_name TEXT    NOT NULL,
    wishes       TEXT,
    about        TEXT,
    joined_at    TEXT    NOT NULL,
    -- legacy: колонки прежних версий, теперь не используются
    received_at  TEXT,
    revealed_at  TEXT,
    UNIQUE (game_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_participants_game ON participants (game_id);
CREATE INDEX IF NOT EXISTS idx_participants_user ON participants (user_id);

CREATE TABLE IF NOT EXISTS pairs (
    game_id     INTEGER NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    giver_id    INTEGER NOT NULL REFERENCES participants (id) ON DELETE CASCADE,
    receiver_id INTEGER NOT NULL REFERENCES participants (id) ON DELETE CASCADE,
    PRIMARY KEY (game_id, giver_id),
    UNIQUE (game_id, receiver_id)
);

CREATE TABLE IF NOT EXISTS exclusions (
    game_id INTEGER NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    a_id    INTEGER NOT NULL REFERENCES participants (id) ON DELETE CASCADE,
    b_id    INTEGER NOT NULL REFERENCES participants (id) ON DELETE CASCADE,
    PRIMARY KEY (game_id, a_id, b_id)
);

CREATE TABLE IF NOT EXISTS anon_messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id    INTEGER NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    from_id    INTEGER NOT NULL REFERENCES participants (id) ON DELETE CASCADE,
    to_id      INTEGER NOT NULL REFERENCES participants (id) ON DELETE CASCADE,
    text       TEXT    NOT NULL,
    created_at TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_anon_pair
    ON anon_messages (game_id, from_id, to_id);

CREATE TABLE IF NOT EXISTS reminders (
    game_id INTEGER NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    kind    TEXT    NOT NULL,
    sent_at TEXT    NOT NULL,
    PRIMARY KEY (game_id, kind)
);

CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT    NOT NULL,
    game_id    INTEGER,
    value      INTEGER NOT NULL DEFAULT 1,
    created_at TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_kind ON events (kind, created_at);

CREATE TABLE IF NOT EXISTS fsm_states (
    key        TEXT PRIMARY KEY,
    state      TEXT,
    data       TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);
