-- Every account's counts together (src/spend.js), kept as they go so each counted call reads one row, not every
-- account's month row (D1 Free reads 5,000,000 rows a day: 50 accounts adding up 50 rows four times a call would
-- use them up). One row a month. The triggers below add an account's count here in steps of 40 (each time its row
-- passes a multiple of 40), which keeps the rows written within D1 Free's (one more write per 40 operations, at most):
-- so the true total is at least these and at most these + 39 for each account row this month (n), or today (nd).
-- (An account's first count of a day writes here too, for nd: one row an account a day.) Only when that
-- range straddles a limit does spend.js add up the account rows themselves; past a limit it settles these to the true
-- total (spend.js settle) so the refusals after it read one row again.
-- day, da, db, nd: today's counts and accounts, started again on a new day, as in each account's row.
CREATE TABLE spend_all (
  period TEXT PRIMARY KEY,
  a INTEGER NOT NULL DEFAULT 0,
  b INTEGER NOT NULL DEFAULT 0,
  day TEXT,
  da INTEGER NOT NULL DEFAULT 0,
  db INTEGER NOT NULL DEFAULT 0,
  n INTEGER NOT NULL DEFAULT 0,
  nd INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID;

-- (what's counted already, in the same steps)
INSERT INTO spend_all (period, a, b, n)
  SELECT period, sum(a / 40 * 40), sum(b / 40 * 40), count(*) FROM spend WHERE who <> '*' GROUP BY period;
UPDATE spend_all SET day = (SELECT max(day) FROM spend s WHERE s.period = spend_all.period AND s.who <> '*');
UPDATE spend_all SET
  da = (SELECT coalesce(sum(da / 40 * 40), 0) FROM spend s WHERE s.period = spend_all.period AND s.who <> '*' AND s.day = spend_all.day),
  db = (SELECT coalesce(sum(db / 40 * 40), 0) FROM spend s WHERE s.period = spend_all.period AND s.who <> '*' AND s.day = spend_all.day),
  nd = (SELECT count(*) FROM spend s WHERE s.period = spend_all.period AND s.who <> '*' AND s.day = spend_all.day);

-- an account's first count of the month: one more row (n), and its count in steps
CREATE TRIGGER spend_all_row AFTER INSERT ON spend WHEN NEW.who <> '*'
BEGIN
  INSERT OR IGNORE INTO spend_all (period) VALUES (NEW.period);
  UPDATE spend_all SET n = n + 1, a = a + NEW.a / 40 * 40, b = b + NEW.b / 40 * 40,
    da = CASE WHEN NEW.day IS NULL OR NEW.day < day THEN da WHEN NEW.day = day THEN da + NEW.da / 40 * 40 ELSE NEW.da / 40 * 40 END,
    db = CASE WHEN NEW.day IS NULL OR NEW.day < day THEN db WHEN NEW.day = day THEN db + NEW.db / 40 * 40 ELSE NEW.db / 40 * 40 END,
    nd = CASE WHEN NEW.day IS NULL OR NEW.day < day THEN nd WHEN NEW.day = day THEN nd + 1 ELSE 1 END,
    day = CASE WHEN NEW.day > coalesce(day, '') THEN NEW.day ELSE day END
  WHERE period = NEW.period;
END;

-- its first count of a new day (nd), or its row passing a multiple of 40 (its day's counts start again on a new day: from 0 then)
CREATE TRIGGER spend_all_step AFTER UPDATE ON spend WHEN NEW.who <> '*' AND (OLD.day IS NOT NEW.day
    OR NEW.a / 40 > OLD.a / 40 OR NEW.b / 40 > OLD.b / 40
    OR NEW.da / 40 > (CASE WHEN OLD.day IS NEW.day THEN OLD.da ELSE 0 END) / 40
    OR NEW.db / 40 > (CASE WHEN OLD.day IS NEW.day THEN OLD.db ELSE 0 END) / 40)
BEGIN
  UPDATE spend_all SET a = a + max(0, NEW.a / 40 - OLD.a / 40) * 40, b = b + max(0, NEW.b / 40 - OLD.b / 40) * 40,
    da = CASE WHEN NEW.day IS NULL OR NEW.day < day THEN da WHEN NEW.day = day THEN da ELSE 0 END
      + CASE WHEN NEW.day IS NULL OR NEW.day < day THEN 0
        ELSE max(0, NEW.da / 40 - (CASE WHEN OLD.day IS NEW.day THEN OLD.da ELSE 0 END) / 40) * 40 END,
    db = CASE WHEN NEW.day IS NULL OR NEW.day < day THEN db WHEN NEW.day = day THEN db ELSE 0 END
      + CASE WHEN NEW.day IS NULL OR NEW.day < day THEN 0
        ELSE max(0, NEW.db / 40 - (CASE WHEN OLD.day IS NEW.day THEN OLD.db ELSE 0 END) / 40) * 40 END,
    nd = CASE WHEN NEW.day IS NULL OR NEW.day < day THEN nd WHEN NEW.day = day THEN nd + (OLD.day IS NOT NEW.day) ELSE 1 END,
    day = CASE WHEN NEW.day > coalesce(day, '') THEN NEW.day ELSE day END
  WHERE period = NEW.period;
END;
