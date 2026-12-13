"""Transactional offline review storage. Separate from agent task DB."""
import json
import sqlite3
from pathlib import Path
from .review import digest, import_records


class ReviewStore:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.execute('PRAGMA foreign_keys=ON')
        self.conn.executescript('''
        CREATE TABLE IF NOT EXISTS sources (
          id TEXT PRIMARY KEY, hash TEXT NOT NULL, record TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS approvals (
          import_key TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id),
          record TEXT NOT NULL, audit TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS active (
          source_id TEXT PRIMARY KEY REFERENCES sources(id),
          import_key TEXT NOT NULL REFERENCES approvals(import_key));
        ''')
        self.conn.commit()

    def close(self):
        self.conn.close()

    def register(self, records):
        with self.conn:
            for record in records:
                identity = record['id']
                hashed = digest(record)
                existing = self.conn.execute('SELECT hash FROM sources WHERE id=?', (identity,)).fetchone()
                if existing:
                    if existing[0] != hashed:
                        raise ValueError('source immutable: use a new versioned ID')
                    continue
                self.conn.execute('INSERT INTO sources VALUES (?,?,?)',
                                  (identity, hashed, json.dumps(record, ensure_ascii=False, allow_nan=False)))

    def import_review(self, path, reviewer, validator):
        originals = {row[0]: json.loads(row[1]) for row in self.conn.execute('SELECT id,record FROM sources')}
        # Validate whole batch before making any approvals visible.
        records, audits = import_records(path, originals, reviewer, validator)
        # Explicit rejection revokes active eligibility, retaining approval history.
        rejected = []
        with Path(path).open(encoding='utf-8-sig') as stream:
            for line in stream:
                item = json.loads(line)
                if item['review']['status'] == 'REJECTED':
                    rejected.append(item['record']['id'])
        count = 0
        with self.conn:
            for identity in rejected:
                self.conn.execute('DELETE FROM active WHERE source_id=?', (identity,))
            for record, audit in zip(records, audits):
                key = audit['import_key']
                if self.conn.execute('SELECT 1 FROM approvals WHERE import_key=?', (key,)).fetchone():
                    continue  # Replay must not reactivate an older approval.
                self.conn.execute('INSERT INTO approvals VALUES (?,?,?,?)',
                    (key, record['id'], json.dumps(record, ensure_ascii=False), json.dumps(audit, ensure_ascii=False)))
                self.conn.execute('INSERT INTO active VALUES (?,?) ON CONFLICT(source_id) DO UPDATE SET import_key=excluded.import_key',
                                  (record['id'], key))
                count += 1
        return count

    def approved_records(self):
        return [json.loads(row[0]) for row in self.conn.execute(
            'SELECT p.record FROM approvals p JOIN active a ON p.import_key=a.import_key ORDER BY a.source_id')]
