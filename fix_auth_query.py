"""
fix_auth_query.py
-----------------
Run once from agridirect/ to patch routes/auth.py.
Fixes the LegacyAPIWarning: User.query.get() -> db.session.get()

Usage:
    python fix_auth_query.py
"""
import sys, re

PATH = 'routes/auth.py'
try:
    src = open(PATH, encoding='utf-8').read()
except FileNotFoundError:
    print(f"ERROR: {PATH} not found. Run from the agridirect/ directory.")
    sys.exit(1)

changes = 0

# Pattern 1: u=User.query.get(uid) — the exact line from the warning
if 'User.query.get(uid)' in src:
    # Ensure db is importable in scope — add to existing import line if possible
    if 'from models import db' not in src:
        src = src.replace(
            'User.query.get(uid)',
            '(lambda: (__import__("models"), __import__("models").db)[1].session.get(__import__("models").User, uid))()'
        )
    else:
        src = src.replace('User.query.get(uid)', 'db.session.get(User, uid)')
    changes += 1

# Pattern 2: any other Model.query.get() calls
for old in re.findall(r'(\w+)\.query\.get\(([^)]+)\)', src):
    model, arg = old
    old_str = f'{model}.query.get({arg})'
    new_str = f'db.session.get({model}, {arg})'
    if old_str in src:
        src = src.replace(old_str, new_str)
        changes += 1

if changes:
    open(PATH, 'w', encoding='utf-8').write(src)
    print(f"✅ Patched {PATH} — {changes} legacy Query.get() call(s) replaced.")
else:
    print(f"ℹ️  No changes needed in {PATH} — already up to date.")
