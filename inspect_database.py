
import sqlite3

database = "kapeeka.db"

try:
    connection = sqlite3.connect(database)
    cursor = connection.cursor()

    cursor.execute("""
        SELECT name
        FROM sqlite_master
        WHERE type='table'
        AND name NOT LIKE 'sqlite_%'
    """)

    tables = cursor.fetchall()

    print("\nKAPEEKA DATABASE TABLES")
    print("-----------------------")

    for table in tables:
        print("\nTable:", table[0])

        cursor.execute(f'PRAGMA table_info("{table[0]}")')

        for column in cursor.fetchall():
            print("  Column:", column[1], "| Type:", column[2])

    connection.close()

except sqlite3.Error as error:
    print("Database error:", error)
