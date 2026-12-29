"""Shared in-app notifications for staff and student portals."""


def ensure_notifications_schema(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT 'general',
            created_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS notification_recipients (
            notification_id INTEGER NOT NULL,
            recipient_type TEXT NOT NULL CHECK (recipient_type IN ('user', 'student')),
            recipient_id INTEGER NOT NULL,
            read_at TEXT,
            PRIMARY KEY (notification_id, recipient_type, recipient_id),
            FOREIGN KEY (notification_id) REFERENCES notifications(id) ON DELETE CASCADE
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_notification_recipient_unread
        ON notification_recipients(recipient_type, recipient_id, read_at)
    """)


def create_notification(conn, title, body, category="general", created_by="",
                        user_ids=(), student_ids=()):
    ensure_notifications_schema(conn)
    cursor = conn.execute(
        "INSERT INTO notifications (title, body, category, created_by) VALUES (?, ?, ?, ?) RETURNING id",
        (title, body, category, created_by or ""),
    )
    notification_id = cursor.lastrowid
    recipients = [
        (notification_id, "user", int(recipient_id))
        for recipient_id in set(user_ids or ())
    ] + [
        (notification_id, "student", int(recipient_id))
        for recipient_id in set(student_ids or ())
    ]
    if recipients:
        conn.executemany(
            "INSERT OR IGNORE INTO notification_recipients (notification_id, recipient_type, recipient_id) VALUES (?, ?, ?)",
            recipients,
        )
    return notification_id


def unread_count(conn, recipient_type, recipient_id):
    if not recipient_id or recipient_type not in {"user", "student"}:
        return 0
    ensure_notifications_schema(conn)
    return conn.execute(
        """SELECT COUNT(*) FROM notification_recipients
           WHERE recipient_type = ? AND recipient_id = ? AND read_at IS NULL""",
        (recipient_type, int(recipient_id)),
    ).fetchone()[0]


def list_notifications(conn, recipient_type, recipient_id, limit=50):
    if not recipient_id or recipient_type not in {"user", "student"}:
        return []
    ensure_notifications_schema(conn)
    return conn.execute(
        """SELECT n.*, nr.read_at FROM notification_recipients nr
           JOIN notifications n ON n.id = nr.notification_id
           WHERE nr.recipient_type = ? AND nr.recipient_id = ?
           ORDER BY n.id DESC LIMIT ?""",
        (recipient_type, int(recipient_id), int(limit)),
    ).fetchall()


def mark_all_read(conn, recipient_type, recipient_id):
    if not recipient_id or recipient_type not in {"user", "student"}:
        return
    ensure_notifications_schema(conn)
    conn.execute(
        """UPDATE notification_recipients SET read_at = CURRENT_TIMESTAMP
           WHERE recipient_type = ? AND recipient_id = ? AND read_at IS NULL""",
        (recipient_type, int(recipient_id)),
    )
