import sqlite3
from contextlib import contextmanager
from typing import Iterator

from backend.config import DB_PATH, DEFAULT_SETTINGS, ensure_dirs


def get_connection() -> sqlite3.Connection:
    """Open a configured SQLite connection with WAL mode and foreign keys enabled."""
    ensure_dirs()
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """Context manager that commits on success and rolls back on error."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Initialize SQLite schema and seed default settings."""
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS classes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                grade TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                class_id INTEGER NOT NULL,
                student_no TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (class_id) REFERENCES classes(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_students_class_id ON students(class_id);

            CREATE TABLE IF NOT EXISTS exams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT '',
                exam_mode TEXT NOT NULL DEFAULT 'omr',
                blank_image_path TEXT NOT NULL DEFAULT '',
                image_width INTEGER NOT NULL DEFAULT 0,
                image_height INTEGER NOT NULL DEFAULT 0,
                blocks_json TEXT NOT NULL DEFAULT '[]',
                id_blocks_json TEXT NOT NULL DEFAULT '[]',
                name_regions_json TEXT NOT NULL DEFAULT '[]',
                subjective_regions_json TEXT NOT NULL DEFAULT '[]',
                answer_key_json TEXT NOT NULL DEFAULT '[]',
                total_score REAL NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS grading_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_id INTEGER NOT NULL,
                class_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                ai_mode TEXT NOT NULL DEFAULT 'inherit',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (exam_id) REFERENCES exams(id) ON DELETE CASCADE,
                FOREIGN KEY (class_id) REFERENCES classes(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_exam_class ON grading_sessions(exam_id, class_id);

            CREATE TABLE IF NOT EXISTS submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                student_id INTEGER,
                student_match_confidence REAL NOT NULL DEFAULT 0.0,
                ocr_raw_text TEXT NOT NULL DEFAULT '',
                name_candidates_json TEXT NOT NULL DEFAULT '[]',
                name_needs_review INTEGER NOT NULL DEFAULT 0,
                raw_image_path TEXT NOT NULL DEFAULT '',
                aligned_image_path TEXT NOT NULL DEFAULT '',
                annotated_image_path TEXT NOT NULL DEFAULT '',
                name_crop_path TEXT NOT NULL DEFAULT '',
                alignment_status TEXT NOT NULL DEFAULT 'pending',
                score REAL NOT NULL DEFAULT 0.0,
                max_score REAL NOT NULL DEFAULT 0.0,
                correct_count INTEGER NOT NULL DEFAULT 0,
                total_questions INTEGER NOT NULL DEFAULT 0,
                answers_json TEXT NOT NULL DEFAULT '[]',
                needs_review_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending',
                warning_message TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (session_id) REFERENCES grading_sessions(id) ON DELETE CASCADE,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_submissions_session_id ON submissions(session_id);

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        # Safe migration for existing databases lacking newer exam columns
        cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(exams)").fetchall()}
        if "exam_mode" not in cols:
            conn.execute("ALTER TABLE exams ADD COLUMN exam_mode TEXT NOT NULL DEFAULT 'omr'")
        if "id_blocks_json" not in cols:
            conn.execute("ALTER TABLE exams ADD COLUMN id_blocks_json TEXT NOT NULL DEFAULT '[]'")
        if "subjective_regions_json" not in cols:
            conn.execute("ALTER TABLE exams ADD COLUMN subjective_regions_json TEXT NOT NULL DEFAULT '[]'")

        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
                (key, value),
            )
