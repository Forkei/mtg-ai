from enum import Enum, auto


class Color(Enum):
    WHITE = "W"
    BLUE = "U"
    BLACK = "B"
    RED = "R"
    GREEN = "G"
    COLORLESS = "C"


class CardType(Enum):
    LAND = "Land"
    CREATURE = "Creature"
    INSTANT = "Instant"
    SORCERY = "Sorcery"
    ARTIFACT = "Artifact"
    ENCHANTMENT = "Enchantment"


class Zone(Enum):
    LIBRARY = "library"
    HAND = "hand"
    BATTLEFIELD = "battlefield"
    GRAVEYARD = "graveyard"
    STACK = "stack"
    EXILE = "exile"


class Phase(Enum):
    BEGINNING = "beginning"
    MAIN1 = "main1"
    COMBAT = "combat"
    MAIN2 = "main2"
    ENDING = "ending"


class Step(Enum):
    UNTAP = "untap"
    UPKEEP = "upkeep"
    DRAW = "draw"
    PRECOMBAT_MAIN = "precombat_main"
    BEGIN_COMBAT = "begin_combat"
    DECLARE_ATTACKERS = "declare_attackers"
    DECLARE_BLOCKERS = "declare_blockers"
    COMBAT_DAMAGE = "combat_damage"
    END_COMBAT = "end_combat"
    POSTCOMBAT_MAIN = "postcombat_main"
    END = "end"
    CLEANUP = "cleanup"


class Keyword(Enum):
    FLYING = "flying"
    TRAMPLE = "trample"
    FIRST_STRIKE = "first_strike"
    DOUBLE_STRIKE = "double_strike"
    VIGILANCE = "vigilance"
    LIFELINK = "lifelink"
    DEATHTOUCH = "deathtouch"
    HASTE = "haste"
    REACH = "reach"
    INDESTRUCTIBLE = "indestructible"
    HEXPROOF = "hexproof"
    FLASH = "flash"


class EffectType(Enum):
    DEAL_DAMAGE = auto()
    GAIN_LIFE = auto()
    LOSE_LIFE = auto()
    DRAW_CARDS = auto()
    DISCARD = auto()
    DESTROY_PERMANENT = auto()
    EXILE_PERMANENT = auto()
    COUNTER_SPELL = auto()
    ADD_MANA = auto()
    CREATE_TOKEN = auto()
    PUMP = auto()          # +X/+Y until end of turn
    GIVE_KEYWORD = auto()  # grant keyword until end of turn


class TargetType(Enum):
    PLAYER = "player"
    CREATURE = "creature"
    PERMANENT = "permanent"
    SPELL = "spell"
    ANY = "any"
