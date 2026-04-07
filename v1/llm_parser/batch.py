"""
BatchParser: processes the full card pool through CardParser and stores
results in SQLite. Designed to run over days/weeks with full resume support.

SQLite schema (abilities.sqlite):
    parsed_cards(oracle_id PK, name, status, abilities_json, error_msg, model, parsed_at)

Status values:
    'ok'      — parsed successfully, abilities_json is populated
    'error'   — model output was bad JSON or structurally invalid
    'skipped' — no oracle text to parse (blank text, basic land keyword-only, etc.)

Usage:
    from llm_parser.batch import BatchParser
    from llm_parser.parser import CardParser

    parser  = CardParser(model="gemini-2.0-flash")
    batcher = BatchParser(db_path="abilities.sqlite", card_parser=parser)
    batcher.run(cards)          # cards is list[CardDefinition]
"""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from llm_parser.parser import CardParser, ParseError

# Gemini free-tier safe defaults
# gemini-2.0-flash free: 15 RPM, 1500 RPD
# Paid: 2000 RPM — set --delay 0.1 on paid tier
DEFAULT_DELAY = 4.1          # seconds between calls (~14.5 RPM, stays under 15)
SAVE_EVERY    = 50           # print a progress line every N cards
MAX_RETRIES   = 3

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS parsed_cards (
    oracle_id    TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    status       TEXT NOT NULL,
    abilities_json TEXT,
    error_msg    TEXT,
    model        TEXT NOT NULL,
    parsed_at    TEXT NOT NULL
);
"""

CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS idx_status ON parsed_cards(status);
"""


class BatchParser:
    def __init__(self, db_path: str | Path, card_parser: CardParser,
                 delay: float = DEFAULT_DELAY):
        self.db_path = Path(db_path)
        self.parser = card_parser
        self.delay = delay
        self._conn: Optional[sqlite3.Connection] = None

    # ------------------------------------------------------------------ DB

    def _db(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.execute(CREATE_TABLE)
            self._conn.execute(CREATE_INDEX)
            self._conn.commit()
        return self._conn

    def _is_done(self, oracle_id: str) -> bool:
        row = self._db().execute(
            "SELECT status FROM parsed_cards WHERE oracle_id = ?", (oracle_id,)
        ).fetchone()
        return row is not None and row[0] == "ok"

    def _save(self, oracle_id: str, name: str, status: str,
              abilities_json: Optional[str], error_msg: Optional[str]):
        now = datetime.now(timezone.utc).isoformat()
        self._db().execute("""
            INSERT OR REPLACE INTO parsed_cards
              (oracle_id, name, status, abilities_json, error_msg, model, parsed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (oracle_id, name, status, abilities_json, error_msg,
              self.parser.model, now))
        self._db().commit()

    def stats(self) -> dict:
        rows = self._db().execute("""
            SELECT status, COUNT(*) FROM parsed_cards GROUP BY status
        """).fetchall()
        return {row[0]: row[1] for row in rows}

    def count_done(self) -> int:
        return self._db().execute(
            "SELECT COUNT(*) FROM parsed_cards WHERE status='ok'"
        ).fetchone()[0]

    # --------------------------------------------------------------- runner

    def run(self, cards: list, limit: Optional[int] = None,
            skip_done: bool = True) -> dict:
        """
        Parse cards and store results.

        Args:
            cards:     list of CardDefinition objects (from CardDatabase)
            limit:     stop after this many API calls (None = all)
            skip_done: skip oracle_ids already in DB with status='ok'

        Returns:
            final stats dict
        """
        to_process = []
        for card in cards:
            if skip_done and self._is_done(card.oracle_id):
                continue
            if _should_skip(card):
                # Record skipped cards so they don't re-appear in pending counts
                self._save(card.oracle_id, card.name, "skipped", None, None)
                continue
            to_process.append(card)

        if limit:
            to_process = to_process[:limit]

        total     = len(to_process)
        done      = 0
        errors    = 0
        skipped   = 0
        t_start   = time.time()

        print(f"\nBatch parse: {total:,} cards to process")
        print(f"Model: {self.parser.model}  |  Delay: {self.delay}s/call")
        if total > 0:
            eta_hrs = (total * self.delay) / 3600
            print(f"Estimated time at this rate: {eta_hrs:.1f} hours")
        print()

        for i, card in enumerate(to_process):
            # -- Parse --
            result_json = None
            status      = "error"
            error_msg   = None

            attempt = 0
            while attempt < MAX_RETRIES:
                try:
                    parsed     = self.parser.parse(card_to_dict(card))
                    result_json = json.dumps(parsed)
                    status      = "ok"
                    break
                except ParseError as e:
                    # Bad model output — log and move on, no retry
                    error_msg = str(e)
                    status    = "error"
                    break
                except Exception as e:
                    # API error — retry with backoff
                    attempt += 1
                    wait = self.delay * (2 ** attempt)
                    print(f"  [{i+1}/{total}] API error (attempt {attempt}): {e} — waiting {wait:.0f}s")
                    time.sleep(wait)
                    if attempt == MAX_RETRIES:
                        error_msg = str(e)
                        status    = "error"

            self._save(card.oracle_id, card.name, status, result_json, error_msg)

            if status == "ok":
                done += 1
            else:
                errors += 1
                print(f"  ERROR [{card.name}]: {error_msg[:120] if error_msg else '?'}")

            # -- Progress --
            if (i + 1) % SAVE_EVERY == 0 or (i + 1) == total:
                elapsed  = time.time() - t_start
                rate     = (i + 1) / elapsed if elapsed > 0 else 0
                remaining = (total - i - 1) / rate if rate > 0 else 0
                pct      = (i + 1) / total * 100
                print(
                    f"  [{i+1:>6,}/{total:,}]  {pct:5.1f}%  "
                    f"ok={done}  err={errors}  "
                    f"rate={rate:.2f}/s  "
                    f"ETA={_fmt_seconds(remaining)}"
                )

            # -- Rate limit --
            if i < total - 1:
                time.sleep(self.delay)

        final = self.stats()
        print(f"\nDone. Final DB stats: {final}")
        return final


# ------------------------------------------------------------------ helpers

def card_to_dict(card) -> dict:
    """Convert CardDefinition to the dict format CardParser.parse() expects."""
    # Type line: "Legendary Creature — Elf Warrior"
    type_parts = []
    if card.supertypes:
        type_parts.extend(sorted(str(s) for s in card.supertypes))
    type_parts.extend(sorted(ct.name.capitalize() for ct in card.card_types))
    if card.subtypes:
        type_parts.append("—")
        type_parts.extend(sorted(card.subtypes))
    type_line = " ".join(type_parts)

    # Mana cost string: pips keys are plain strings ("R", "G", etc.)
    cost = card.mana_cost
    generic_str = "{" + str(cost.generic) + "}" if cost.generic else ""
    pips_str = "".join(
        "{" + color + "}" * count
        for color, count in sorted(cost.pips.items())
    ) if cost.pips else ""
    mana_cost_str = generic_str + pips_str

    return {
        "oracle_id": card.oracle_id,
        "name": card.name,
        "mana_cost": mana_cost_str,
        "type_line": type_line,
        "oracle_text": card.oracle_text or "",
    }


def _should_skip(card) -> bool:
    """Skip cards where LLM parsing adds no value."""
    text = (card.oracle_text or "").strip()
    # No oracle text at all
    if not text:
        return True
    # Basic lands: only reminder text "(...)"; nothing substantive to parse
    from mtg_sim.enums import CardType
    if CardType.LAND in card.card_types and "Basic" in (card.supertypes or set()):
        return True
    return False


def _fmt_seconds(s: float) -> str:
    if s < 60:
        return f"{s:.0f}s"
    elif s < 3600:
        return f"{s/60:.1f}m"
    else:
        return f"{s/3600:.1f}h"
