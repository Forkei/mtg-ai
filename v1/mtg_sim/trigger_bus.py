"""
trigger_bus.py — registers triggered abilities from permanents and fires
events at the right game moments, pushing resulting abilities onto the stack.

Usage (from game_state.py):
    self.trigger_bus = TriggerBus(self)
    # on ETB:
    self.trigger_bus.register(perm)
    # on upkeep:
    self.trigger_bus.fire("beginning_of_upkeep", controller=active_player)
    # on dies:
    self.trigger_bus.fire("dies", subject=dying_perm)
    self.trigger_bus.unregister(dying_perm)
"""
from __future__ import annotations
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .game_state import GameState
    from .player import Player
    from .permanent import Permanent


class TriggerBus:
    def __init__(self, game: "GameState"):
        self.game = game
        # event_name -> list of (perm_uid, ability_dict, controller_ref)
        self._listeners: dict[str, list[tuple[str, dict, "Player"]]] = {}
        # uid -> Permanent (needed to build context dicts)
        self._perm_by_uid: dict[str, "Permanent"] = {}

    # ──────────────────────────────────────────────────────── registration

    def register(self, perm: "Permanent") -> None:
        """Register all triggered abilities from a permanent's schema_abilities."""
        abilities = perm.definition.schema_abilities
        if not abilities:
            return
        self._perm_by_uid[perm.uid] = perm
        for ab in abilities:
            if ab.get("ability_type") != "triggered":
                continue
            event = ab.get("trigger", {}).get("event")
            if event:
                self._listeners.setdefault(event, []).append(
                    (perm.uid, ab, perm.controller)
                )

    def unregister(self, perm: "Permanent") -> None:
        """Remove all listeners belonging to a permanent (on death/exile/bounce)."""
        self._perm_by_uid.pop(perm.uid, None)
        for listeners in self._listeners.values():
            listeners[:] = [
                (uid, ab, ctrl)
                for uid, ab, ctrl in listeners
                if uid != perm.uid
            ]

    # ──────────────────────────────────────────────────────── event firing

    def fire(self, event: str, **event_context) -> None:
        """
        Fire a game event. Matching triggered abilities are pushed onto the stack.

        Common event_context keys:
            controller  — Player who controls the active turn (for upkeep/end triggers)
            subject     — Permanent involved in the event (for dies/etb triggers)
        """
        listeners = self._listeners.get(event, [])
        if not listeners:
            return

        event_subject = event_context.get("subject")
        event_controller = event_context.get("controller")

        for uid, ability, controller in listeners:
            if not self._trigger_matches(ability["trigger"], event,
                                         event_subject, event_controller,
                                         uid, controller):
                continue

            perm = self._perm_by_uid.get(uid)
            self._push_ability(ability, controller, perm, event_subject)

    def _trigger_matches(self, trigger: dict, event: str,
                         subject: "Permanent | None",
                         event_controller: "Player | None",
                         uid: str,
                         controller: "Player") -> bool:
        """Check whether a trigger dict matches the fired event."""
        trigger_event = trigger.get("event")
        if trigger_event != event:
            return False

        # controller-scoped triggers (upkeep, end step)
        if trigger_event in ("beginning_of_upkeep", "beginning_of_combat",
                             "end_of_turn"):
            trigger_ctrl = trigger.get("controller", "self")
            if trigger_ctrl == "self":
                return event_controller is controller
            return True  # "any"

        # subject-scoped triggers (dies, enters_battlefield, attacks, etc.)
        trigger_subject = trigger.get("subject", "this")
        if trigger_subject == "this":
            return subject is not None and subject.uid == uid
        elif trigger_subject == "creature":
            if subject is None or not subject.definition.is_creature:
                return False
            not_self = trigger.get("not") == "self"
            if not_self and subject.uid == uid:
                return False
            ctrl_filter = trigger.get("controller")
            if ctrl_filter == "you":
                return subject.controller is controller
            if ctrl_filter == "opponent":
                return subject.controller is not controller
            return True
        elif trigger_subject == "spell":
            # For "when you cast" triggers — subject would be a StackItem
            ctrl_filter = trigger.get("controller", "you")
            if ctrl_filter == "you" and event_controller is not controller:
                return False
            return True
        elif trigger_subject == "self":
            return subject is not None and subject.uid == uid

        return True

    def _push_ability(self, ability: dict, controller: "Player",
                      source_perm: "Permanent | None",
                      event_subject: "Permanent | None") -> None:
        """Create a StackItem for a triggered ability and push it."""
        from .stack import StackItem
        label = (source_perm.name if source_perm else "Triggered ability")
        item = StackItem(
            source_card=source_perm.definition if source_perm else None,
            controller=controller,
            effects=[],            # old-style effects list (unused)
            targets=[],
            label=label,
            schema_ability=ability,
            trigger_context={
                "this": source_perm,
                "event_subject": event_subject,
            },
        )
        self.game.stack.push(item)
        self.game._log(f"  Triggered: {label} ({ability.get('trigger', {}).get('event', '?')})")
