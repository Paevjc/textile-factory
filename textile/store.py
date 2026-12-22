"""SQLite persistence. All mutable decisions happen in one transaction."""
import json
import sqlite3
from pathlib import Path
from contextlib import contextmanager

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS areas(id TEXT PRIMARY KEY,name TEXT NOT NULL,kind TEXT NOT NULL,visible INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS garments(id TEXT PRIMARY KEY,category TEXT NOT NULL,color TEXT NOT NULL,pattern TEXT NOT NULL,
 availability TEXT NOT NULL,area_id TEXT REFERENCES areas(id),last_area_id TEXT REFERENCES areas(id),
 last_seen TEXT,updated_at TEXT NOT NULL,ref TEXT);
CREATE TABLE IF NOT EXISTS illustrations(garment_id TEXT PRIMARY KEY REFERENCES garments(id),art TEXT,swatch TEXT);
CREATE TABLE IF NOT EXISTS deleted_garments(id TEXT PRIMARY KEY REFERENCES garments(id));
CREATE VIEW IF NOT EXISTS active_garments AS
 SELECT g.* FROM garments g WHERE NOT EXISTS(SELECT 1 FROM deleted_garments d WHERE d.id=g.id);
CREATE TABLE IF NOT EXISTS scene_hints(garment_id TEXT PRIMARY KEY REFERENCES garments(id),
 observed_at TEXT NOT NULL,description TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS examples(garment_id TEXT REFERENCES garments(id),ref TEXT,features TEXT,
 created_at TEXT,kind TEXT,PRIMARY KEY(garment_id,ref));
CREATE TABLE IF NOT EXISTS captures(id TEXT PRIMARY KEY,area_id TEXT NOT NULL REFERENCES areas(id),source TEXT NOT NULL,
 captured_at TEXT NOT NULL,digest TEXT NOT NULL,frames TEXT NOT NULL,status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS live_removals(id TEXT PRIMARY KEY, captured_at TEXT NOT NULL,
 digest TEXT NOT NULL, attempted_at TEXT NOT NULL, result TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS live_removals_attempted ON live_removals(attempted_at);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,capture_id TEXT,garment_id TEXT,action TEXT NOT NULL,occurred_at TEXT NOT NULL,reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY,capture_id TEXT NOT NULL REFERENCES captures(id),proposal TEXT NOT NULL,
 ref TEXT,status TEXT NOT NULL DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS suggestions(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,selection_at TEXT NOT NULL,ids TEXT NOT NULL,kind TEXT NOT NULL,review_ids TEXT NOT NULL DEFAULT '[]',confirmed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS history(id TEXT PRIMARY KEY,worn_at TEXT NOT NULL,ids TEXT NOT NULL,suggestion_id TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS favorites(id TEXT PRIMARY KEY,name TEXT NOT NULL,ids TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY,date TEXT NOT NULL,favorite_id TEXT NOT NULL REFERENCES favorites(id),ids TEXT NOT NULL,
 UNIQUE(date,favorite_id));
"""

def records(cursor):
    return [dict(row) for row in cursor]

class Store:
    def __init__(self, root):
        self.root=Path(root)
        self.root.mkdir(parents=True,exist_ok=True)
        (self.root/"images").mkdir(exist_ok=True)
        self.path=self.root/"wardrobe.sqlite3"
        with self.tx() as c:
            c.executescript(SCHEMA)
            c.executemany("INSERT OR IGNORE INTO areas VALUES(?,?,?,?)",[
                ("auto","Wardrobe","other",1),("rail","Main rail","rail",1),
                ("shelf","Top shelf","shelf",0),("drawer","Drawer","drawer",0)])
    @contextmanager
    def tx(self):
        c=sqlite3.connect(self.path,timeout=15)
        c.row_factory=sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

def decoded(row, *fields):
    item=dict(row)
    for key in fields:
        item[key]=json.loads(item[key])
    return item
