"""
PawTrack - MySQL storage backend (column-based)
===============================================
Every record field is a real SQL column. There is no single JSON blob: load()
rebuilds the same list-of-dicts the app expects, and save() writes each field
to its own column, so phpMyAdmin shows normal, readable tables.

The schema is declared in FIELD_TYPES below. If the app later writes a field
that has no column yet, save() adds the column automatically (inferred from the
value) so no data is ever dropped.

A legacy ``data`` column is only used as a read-only fallback while an old
database is being migrated; new writes never touch it, and it is removed by the
migration step.
"""
import json
import threading

import pymysql

# name -> (table, primary key field, extra indexed fields)
COLLECTIONS = {
    "animals":                ("animals",                "animal_id",        ["qr_token"]),
    "vaccinations":           ("vaccinations",           "vaccination_id",   ["animal_id"]),
    "users":                  ("users",                  "user_id",          ["username"]),
    "notifications":          ("notifications",          "notification_id",  ["animal_id"]),
    "inventory":              ("inventory",              "item_id",          []),
    "inventory_transactions": ("inventory_transactions", "transaction_id",    ["item_id"]),
    "pos_sales":              ("pos_sales",              "sale_id",          ["cashier"]),
    "pos_services":           ("pos_services",           "service_id",       []),
}
SETTINGS_TABLE = "settings"
READS_TABLE = "notification_reads"

# Field -> SQL kind.  bool/int/num/str/text/long/json
FIELD_TYPES = {
    "animals": {
        "animal_name": "str", "species": "str", "breed": "str", "sex": "str",
        "age": "str", "color": "str", "description": "text", "owner_name": "str",
        "owner_email": "str", "owner_mobile": "str", "ownership_status": "str",
        "registration_date": "str", "created_at": "str", "created_by": "str",
        "photo": "long", "sample": "bool",
    },
    "users": {
        "full_name": "str", "email": "str", "role": "str", "active": "bool",
        "created_at": "str", "password_hash": "str", "reset_nonce": "str",
        # Only face data (used for face login) is stored. No ID-derived data.
        "face_descriptors": "json", "face_enrolled_at": "str", "face_model": "str",
    },
    "vaccinations": {
        "vaccine_name": "str", "date_administered": "str", "next_due_date": "str",
        "notes": "text", "created_at": "str", "created_by": "str",
        "form_token": "str", "inventory_item_id": "str", "quantity_used": "num",
        "sample": "bool",
    },
    "inventory": {
        "item_name": "str", "category": "str", "quantity": "num", "unit": "str",
        "selling_price": "num", "unit_cost": "num", "min_stock": "num",
        "supplier": "str", "manufacturer": "str", "batch_number": "str",
        "description": "text", "expiration_date": "str", "date_added": "str",
        "last_updated": "str", "image": "long", "vaccine_type": "str",
        "sample": "bool",
    },
    "inventory_transactions": {
        "datetime": "str", "transaction_type": "str", "quantity": "num",
        "quantity_before": "num", "quantity_after": "num", "reason": "text",
        "item_name": "str", "user": "str", "sale_id": "str",
        "vaccination_id": "str", "source": "str", "sample": "bool",
    },
    "pos_sales": {
        "date": "str", "datetime": "str", "cashier_name": "str",
        "customer_name": "str", "animal_id": "str", "animal_name": "str",
        "payment_method": "str", "status": "str", "reference": "str",
        "discount_reason": "str", "form_token": "str", "items": "json",
        "subtotal": "num", "discount": "num", "total": "num",
        "amount_tendered": "num", "change": "num", "cost_total": "num",
        "vat": "num", "vat_rate": "num",
    },
    "pos_services": {
        "name": "str", "price": "num", "active": "bool", "created_at": "str",
        "sample": "bool",
    },
    "notifications": {
        "datetime": "str", "type": "str", "status": "str", "purpose": "str",
        "animal_name": "str", "owner_name": "str", "email": "str",
        "message": "text", "error": "text", "reminder_key": "str",
        "sent_by": "str", "vaccination_id": "str",
    },
}

TYPE_SQL = {
    "bool": "TINYINT(1) NULL", "int": "BIGINT NULL", "num": "DOUBLE NULL",
    "str": "VARCHAR(191) NULL", "text": "TEXT NULL", "long": "LONGTEXT NULL",
    "json": "LONGTEXT NULL",
}

MISSING = object()


def _ident(name):
    assert name.replace("_", "").isalnum(), name
    return f"`{name}`"


def infer_kind(value):
    """Pick a storage type for a field that has no declared type yet."""
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "num"
    if isinstance(value, (list, dict)):
        return "json"
    if value is None:
        return "str"
    text = str(value)
    return "long" if len(text) > 190 else "str"


def encode_value(kind, value):
    """Python value -> SQL parameter."""
    if value is None:
        return None
    if kind == "bool":
        if isinstance(value, bool):
            return 1 if value else 0
        if isinstance(value, (int, float)):
            return 1 if value else 0
        return 1 if str(value).strip().lower() in ("1", "true", "yes", "on") else 0
    if kind == "int":
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    if kind == "num":
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    if kind == "json":
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def decode_value(kind, value):
    """SQL parameter -> Python value. MISSING means 'leave this key out'."""
    if value is None:
        return MISSING
    if kind == "bool":
        return bool(value)
    if kind == "int":
        return int(value)
    if kind == "num":
        return float(value)
    if kind == "json":
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return None
    return value


def schema_statements():
    """CREATE TABLE statements for a fresh database (no JSON blob column)."""
    out = []
    for name, (table, pk, extras) in COLLECTIONS.items():
        fields = FIELD_TYPES.get(name, {})
        cols = [f"  `seq` BIGINT NOT NULL AUTO_INCREMENT", f"  `{pk}` VARCHAR(64) NOT NULL"]
        cols += [f"  `{e}` VARCHAR(191) NULL" for e in extras]
        for field, kind in fields.items():
            if field != pk and field not in extras:
                cols.append(f"  `{field}` {TYPE_SQL[kind]}")
        cols += ["  PRIMARY KEY (`seq`)", f"  UNIQUE KEY `uq_{table}_{pk}` (`{pk}`)"]
        cols += [f"  KEY `ix_{table}_{e}` (`{e}`)" for e in extras]
        out.append(f"CREATE TABLE IF NOT EXISTS `{table}` (\n" + ",\n".join(cols) +
                   "\n) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci")
    out.append(f"CREATE TABLE IF NOT EXISTS `{SETTINGS_TABLE}` (\n"
               "  `setting_key` VARCHAR(100) NOT NULL,\n"
               "  `setting_value` LONGTEXT NOT NULL,\n"
               "  PRIMARY KEY (`setting_key`)\n"
               ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci")
    out.append(f"CREATE TABLE IF NOT EXISTS `{READS_TABLE}` (\n"
               "  `user_id` VARCHAR(64) NOT NULL,\n"
               "  `item_key` VARCHAR(191) NOT NULL,\n"
               "  `read_at` VARCHAR(40) NOT NULL,\n"
               "  PRIMARY KEY (`user_id`, `item_key`)\n"
               ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci")
    return out


class MySQLStore:
    def __init__(self, host="127.0.0.1", port=3306, user="root", password="",
                 database="pawtrack", connect=None):
        self.cfg = dict(host=host, port=int(port), user=user, password=password,
                        charset="utf8mb4", autocommit=False)
        self.database = database
        self._connect = connect or pymysql.connect
        self._conn = None
        self._local_lock = threading.RLock()
        self._columns = {}       # name -> {column: kind}
        self._has_data = {}      # name -> bool (legacy JSON column still present)

    # ---- connection -------------------------------------------------------
    def _db(self):
        if self._conn is None:
            self._conn = self._connect(database=self.database, **self.cfg)
        else:
            try:
                self._conn.ping(reconnect=True)
            except Exception:
                self._conn = self._connect(database=self.database, **self.cfg)
        return self._conn

    def create_database(self):
        conn = self._connect(**self.cfg)
        try:
            with conn.cursor() as cur:
                cur.execute(f"CREATE DATABASE IF NOT EXISTS {_ident(self.database)} "
                            "CHARACTER SET utf8mb4 COLLATE=utf8mb4_unicode_ci")
            conn.commit()
        finally:
            conn.close()

    def create_tables(self):
        with self._local_lock:
            conn = self._db()
            with conn.cursor() as cur:
                for stmt in schema_statements():
                    cur.execute(stmt)
                for name in COLLECTIONS:
                    self._add_missing_columns(name, [])
            conn.commit()

    # ---- schema helpers ---------------------------------------------------
    def _read_columns(self, cur, name):
        table = COLLECTIONS[name][0]
        cur.execute(
            "SELECT COLUMN_NAME, COLUMN_TYPE FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION",
            (self.database, table))
        declared = FIELD_TYPES.get(name, {})
        cols, has_data = {}, False
        for col, typ in cur.fetchall():
            col = col.lower()
            if col == "seq":
                continue
            if col == "data":
                has_data = True
                continue
            if col in declared:
                kind = declared[col]
            else:
                t = (typ or "").lower()
                if "tinyint" in t:
                    kind = "bool"
                elif "int" in t:
                    kind = "int"
                elif any(x in t for x in ("double", "decimal", "float")):
                    kind = "num"
                elif "text" in t:
                    kind = "long"
                else:
                    kind = "str"
            cols[col] = kind
        self._columns[name] = cols
        self._has_data[name] = has_data
        return cols

    def _add_missing_columns(self, name, rows):
        """Add columns for declared fields and for any new field seen in `rows`."""
        table = COLLECTIONS[name][0]
        conn = self._db()
        with conn.cursor() as cur:
            cols = self._read_columns(cur, name)
            wanted = dict(FIELD_TYPES.get(name, {}))
            for rec in rows or []:
                for key, value in rec.items():
                    if key not in wanted:
                        wanted[key] = infer_kind(value)
            for key, kind in wanted.items():
                if not isinstance(key, str) or not key.replace("_", "").isalnum():
                    continue
                if key in ("seq", "data") or key in cols:
                    continue
                cur.execute(f"ALTER TABLE `{table}` ADD COLUMN `{key}` {TYPE_SQL[kind]}")
                cols[key] = kind
            self._columns[name] = cols
        conn.commit()

    # ---- load / save ------------------------------------------------------
    def load(self, name):
        with self._local_lock:
            conn = self._db()
            try:
                with conn.cursor() as cur:
                    result = self._load(cur, name)
                conn.commit()                       # ends the read snapshot
                return result
            except Exception:
                conn.rollback()
                raise

    def _load(self, cur, name):
        if name in COLLECTIONS:
            table, _pk, _x = COLLECTIONS[name]
            cols = self._columns.get(name) or self._read_columns(cur, name)
            names = list(cols)
            legacy = self._has_data.get(name, False)
            select = ", ".join(f"`{c}`" for c in names)
            if legacy:
                select += ", `data`"
            cur.execute(f"SELECT {select} FROM `{table}` ORDER BY `seq`")
            out = []
            for row in cur.fetchall():
                rec = {}
                for i, (col, kind) in enumerate(cols.items()):
                    value = decode_value(kind, row[i])
                    if value is not MISSING:
                        rec[col] = value
                # A database that has not been migrated yet still has all its
                # values in `data`; use it only when the real columns are empty.
                if legacy and row[-1]:
                    filled = [k for k in names if k not in (_pk,) and rec.get(k) not in (None, "", 0, False, [], {})]
                    if not filled:
                        try:
                            rec = json.loads(row[-1])
                        except (TypeError, ValueError):
                            pass
                out.append(rec)
            return out
        if name == "settings":
            cur.execute(f"SELECT `setting_key`, `setting_value` FROM `{SETTINGS_TABLE}`")
            return {k: json.loads(v) for k, v in cur.fetchall()}
        if name == "notification_reads":
            cur.execute(f"SELECT `user_id`, `item_key`, `read_at` FROM `{READS_TABLE}`")
            out = {}
            for uid, key, at in cur.fetchall():
                out.setdefault(uid, {})[key] = at
            return out
        raise KeyError(name)

    def save(self, name, data):
        """Make the table match `data`: insert new, update changed, delete removed.
        All in ONE transaction after any needed schema change."""
        with self._local_lock:
            if name in COLLECTIONS:
                self._add_missing_columns(name, data)   # DDL (implicit commit) first
            conn = self._db()
            try:
                with conn.cursor() as cur:
                    if name in COLLECTIONS:
                        self._save_list(cur, name, data)
                    elif name == "settings":
                        self._save_settings(cur, data)
                    elif name == "notification_reads":
                        self._save_reads(cur, data)
                    else:
                        raise KeyError(name)
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def _save_list(self, cur, name, rows):
        table, pk, _extras = COLLECTIONS[name]
        t = f"`{table}`"
        cols = self._columns.get(name) or self._read_columns(cur, name)
        cur.execute(f"SELECT `{pk}` FROM {t}")
        existing = {str(r[0]) for r in cur.fetchall()}
        wanted = {}
        for rec in rows:
            key = str(rec.get(pk, ""))
            if not key:
                raise ValueError(f"A {name} record has no {pk}.")
            if key in wanted:
                raise ValueError(f"Duplicate {pk}: {key}")
            wanted[key] = rec
        for key in existing - set(wanted):
            cur.execute(f"DELETE FROM {t} WHERE `{pk}` = %s", (key,))
        all_cols = list(cols)
        sets = ", ".join(f"`{c}` = %s" for c in all_cols if c != pk)
        marks = ", ".join(["%s"] * len(all_cols))
        col_sql = ", ".join(f"`{c}`" for c in all_cols)
        for key, rec in wanted.items():
            vals = [key if c == pk else encode_value(cols[c], rec.get(c)) for c in all_cols]
            if key in existing:
                cur.execute(f"UPDATE {t} SET {sets} WHERE `{pk}` = %s",
                            vals[1:] + [key])
            else:
                cur.execute(f"INSERT INTO {t} ({col_sql}) VALUES ({marks})", vals)

    def _save_settings(self, cur, data):
        cur.execute(f"SELECT `setting_key`, `setting_value` FROM `{SETTINGS_TABLE}`")
        existing = {k: v for k, v in cur.fetchall()}
        for key in set(existing) - set(data):
            cur.execute(f"DELETE FROM `{SETTINGS_TABLE}` WHERE `setting_key` = %s", (key,))
        for key, value in data.items():
            blob = json.dumps(value, ensure_ascii=False)
            if key not in existing:
                cur.execute(f"INSERT INTO `{SETTINGS_TABLE}` (`setting_key`, `setting_value`) VALUES (%s, %s)",
                            (key, blob))
            elif existing[key] != blob:
                cur.execute(f"UPDATE `{SETTINGS_TABLE}` SET `setting_value` = %s WHERE `setting_key` = %s",
                            (blob, key))

    def _save_reads(self, cur, data):
        cur.execute(f"SELECT `user_id`, `item_key`, `read_at` FROM `{READS_TABLE}`")
        existing = {(u, k): a for u, k, a in cur.fetchall()}
        wanted = {(str(u), str(k)): str(a) for u, m in data.items() for k, a in m.items()}
        for u, k in set(existing) - set(wanted):
            cur.execute(f"DELETE FROM `{READS_TABLE}` WHERE `user_id` = %s AND `item_key` = %s", (u, k))
        for (u, k), a in wanted.items():
            if (u, k) not in existing:
                cur.execute(f"INSERT INTO `{READS_TABLE}` (`user_id`, `item_key`, `read_at`) VALUES (%s, %s, %s)",
                            (u, k, a))
            elif existing[(u, k)] != a:
                cur.execute(f"UPDATE `{READS_TABLE}` SET `read_at` = %s WHERE `user_id` = %s AND `item_key` = %s",
                            (a, u, k))

    def is_empty(self, name):
        return not self.load(name)
