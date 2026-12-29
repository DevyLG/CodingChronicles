"""Every creature the pet can be: its name, where it is found and how cogs/pet_art.py draws it."""
import re
from typing import NamedTuple

class Creature(NamedTuple):
    name: str
    world: str | None   # None for the ones a pet can hatch as, but that can't be found
    tier: int
    rarity: str
    shape: str          # A painter in cogs/pet_art.py
    colors: tuple       # The first one is used for its small picture
    parts: tuple        # Details for the painter

WORLDS = {"fog": ("🌫️", "The Gray Fog"), "realm": ("🌑", "The Dream Realm"), "arc": ("🌸", "The Endless Arc")}
TIERS = 10
# Each set of ten, in the order they are listed below
RARITIES = ("common",) * 5 + ("rare",) * 3 + ("legendary",) * 2

BRIGHT = ("ember", "mint", "sky", "grape", "rose")
STARTERS = """
Alley Cat: beast sky,ember,mint,grape,rose pointy muzzle cat
Lantern Fox: beast ember,mint,sky,grape,rose pointy muzzle brush
Moon Axolotl: axolotl rose,ember,mint,sky,grape
Little Dragon: dragon mint,ember,sky,grape,rose
"""

# One line per creature: name: shape colors parts. Ten lines make a tier: five common, three rare and two legendary ones.
# Names are saved in the database, so never rename or move one. The drawings are our own; the names nod to the two novels.
FOG = """
Seer Hound: beast gold,cream floppy muzzle collar whip
Paper Figurine: figurine paper,ink
Gutter Rat: beast ash round muzzle whip
Apprentice Moth: moth cream
Candle Wisp: candle cream
Spectator Cat: beast silver pointy muzzle cat collar
Bottled Slime: slime mint bottle
Monocle Crow: bird raven,dusk monocle
Lucky Clown: figurine rose ruff
Tarot Hare: beast paper long puff ruff

Sailor Gull: bird silver scarf
Reading Bookling: book oak
Sleepless Owl: bird walnut tufts wideeyes
Corpse Collector: robe ash
Hunter Pup: beast rust pointy muzzle brush scarf
Bard Finch: bird sun crest
Marauder Raccoon: beast fog round muzzle brush mask
Clock Sprite: clock gold
Fog Dweller: squid fog,grape mist
Secret Prayer: robe grape runes

Magician Rabbit: beast ink long puff cape
Mystery Pryer: eye sky
Gargoyle Kitten: beast granite pointy bat cat
Nightmare Lamb: beast onyx floppy ram puff
Pipe Goblin: beast moss long scarf
Drowned Lantern: lantern storm
Arson Imp: beast lava horns whip
Whispering Mask: mask paper
Psychic Jelly: squid rose glow
Rose Bishop: robe blood thorns

Faceless Doll: figurine fog faceless
Folding Crane: bird paper crest
Wraith Page: ghost paper
Plague Toad: slime toxic horns
Deep Sea Angler: fish abyss lure
Interrogator Mole: beast walnut round collar monocle
Tomb Beetle: crab gold horns
Marionette Fox: figurine ember pointy strings
Living Grimoire: book blood manyeyes
Midnight Poet: robe night moon

Bog Mermaid: fish mint hair
Wind Blessed Swallow: bird sky featherwings
Steam Golem: golem rust pipes
Hypnotist Snake: serpent gold wideeyes
Church Bat: bat raven
Alchemy Homunculus: slime coral bottle runes
Gravewarden: robe bone lanternarm
Dream Walker Ram: beast grape ram puff moon
Parasite Worm: worm silver clocks
Desire Apostle: beast plum horns bat whip

Winged Letter: book paper featherwings
Ghost Ship Captain: bones storm captain
Vampire Viscount: beast ash pointy cape fangs
Iron Blooded Boar: beast rust pointy muzzle tusks spikes
Werewolf Tailor: beast dusk pointy muzzle brush scarf mane
Moon Puppet: figurine silver moon
Prophet Turtle: turtle moss runes
Bizarro Sorcerer: squid plum tophat
Hanged Acolyte: robe onyx chains
Mirror Maiden: mask silver hair

Undying Gardener: tree moss flowers
Thunder Hawk: bird storm lightning
Mind Dragon: dragon fog runes
Calamity Goat: beast blood floppy ram thirdeye
Astral Whale: fish night stars
Knight of Dawn: knight sun halo
Lawless Judge: robe ink scales
Undersea Tyrant: squid abyss horns lightning
Time Worm: worm paper clocks halo
Scholar of Yore: ghost gold monocle book

Silver Knight: knight silver cape
Demoness Weaver: spider rose hair
Corpse Cathedral: golem bone candles
Star Gazer Sphinx: beast sand round mane collar featherwings
Mist Leviathan: serpent fog mist horns
Weather Warlock: robe storm lightning
Miracle Invoker: figurine gold halo cape
Door Keeper: door night stars
Attendant of Mysteries: ghost fog tophat strings
Queen of Red Moon: moth blood moon crownlet

Angel of Paper: figurine paper featherwings halo
Scarlet Priest: golem blood flames
Ocean Sovereign: fish storm crownlet lightning
Nation of Night: ghost night moon stars
Twilight Giant: golem sun halo
Wheel of Fortune: clock plum runes featherwings
Mercury Serpent: serpent silver featherwings runes
Black Sun Eye: eye onyx flames
Chained Moon: door blood moon chains
Angel of Imagination: dragon sky featherwings halo

White Tower: door paper runes manyeyes
Justice Lion: beast sun round mane whip halo scales
Tyrant of Storms: bird abyss lightning crownlet
Evernight Lady: robe raven moon stars
Eternal Sun: lantern sun halo flames
Mother of Earth: tree gold flowers halo
Error: clock onyx monocle manyeyes
Door of Stars: door sky stars halo
Lord in the Fog: robe fog mist crownlet strings
The Fool: figurine grape ruff tophat halo
"""

REALM = """
Shadow Serpent: serpent shadow,blood
Shell Digger: crab rust
Bone Rat: bones bone
Ash Crawler: worm ash
Coral Wolf: beast coral pointy muzzle brush
Hollow Puppy: beast onyx floppy muzzle whip
Black Sand Beetle: crab onyx
Stone Saint: knight granite,onyx sword shield
Glass Moth: moth frost
Marvelous Chest: mimic oak,walnut

Tide Centipede: worm abyss spikes
Dusk Raven: bird shadow crest
Thornling: tree walnut thorns
Mud Golem: golem oak
Blind Hound: beast bone floppy muzzle blindfold
Needle Spider: spider raven
Rust Armor: knight rust
Dream Steed: steed shadow,blood
Echo Shade: ghost shadow
Lost Sleeper: beast sky round puff blindfold moon

Carapace Guard: crab blood spikes
Marsh Lurker: slime moss manyeyes
Bone Stitcher: bones ash scarf
Crimson Stag: beast blood long antlers
Cinder Bat: bat lava
Frost Yeti: golem frost horns
Wailing Spirit: ghost frost chains
Mountain Tyrant: beast ash pointy muzzle horns manyeyes
Silent Puppet: figurine onyx strings
Weaver Hatchling: spider grape runes

Drowned Soldier: knight abyss
Vine Strangler: tree toxic manyeyes
Razor Mantis: crab toxic blades
Ember Salamander: axolotl lava
Sand Devourer: worm sand fangs
Fallen Squire: bones raven sword
Jade Tortoise: turtle mint horns
Nightmare Clown: figurine blood ruff fangs
Obsidian Panther: beast onyx pointy muzzle cat runes
Memory Keeper: lantern shadow runes

Iron Centurion: crab granite blades horns
Forest Wraith: ghost moss antlers
Spire Messenger: bat bone featherwings
Dread Shark: fish granite fangs
Chain Prisoner: golem raven chains
Temple Lynx: beast gold pointy muzzle cat collar runes
Hundred Eyes: eye toxic manyeyes
Mirror Beast: beast silver pointy muzzle mane spikes
Lord of Ash: robe ash flames
Mimic Library: mimic dusk manyeyes

Sunken Colossus: golem storm spikes
Blood Lotus: tree blood flowers
Ivory Wyrm: serpent bone horns
Hollow Bride: figurine frost hair
Wandering Lighthouse: lantern bone
Soul Reaper: robe shadow blades
Storm Gryphon: bird gold featherwings lightning
Hive Mother: spider toxic crownlet
Black Knight: knight onyx sword cape horns
Soul Eating Tree: tree onyx souls

Glacier Mammoth: beast frost floppy tusks mane
Night Reaver: bat night blades
Burning Husk: bones lava flames
Forgotten Idol: golem gold manyeyes
Lure of the Deep: fish shadow lure manyeyes
Jade Queen: moth mint crownlet
War Beast: beast rust pointy muzzle tusks blades mane
Prince of Nothing: mask onyx crownlet
Shadow Fiend: beast shadow horns spikes whip flames
Winter Beast: beast paper pointy muzzle brush antlers runes

Bone Tyrant: bones bone crownlet cape
Desert Pharaoh: robe sand crownlet scales
Plague Star: eye blood stars
Titan Crab: crab storm spikes crownlet
Tangled Horror: squid blood manyeyes
Blade Dancer: figurine silver blades
Abyssal Drake: dragon abyss horns
Dragon of Ivory: dragon bone halo
Dragon of Dread: dragon onyx horns flames
Moonlight Huntress: beast silver pointy muzzle brush moon

Cursed Reflection: ghost silver chains crownlet
Terror of the Deep: serpent abyss manyeyes fangs
Mountain that Walks: turtle granite spikes horns
Hunger: mimic blood spikes
Sun Devourer: worm lava fangs halo
Fallen Star: lantern night stars
Unholy Cathedral: door bone thorns manyeyes
Nameless Terror: eye shadow flames manyeyes
King of Swords: knight blood blades crownlet
Queen of Shadows: robe plum crownlet blades

Oblivion: door shadow souls
Unbroken Titan: golem lava horns flames
World Serpent: serpent toxic crownlet spikes
Heart of Winter: tree frost souls halo
Ravenous Moon: eye frost moon fangs
Endless Night: bird night stars moon
Dead God: bones gold halo spikes
Dreaming Titan: golem shadow stars moon
Weaver of Fate: spider night runes halo
Lord of Shadows: robe night crownlet flames sword
"""

# The animals of this group are our own. They nod to what happens in popular anime, and never copy a character
ARC = """
Dumpling Hamster: beast cream round puff chefhat
Shrine Cat: beast paper pointy muzzle cat collar
Volley Chick: bird raven ball
Academy Pup: beast sky floppy muzzle whip ribbon
Ramen Raccoon: beast walnut round muzzle brush mask scarf
Bamboo Rabbit: beast rose long puff bamboo
Goggle Gecko: axolotl mint goggles
Idol Songbird: bird rose ribbon stars
Ninja Fox Kit: beast ember pointy muzzle brush headband
Straw Hat Monkey: beast oak round muzzle whip strawhat

Rooftop Sparrow: bird walnut scarf
Slingshot Tanuki: beast rust round muzzle brush mask goggles
Shuriken Mouse: beast ash round muzzle whip headband
Koi Racer: fish coral goggles
Study Hall Owl: bird fog tufts wideeyes glasses
Alchemist Lion Cub: beast sun round mane runes
Esper Kitten: beast grape pointy muzzle cat orb
Drift Ferret: beast cream round muzzle brush goggles scarf
Thunderclap Squirrel: beast storm pointy muzzle brush lightning sword
Magical Lamb: beast rose floppy puff ribbon wand stars

Ghost Hunter Pup: beast onyx floppy muzzle whip sword
Tennis Penguin: bird ink ball
Gravity Goldfish: fish ember orb
Hot Spring Capybara: beast oak round muzzle flowers
Mecha Beetle: crab silver visor
Water Blade Otter: beast sky round muzzle whip haori sword
Three Blade Shark: fish moss blades sword
Notebook Bat: bat onyx book
Little Hero Hare: beast moss long muzzle puff scarf lightning
Blindfold Snow Leopard: beast silver pointy muzzle cat blindfold aura

Flower Card Crane: bird paper crest flowers
Tiny Detective Shiba: beast gold pointy muzzle brush glasses collar
Reborn Jellyfish: squid sky glow
Boxing Joey: beast rust long muzzle whip headband
Kitchen Piglet: beast rose floppy muzzle whip chefhat
Buzzsaw Beaver: beast walnut round muzzle tusks blades
Wall Scout Swallow: bird moss cape blades
Time Leap Tabby: beast coral pointy muzzle cat clocks
Golden Aura Monkey: beast sun round muzzle whip spiky aura
Odd Jobs Samurai Pup: beast silver floppy muzzle puff haori sword

Shy Guitar Gerbil: beast plum round muzzle whip ribbon
Dojo Panda: beast ink round muzzle mask headband bamboo
Dunking Red Panda: beast ember round muzzle brush mask ball
Poolside Dolphin: fish sky ball
Skating Swan: bird paper crownlet
Guild Salamander: axolotl coral scarf flames
Twin Blade Boar: beast storm pointy muzzle tusks blades
Caped Hero Tortoise: turtle sun cape
Moonfang Wolf: beast onyx pointy muzzle brush spiky sword moon
Steel Arm Lion: beast gold round mane visor runes

Wall Breaker Bear: beast rust round muzzle spikes
Forest Spirit Deer: beast moss long antlers flowers
Delivery Kitten: beast onyx pointy muzzle cat ribbon featherwings
Hunter Exam Badger: beast ash round muzzle brush goggles collar
Virtual Hedgehog: beast ink round muzzle spikes sword
Card Catcher Owl: bird rose tufts wideeyes wand ribbon
Midnight Cafe Weasel: beast paper round muzzle brush monocle scarf
Elder Mage Goat: beast paper floppy ram wand
Blazing Heart Owl: bird lava tufts flames haori sword
Devil Contract Fox: beast blood pointy muzzle brush horns chains

Robot Rhino: beast silver round muzzle visor horns
Bounty Hunter Coyote: beast sand pointy muzzle brush strawhat scarf
Bathhouse Toad: slime moss ribbon
Shogi Tortoise: turtle oak glasses book
Gate Gecko: axolotl fog runes
Sand Ninja Tanuki: beast sand round muzzle brush mask headband runes
Exorcist Rook: bird night chains halo
Puppet Master Spider: spider ash strings
Fire Fist Phoenix: bird lava featherwings flames
Moon Princess Rabbit: beast paper long puff moon crownlet wand

Black Sword Bull: beast onyx floppy horns sword cape
Night Class Bat: bat plum glasses
Dungeon Cook Armadillo: turtle sand chefhat
Right Hand Octopus: squid coral manyeyes
Masquerade Meerkat: beast sand round muzzle mask ribbon cape
Threadmoon Spider: spider paper moon strings
Bizarre Peacock: bird plum crest stars crownlet
Flame Colonel Panther: beast night pointy muzzle cat flames collar
Seven Wish Serpent: serpent toxic antlers orb halo
Cursed King Tiger: beast blood round muzzle whip manyeyes crownlet

Purple Unit Stag: beast plum long antlers visor
Psychic Badger: beast onyx round muzzle orb aura
Wandering Moth Healer: moth moss book
Battleship Whale: fish granite pipes lightning
Demon Lord Kid: beast dusk floppy ram cape
Shadow Army Panther: beast shadow pointy muzzle cat blades aura
Frozen Moon Crane: bird frost crest moon sword
Masked Strategist Cobra: serpent grape monocle cape
Nine Tailed Kitsune: beast ember pointy muzzle tails runes
Rumbling Bear: beast rust round muzzle spiky spikes lightning

Mountain Sage Toad: slime toxic horns book
Celestial Koi: fish gold stars halo
Zodiac Ox: beast sand floppy horns runes
Thousand Crane Spirit: bird paper featherwings flowers halo
Thunder God Weasel: beast storm round muzzle brush blades lightning
Galaxy Wolf: beast night pointy muzzle brush stars aura
Infinite Sky Owl: bird sky tufts wideeyes orb halo
Demon King Lion: beast onyx round mane horns flames crownlet
Sun God Monkey: beast paper round muzzle whip strawhat aura halo
Silver Instinct Dragon: dragon silver spiky aura stars
"""

# Pets that people asked for, on top of the ten in their set: name: group world rarity shape colors parts
EXTRAS = """
Oni Tiger: arc 3 legendary beast oni round muzzle whip horns fangs tigerstripes club
"""

def key_of(name: str) -> str:
    return re.sub(r"\W+", "_", name.lower())

def read_extras(text: str) -> dict[str, Creature]:
    creatures = {}
    for line in filter(None, text.splitlines()):
        name, look = line.split(": ")
        world, tier, rarity, shape, colors, *parts = look.split()
        creatures[key_of(name)] = Creature(name, world, int(tier), rarity, shape, tuple(colors.split(",")), tuple(parts))
    return creatures

def read(text: str, world: str | None) -> dict[str, Creature]:
    creatures = {}
    for index, line in enumerate(line for line in text.splitlines() if line):
        name, look = line.split(": ")
        shape, colors, *parts = look.split()
        tier, place = divmod(index, len(RARITIES))
        creatures[key_of(name)] = Creature(
            name, world, tier + 1 if world else 0, RARITIES[place] if world else "common", shape, tuple(colors.split(",")), tuple(parts)
        )
    return creatures

STARTING = read(STARTERS, None)
CREATURES = STARTING | read(FOG, "fog") | read(REALM, "realm") | read(ARC, "arc") | read_extras(EXTRAS)
# What an egg can hatch into: the starters and a few that are easy to like
EGGS = (*STARTING, "monocle_crow", "seer_hound", "fog_dweller", "paper_figurine", "shadow_serpent", "dream_steed", "stone_saint", "marvelous_chest", "shrine_cat", "dumpling_hamster", "bamboo_rabbit", "ninja_fox_kit")

# (world, tier) -> its creatures: ten, and the extra ones last
SETS: dict[tuple[str, int], list[str]] = {}
for key, creature in CREATURES.items():
    if creature.world:
        SETS.setdefault((creature.world, creature.tier), []).append(key)
