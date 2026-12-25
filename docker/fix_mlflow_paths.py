"""Rewrite the Windows paths MLflow stored in mlflow.db so the registry works inside the container.

Usage: python fix_mlflow_paths.py mlflow.db file:///C:/odoo_lead_sim/lead_mlops/ file:///app/
"""
import sqlite3
import sys

db, old, new = sys.argv[1:]
con = sqlite3.connect(db)
cols = [(t, c[1]) for (t,) in con.execute("select name from sqlite_master where type='table'").fetchall()
        for c in con.execute(f"pragma table_info('{t}')")]
for t, c in cols:
    con.execute(f'update "{t}" set "{c}" = replace("{c}", ?, ?) where typeof("{c}") = \'text\' and "{c}" like ?',
                (old, new, f"%{old}%"))
con.commit()
left = sum(con.execute(f'select count(*) from "{t}" where typeof("{c}") = \'text\' and "{c}" like ?',
                       (f"%{old}%",)).fetchone()[0] for t, c in cols)
assert left == 0, f"{left} values still point to {old}"
print("mlflow paths ->", new)
