"""Draws the server pet as a small animated pixel picture.

Everything is drawn with plain Python on a grid of WIDTH x HEIGHT colors, so the bot needs no image library.
"""
import functools
import struct
import zlib

WIDTH, HEIGHT, SCALE = 80, 54, 6
CENTER, GROUND = 40, 47
OUTLINE, WHITE, PINK = 0x2B2233, 0xFFFFFF, 0xF58FA8

# name -> (fur, belly, ears and tail)
COLORS = {
    "ember": (0xF0824F, 0xFFE0B8, 0xC4502F),
    "mint": (0x6CCB9A, 0xE4F9DC, 0x338F78),
    "sky": (0x6FB1F0, 0xE3F3FF, 0x3D6FC4),
    "grape": (0xA98BE8, 0xF0E4FF, 0x6B4DB8),
    "rose": (0xF29BB7, 0xFFEAF0, 0xD0587F),
    "gold": (0xEBB457, 0xFFEFC9, 0xC07F2E),
    "cream": (0xF1DDB4, 0xFFF9EA, 0xCFA873),
    "raven": (0x3B4066, 0x5D6496, 0x272B49),
    "dusk": (0x5B3F73, 0x86649F, 0x3E2952),
    "fog": (0xA9AFC6, 0xDDE1EE, 0x737A9A),
    "paper": (0xFBF6E9, 0xFFFFFF, 0xD0463F),
    "ink": (0xE9ECF7, 0xFFFFFF, 0x3F5FA8),
    "shadow": (0x3A3157, 0x6A5C99, 0x8E5BE0),
    "blood": (0x43293D, 0x7C4562, 0xE0475B),
    "granite": (0x6E7489, 0x9BA2B8, 0x474C60),
    "onyx": (0x4A4560, 0x77709A, 0x2F2B42),
    "oak": (0xA5683A, 0xE2B04A, 0x74452A),
    "walnut": (0x6E4A6B, 0xE2B04A, 0x4B304C),
}
BRIGHT = ("ember", "mint", "sky", "grape", "rose")
# Every kind of pet, and the colors it can have. The first one is used for its small picture
SPECIES = {
    "cat": ("sky", *BRIGHT), "fox": BRIGHT, "axolotl": ("rose", *BRIGHT), "dragon": ("mint", *BRIGHT),
    "hound": ("gold", "cream"), "crow": ("raven", "dusk"), "squid": ("fog", "grape"), "figurine": ("paper", "ink"),
    "serpent": ("shadow", "blood"), "steed": ("shadow", "blood"), "knight": ("granite", "onyx"), "mimic": ("oak", "walnut"),
}
MOODS = ("happy", "okay", "sad")
# How big each stage is: (half the head's width, half its height, half the body's width, half its height)
SIZES = ((8, 7, 5, 4), (10, 8, 7, 6), (11, 9, 9, 8), (13, 10, 11, 9), (13, 10, 12, 9))

class Grid:
    """A picture in the making: {(x, y): color}."""

    def __init__(self):
        self.cells: dict[tuple[int, int], int] = {}

    def dot(self, x, y, color):
        self.cells[round(x), round(y)] = color

    def box(self, left, top, right, bottom, color):
        for y in range(round(top), round(bottom) + 1):
            for x in range(round(left), round(right) + 1):
                self.cells[x, y] = color

    def oval(self, cx, cy, rx, ry, color):
        for y in range(int(cy - ry) - 1, int(cy + ry) + 2):
            for x in range(int(cx - rx) - 1, int(cx + rx) + 2):
                if ((x - cx) / (rx + 0.3)) ** 2 + ((y - cy) / (ry + 0.3)) ** 2 <= 1:
                    self.cells[x, y] = color

    def triangle(self, a, b, c, color):
        def side(p, q, x, y):
            return (q[0] - p[0]) * (y - p[1]) - (q[1] - p[1]) * (x - p[0])
        xs, ys = zip(a, b, c)
        for y in range(round(min(ys)), round(max(ys)) + 1):
            for x in range(round(min(xs)), round(max(xs)) + 1):
                sides = [side(a, b, x, y), side(b, c, x, y), side(c, a, x, y)]
                if min(sides) >= 0 or max(sides) <= 0:
                    self.cells[x, y] = color

    def outline(self):
        for x, y in list(self.cells):
            for spot in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                self.cells.setdefault(spot, OUTLINE)

# --- Scenes ---

def sky(grid: Grid, *bands):
    height = GROUND - 5
    for y in range(height):
        grid.box(0, y, WIDTH - 1, y, bands[y * len(bands) // height])

def sprinkle(grid: Grid, spots, color):
    for x, y in spots:
        grid.dot(x, y, color)

STARS = ((6, 5), (14, 13), (21, 3), (28, 9), (52, 4), (59, 12), (66, 6), (74, 14), (9, 22), (70, 24), (17, 29), (63, 31), (3, 33), (77, 34))

def meadow(grid: Grid):
    sky(grid, 0x8FD3F5, 0xA5DEF7, 0xBEE9F8, 0xD8F3F5)
    for x, y in ((14, 9), (63, 13)):
        grid.oval(x, y, 7, 2, WHITE)
        grid.oval(x - 1, y - 2, 4, 2, WHITE)
    grid.oval(12, GROUND - 1, 24, 9, 0x8CCB6B)
    grid.oval(68, GROUND, 24, 11, 0x7DBF62)
    grid.box(0, GROUND - 5, WIDTH - 1, HEIGHT - 1, 0x6DB356)
    sprinkle(grid, ((5, 48), (22, 51), (60, 50), (74, 47)), 0xFFE066)
    sprinkle(grid, ((12, 45), (17, 48), (65, 46), (70, 52)), 0xFF9EBB)

def beach(grid: Grid):
    sky(grid, 0xFFB585, 0xFFC78F, 0xFFD9A0, 0xFFE8BD)
    grid.oval(64, 12, 6, 6, 0xFFF3C4)
    grid.box(0, 28, WIDTH - 1, GROUND - 6, 0x3FA7C9)
    sprinkle(grid, [(x + shift, y) for y, shift in ((31, 2), (34, 7), (38, 0)) for x in range(0, 78, 11) for shift in (shift, shift + 1)], 0x9DDDEB)
    grid.box(0, GROUND - 6, WIDTH - 1, HEIGHT - 1, 0xF2D497)
    grid.box(10, 20, 11, 43, 0x8A5A3B)
    for tip in ((1, 21), (4, 14), (18, 14), (21, 21)):
        grid.triangle((10, 17), (11, 20), tip, 0x3E9B5F)
    sprinkle(grid, ((25, 51), (57, 48), (72, 51), (6, 50)), 0xD9B06C)

def night(grid: Grid):
    sky(grid, 0x1D2148, 0x272C5C, 0x343A72, 0x454C88)
    sprinkle(grid, STARS, 0xFFF3C4)
    moon, bite = Grid(), Grid()
    moon.oval(65, 11, 6, 6, 0xFFF3C4)
    bite.oval(68, 9, 5, 5, 0)
    grid.cells.update({spot: color for spot, color in moon.cells.items() if spot not in bite.cells})
    grid.oval(14, GROUND, 25, 8, 0x27474F)
    grid.box(0, GROUND - 5, WIDTH - 1, HEIGHT - 1, 0x2F5A50)
    sprinkle(grid, ((8, 38), (20, 34), (58, 37), (73, 41)), 0xD8FF7A)

def snow(grid: Grid):
    sky(grid, 0x9FB9D9, 0xB3C9E3, 0xC8D9EC, 0xDCE8F4)
    for x, top in ((8, 21), (20, 27), (64, 26), (74, 19)):
        grid.box(x - 1, 37, x, GROUND - 5, 0x6B4A3A)
        for step in range(3):
            grid.triangle((x, top + step * 5), (x - 4 - step, top + 7 + step * 5), (x + 4 + step, top + 7 + step * 5), 0x3C7A67)
        grid.triangle((x, top), (x - 2, top + 3), (x + 2, top + 3), WHITE)
    grid.box(0, GROUND - 5, WIDTH - 1, HEIGHT - 1, 0xF4F8FC)
    sprinkle(grid, STARS, WHITE)

def space(grid: Grid):
    sky(grid, 0x120E26, 0x1A1335, 0x231845, 0x2E1F57)
    sprinkle(grid, STARS, WHITE)
    grid.oval(13, 13, 6, 6, 0xE58A5B)
    grid.box(4, 13, 22, 13, 0xFFD9A0)
    grid.oval(68, 10, 3, 3, 0x6FB1F0)
    grid.box(0, GROUND - 5, WIDTH - 1, HEIGHT - 1, 0x9C98AE)
    for x, y, size in ((9, 49, 4), (66, 51, 5), (73, 45, 2), (24, 52, 2)):
        grid.oval(x, y, size, 1, 0x7B768F)

SCENES = {"meadow": meadow, "beach": beach, "night": night, "snow": snow, "space": space}

SHADOWS = {"meadow": 0x4F8A45, "beach": 0xCBB07A, "night": 0x234640, "snow": 0xCBD8E6, "space": 0x77738A}

# --- Hats. x is the middle of the head, y its top row, w half its width ---

def party(grid, x, y, w):
    grid.triangle((x, y - 9), (x - 5, y + 1), (x + 5, y + 1), 0x4FB3E8)
    sprinkle(grid, ((x, y - 4), (x - 2, y - 1), (x + 2, y - 1)), 0xFFE066)
    grid.oval(x, y - 9, 1, 1, 0xFF6B8B)

def bow(grid, x, y, w):
    x += w // 2
    grid.triangle((x, y + 1), (x - 5, y - 3), (x - 5, y + 4), 0xE8486B)
    grid.triangle((x, y + 1), (x + 5, y - 3), (x + 5, y + 4), 0xE8486B)
    grid.box(x - 1, y, x + 1, y + 2, 0xFF9EBB)

def beanie(grid, x, y, w):
    grid.oval(x, y + 1, w - 3, 5, 0xD9503F)
    grid.box(x - w + 2, y + 1, x + w - 2, y + 3, WHITE)
    grid.oval(x, y - 5, 2, 2, WHITE)

def headset(grid, x, y, w):
    for step in range(-w, w + 1):
        grid.box(x + step, y - 2 + (step / w) ** 4 * 6, x + step, y - 1 + (step / w) ** 4 * 6, 0x3A3F4F)
    for side in (-1, 1):
        grid.box(x + side * w - 1, y + 4, x + side * w + 1, y + 10, 0x3A3F4F)
        grid.dot(x + side * w, y + 7, 0x5CFFB0)

def wizard(grid, x, y, w):
    grid.triangle((x + 3, y - 13), (x - 6, y), (x + 6, y), 0x5B3FA8)
    grid.oval(x, y + 1, w - 1, 1, 0x47308A)
    sprinkle(grid, ((x, y - 3), (x + 2, y - 7), (x - 2, y - 1), (x + 4, y - 1)), 0xFFE066)

def crown(grid, x, y, w):
    grid.box(x - 6, y - 1, x + 6, y + 2, 0xFFC93C)
    for step in (-5, 0, 5):
        grid.triangle((x + step, y - 6), (x + step - 2, y), (x + step + 2, y), 0xFFC93C)
    sprinkle(grid, ((x - 4, y + 1), (x + 4, y + 1)), 0x4FB3E8)
    grid.dot(x, y + 1, 0xE8486B)

HATS = {"party": party, "bow": bow, "beanie": beanie, "headset": headset, "wizard": wizard, "crown": crown}

# --- The pet ---

GOLD, RUBY, STEEL = 0xFFD257, 0xFF5468, 0xC9D2E3

class Body:
    """Where everything goes on a pet of some size, and what it is drawn on."""

    def __init__(self, color: str, stage: int, bob: int):
        self.fur, self.belly, self.trim = COLORS[color]
        self.stage, self.bob, self.x = stage, bob, CENTER
        self.head_w, self.head_h, self.body_w, self.body_h = SIZES[stage]
        self.body_y = GROUND - self.body_h
        self.head_y = self.body_y - self.body_h - self.head_h + 4 + bob
        self.top = self.head_y - self.head_h
        self.tail = self.x + self.body_w
        self.pet = Grid()

    def torso(self):
        self.pet.oval(self.x, self.body_y, self.body_w, self.body_h, self.fur)
        self.pet.oval(self.x, self.body_y + 1, self.body_w - 3, self.body_h - 1, self.belly)
        for side in (-1, 1):
            self.pet.oval(self.x + side * (self.body_w - 3), GROUND, 3, 1, self.fur)

    def add(self, part: Grid):
        """Puts an outlined part on top."""
        part.outline()
        self.pet.cells.update(part.cells)

    def head(self, muzzle=False):
        """Closes the outline of what is there, and puts the head on it so that ears and horns grow out of it."""
        self.pet.outline()
        head = Grid()
        head.oval(self.x, self.head_y, self.head_w, self.head_h, self.fur)
        if muzzle:
            head.oval(self.x, self.head_y + self.head_h - 3, self.head_w - 4, 3, self.belly)
        head.outline()
        self.pet.cells.update({
            spot: shade for spot, shade in head.cells.items() if shade != OUTLINE or spot[1] > self.head_y or spot not in self.pet.cells
        })

    def face(self, mood: str, blink: bool, *, eyes=OUTLINE, mouth=OUTLINE, nose=False, eye_y=None, spread=None):
        pet, x = self.pet, self.x
        spread, y = spread or self.head_w // 2, self.head_y + 1 if eye_y is None else eye_y
        for side in (-1, 1):
            ex = x + side * spread
            if blink:
                pet.box(ex - 1, y + 1, ex + 1, y + 1, eyes)
            elif mood == "sad":
                pet.box(ex - 1, y, ex + 1, y + 2, eyes)
                pet.box(ex - 1, y - 1, ex + 1, y - 1, self.trim)
                pet.dot(ex, y, WHITE)
            else:
                pet.box(ex - 1, y - 1, ex + 1, y + 2, eyes)
                pet.dot(ex - 1, y - 1, WHITE)
            if mood == "happy":
                pet.box(ex + side * 2 - 1, y + 3, ex + side * 2 + 1, y + 3, PINK)
        if mood == "sad":
            pet.box(x + spread, y + 4 + self.bob, x + spread, y + 5 + self.bob, 0x7FD4FF)
        if mouth is None:
            return
        y += 4
        if nose:
            pet.box(x - 1, y - 2, x + 1, y - 2, mouth)
        if mood == "sad":
            pet.box(x - 1, y, x + 1, y, mouth)
            sprinkle(pet, ((x - 2, y + 1), (x + 2, y + 1)), mouth)
        else:
            sprinkle(pet, ((x - 2, y - 1), (x + 2, y - 1), (x - 1, y), (x + 1, y), (x, y)), mouth)
            if mood == "happy":
                pet.dot(x, y, PINK)
                pet.dot(x, y + 1, mouth)

def dragon(b: Body, mood, blink):
    pet, x, tail = b.pet, b.x, b.tail
    pet.triangle((tail - 3, GROUND - 4), (tail - 2, GROUND), (tail + 8, GROUND - 3), b.fur)
    pet.triangle((tail + 6, GROUND - 6), (tail + 6, GROUND), (tail + 10, GROUND - 4), b.trim)
    for side in (-1, 1):
        if b.stage >= 2:
            edge = x + side * (b.body_w - 2)
            pet.triangle((edge, b.body_y - 4), (edge, b.body_y + 3), (edge + side * (4 + b.stage * 2), b.body_y - 7 + b.bob * 2), b.trim)
        pet.triangle((x + side * 3, b.top + 2), (x + side * 7, b.top + 3), (x + side * (6 + b.stage // 2), b.top - 3 - b.stage // 2), b.belly)
    b.torso()
    b.head()
    b.face(mood, blink)

def pointy_ears(b: Body, tall: int):
    for side in (-1, 1):
        edge = b.x + side * b.head_w
        b.pet.triangle((b.x + side * 2, b.top + 1), (edge, b.top + 6), (edge - side, b.top - tall), b.trim)
        b.pet.triangle((b.x + side * 5, b.top + 2), (edge - side, b.top + 4), (edge - side * 2, b.top - tall + 3), PINK)

def fox(b: Body, mood, blink):
    b.pet.oval(b.tail + 3, GROUND - 6 + b.bob, 5, 3 + b.stage // 2, b.trim)
    b.pet.oval(b.tail + 7, GROUND - 8 + b.bob, 2, 2, b.belly)
    pointy_ears(b, 5)
    b.torso()
    b.head(muzzle=True)
    b.face(mood, blink, nose=True)

def cat(b: Body, mood, blink):
    b.pet.box(b.tail - 2, GROUND - 2, b.tail + 5, GROUND, b.trim)
    b.pet.box(b.tail + 4, GROUND - 8 - b.stage + b.bob, b.tail + 6, GROUND - 1, b.trim)
    pointy_ears(b, 4)
    b.torso()
    b.head(muzzle=True)
    b.face(mood, blink, nose=True)

def axolotl(b: Body, mood, blink):
    b.pet.triangle((b.tail - 3, GROUND - 7), (b.tail - 3, GROUND), (b.tail + 9, GROUND - 2 + b.bob), b.fur)
    for side in (-1, 1):
        edge = b.x + side * b.head_w
        for drop in (-3, 1, 5):
            b.pet.triangle((edge - side * 2, b.head_y + drop - 1), (edge - side * 2, b.head_y + drop + 1), (edge + side * 5, b.head_y + drop * 1.6 - 2), b.trim)
    b.torso()
    b.head()
    b.face(mood, blink)

def hound(b: Body, mood, blink):
    """A golden dog that knows more than it lets on."""
    b.pet.triangle((b.tail - 3, GROUND - 6), (b.tail - 2, GROUND - 1), (b.tail + 8, GROUND - 11 + b.bob * 3), b.trim)
    b.torso()
    b.head(muzzle=True)
    ears = Grid()
    for side in (-1, 1):
        ears.oval(b.x + side * b.head_w, b.head_y + 1, 2, b.head_h - 3, b.trim)
    b.add(ears)
    b.pet.oval(b.x, b.body_y - b.body_h + 5, b.body_w - 4, 0, 0x4F74C9)
    b.pet.box(b.x, b.body_y - b.body_h + 6, b.x, b.body_y - b.body_h + 7, GOLD)
    b.face(mood, blink, nose=True)

def crow(b: Body, mood, blink):
    """A crow with a monocle."""
    pet, x = b.pet, b.x
    for side in (-1, 1):
        pet.triangle((x + side * (b.body_w - 3), b.body_y - 5), (x + side * (b.body_w - 3), b.body_y + 4), (x + side * (b.body_w + 6), b.body_y + 5 - b.bob * 4), b.trim)
        pet.box(x + side * 3 - 1, GROUND - 1, x + side * 3 + 1, GROUND, GOLD)
    for step in (-3, 0, 3):
        pet.triangle((x + step - 2, b.top + 2), (x + step + 2, b.top + 2), (x + step + 2, b.top - 4), b.trim)
    pet.oval(x, b.body_y - 1, b.body_w, b.body_h, b.fur)
    pet.oval(x, b.body_y, b.body_w - 3, b.body_h - 1, b.belly)
    b.head()
    b.face(mood, blink, eyes=0xF4F1FF, mouth=None)
    eye, y = b.head_w // 2, b.head_y + 1
    for side in (-1, 1):  # Pupils
        if not blink:
            pet.box(x + side * eye, y, x + side * eye, y + 1, OUTLINE)
    for step in range(-3, 4):
        for spot in ((eye + step, -3), (eye + step, 4), (eye - 3, step), (eye + 3, step)):
            if abs(step) < 3 or spot[1] == 3:
                pet.dot(x + spot[0], y + spot[1], GOLD)
    for step in range(5):  # Its chain
        pet.dot(x + eye + 3 + step % 2, y + 4 + step, GOLD)
    beak = Grid()
    beak.triangle((x - 2, y + 2), (x + 2, y + 2), (x, y + (5 if mood == "sad" else 6)), GOLD)
    b.add(beak)

def squid(b: Body, mood, blink):
    """Something with tentacles that lives in the gray fog."""
    pet, x = b.pet, b.x
    for number, place in enumerate((-1, -0.55, 0.55, 1, -0.2, 0.2)):
        root, sway = x + place * b.body_w * 0.8, (1 if (number + b.bob) % 2 else -1)
        for step in range(b.body_h + 4):
            spot = root + place * step * 0.5 + (sway if step > b.body_h // 2 else 0)
            pet.box(spot - 1, GROUND - b.body_h - 4 + step, spot + 1, GROUND - b.body_h - 4 + step, b.fur if number % 2 else b.trim)
        pet.oval(root + place * (b.body_h + 4) * 0.5 + sway * 2, GROUND, 2, 1, b.fur if number % 2 else b.trim)
    b.head_y += 3
    b.top -= 2
    pet.oval(x, b.head_y - 5, b.head_w - 2, b.head_h, b.fur)
    b.head()
    pet.oval(x - b.head_w // 2, b.head_y - b.head_h + 1, 2, 1, b.belly)
    b.face(mood, blink, eyes=0x3B3557)
    for number, (dx, dy) in enumerate(((-17, 3), (17, 0), (-14, -12), (15, -13))):  # Fog
        mist = Grid()
        mist.oval(x + dx * (0.7 + b.stage * 0.1) + (b.bob if number % 2 else -b.bob), b.head_y + dy, 4, 0, 0xEEF0F7)
        pet.cells = mist.cells | pet.cells

def figurine(b: Body, mood, blink):
    """A paper doll that takes your bad luck for you."""
    pet, x = b.pet, b.x
    shoulder = b.body_y - b.body_h + 2
    for side in (-1, 1):
        pet.triangle((x, shoulder + 1), (x + side * (b.body_w + 5), b.body_y - 1 - b.bob * 3), (x + side * (b.body_w + 3), b.body_y + 4 - b.bob * 3), b.fur)
    pet.triangle((x, shoulder - 5), (x - b.body_w - 2, GROUND), (x + b.body_w + 2, GROUND), b.fur)
    pet.box(x - b.body_w + 4, b.body_y + 1, x + b.body_w - 4, b.body_y + 3, b.trim)
    pet.box(x - 1, b.body_y + 4, x + 1, GROUND - 1, b.trim)
    b.head()
    hair = Grid()
    hair.oval(x, b.head_y - 2, b.head_w, b.head_h - 1, 0x33304A)
    face = Grid()
    face.oval(x, b.head_y + 3, b.head_w - 2, b.head_h - 3, b.fur)
    b.add(hair)
    pet.cells.update(face.cells)
    b.face(mood, blink)

def serpent(b: Body, mood, blink):
    """A snake made of shadow."""
    pet, x = b.pet, b.x
    coil = b.body_w + 4
    pet.triangle((x + coil - 4, GROUND - 3), (x + coil - 4, GROUND + 1), (x + coil + 8, GROUND - 6 + b.bob * 2), b.trim)
    pet.outline()
    for step in range(3):
        ring = Grid()
        ring.oval(x, GROUND - 2 - step * (b.body_h // 2), coil - step * 3, 3, b.fur)
        ring.oval(x, GROUND - 1 - step * (b.body_h // 2), coil - 4 - step * 3, 1, b.belly)
        b.add(ring)
    neck = Grid()
    neck.box(x - 3, b.head_y, x + 3, GROUND - b.body_h - 1, b.fur)
    neck.box(x - 1, b.head_y, x + 1, GROUND - b.body_h - 1, b.belly)
    b.add(neck)
    hood = Grid()
    hood.oval(x, b.head_y + 3, b.head_w + 4, b.head_h - 2, b.trim)
    b.add(hood)
    b.head()
    b.face(mood, blink, eyes=0xC9A6FF if b.trim == COLORS["shadow"][2] else 0xFFB3BE, mouth=0xE9E1FF)
    if not blink:
        pet.box(x, b.head_y + 7, x, b.head_y + 9, RUBY)
        sprinkle(pet, ((x - 1, b.head_y + 10), (x + 1, b.head_y + 10)), RUBY)

def steed(b: Body, mood, blink):
    """A black horse that walks through dreams."""
    pet, x = b.pet, b.x
    for step in range(5):  # Its tail and mane burn
        pet.triangle((b.tail - 3, GROUND - 9 + step), (b.tail - 1, GROUND - 5 + step), (b.tail + 6 + step % 2, GROUND - 12 + step * 3 + b.bob), b.trim)
    for step in range(6):
        side = -1 if step % 2 else 1
        pet.triangle((x + side * 2, b.top + 2 + step), (x + side * (b.head_w - 1), b.top + 5 + step * 2), (x + side * (b.head_w + 2 + b.bob), b.top - 2 + step * 3), b.trim)
    for side in (-1, 1):
        pet.triangle((x + side * 3, b.top + 2), (x + side * 7, b.top + 3), (x + side * 7, b.top - 5), b.fur)
    b.torso()
    for side in (-1, 1):
        pet.box(x + side * (b.body_w - 3) - 3, GROUND, x + side * (b.body_w - 3) + 3, GROUND + 1, STEEL)
    b.head()
    pet.triangle((x - 3, b.top + 1), (x + 3, b.top + 1), (x, b.top + 6), b.trim)
    muzzle = Grid()
    muzzle.oval(x, b.head_y + b.head_h - 2, b.head_w - 3, 3, b.belly)
    b.add(muzzle)
    sprinkle(pet, ((x - 3, b.head_y + b.head_h - 3), (x + 3, b.head_y + b.head_h - 3)), OUTLINE)
    b.face(mood, blink, eyes=RUBY, mouth=None, eye_y=b.head_y - 1)
    pet.box(x - 2, b.head_y + b.head_h - 1, x + 2, b.head_y + b.head_h - 1, OUTLINE)

def knight(b: Body, mood, blink):
    """A stone knight with ruby eyes."""
    pet, x = b.pet, b.x
    b.torso()
    pet.box(x - b.body_w + 3, b.body_y, x + b.body_w - 3, b.body_y + 1, b.trim)
    b.head()
    helmet = Grid()
    helmet.oval(x, b.head_y, b.head_w, b.head_h, b.fur)
    helmet.box(x - 1, b.top - 3, x + 1, b.head_y - 2, b.belly)
    b.add(helmet)
    pet.box(x - b.head_w + 2, b.head_y, x + b.head_w - 2, b.head_y + 4, 0x1E1A2A)
    for step in (-3, 0, 3):
        pet.box(x + step, b.head_y + 6, x + step, b.head_y + b.head_h - 2, b.trim)
    b.face("okay" if mood == "happy" else mood, blink, eyes=RUBY, mouth=None)
    reach = b.body_w + 3
    sword = Grid()
    sword.box(x + reach, GROUND - 17 - b.stage * 2 + b.bob, x + reach + 1, GROUND - 5, STEEL)
    sword.box(x + reach - 2, GROUND - 5, x + reach + 3, GROUND - 5, GOLD)
    sword.box(x + reach, GROUND - 4, x + reach + 1, GROUND - 2, b.trim)
    b.add(sword)
    shield = Grid()
    shield.box(x - reach - 4, GROUND - 11, x - reach + 3, GROUND - 6, b.trim)
    shield.triangle((x - reach - 4, GROUND - 5), (x - reach + 3, GROUND - 5), (x - reach - 0.5, GROUND), b.trim)
    shield.box(x - reach - 1, GROUND - 9, x - reach, GROUND - 4, GOLD)
    b.add(shield)

def mimic(b: Body, mood, blink):
    """A treasure chest that bites."""
    pet, x = b.pet, b.x
    wide, tall = b.head_w + 4, b.body_h + 3
    gap = 5 + b.stage // 2 + b.bob
    lip = GROUND - tall
    lid = lip - gap
    b.top = lid - b.head_h
    pet.box(x - wide + 1, lid, x + wide - 1, lip, 0x1E1A2A)  # The dark inside
    pet.outline()
    top = Grid()
    top.oval(x, lid, wide, b.head_h, b.fur)
    top.cells = {spot: shade for spot, shade in top.cells.items() if spot[1] <= lid}
    top.box(x - wide, lid - 1, x + wide, lid, b.belly)
    for side in (-1, 1):
        top.box(x + side * (wide - 4) - 1, lid - b.head_h + 4, x + side * (wide - 4), lid, b.belly)
    b.add(top)
    chest = Grid()
    chest.box(x - wide, lip, x + wide, GROUND, b.fur)
    chest.box(x - wide, lip, x + wide, lip + 1, b.belly)
    chest.box(x - wide, GROUND - 3, x + wide, GROUND - 3, b.trim)
    b.add(chest)
    b.face(mood, blink, eyes=0x2B1B22, mouth=None, eye_y=lid - 5, spread=wide // 2 - 1)
    for step in range(-wide + 1, wide - 1, 4):
        pet.triangle((step + x, lid + 1), (step + x + 2, lid + 1), (step + x + 1, lid + 2), WHITE)
        pet.triangle((step + x, lip - 1), (step + x + 2, lip - 1), (step + x + 1, lip - 3), WHITE)
    tongue = Grid()
    tongue.box(x - 2, lip - 1, x + 2, lip + 4 + b.bob, RUBY)
    if mood != "sad":
        b.add(tongue)
    else:
        pet.box(x - 1, lip + 1, x + 1, lip + 4, 0x6B4A2A)

def draw_pet(species: str, color: str, stage: int, mood: str, hat: str | None, bob: int, blink: bool) -> Grid:
    body = Body(color, stage, bob)
    PAINTERS[species](body, mood, blink)
    if hat:
        worn = Grid()
        HATS[hat](worn, body.x, body.top, body.head_w)
        body.add(worn)
    return body.pet

PAINTERS = {
    "cat": cat, "fox": fox, "axolotl": axolotl, "dragon": dragon, "hound": hound, "crow": crow,
    "squid": squid, "figurine": figurine, "serpent": serpent, "steed": steed, "knight": knight, "mimic": mimic,
}

def draw_frame(species, color, stage, mood, hat, scene, bob, blink) -> list[list[int]]:
    picture = Grid()
    SCENES[scene](picture)
    if stage == len(SIZES) - 1:  # The last stage glows
        for angle, (x, y) in enumerate(((14, 27), (66, 24), (21, 13), (59, 9), (12, 41), (69, 39))):
            if angle % 2 == bob:
                picture.box(x - 1, y, x + 1, y, 0xFFE066)
                picture.box(x, y - 1, x, y + 1, 0xFFE066)
                picture.dot(x, y, WHITE)
    shadow = SIZES[stage][2] + 5
    picture.oval(CENTER, GROUND + 2, shadow, 1, SHADOWS[scene])
    picture.cells.update(draw_pet(species, color, stage, mood, hat, bob, blink).cells)
    return [[picture.cells.get((x, y), OUTLINE) for x in range(WIDTH)] for y in range(HEIGHT)]

# --- Writing the GIF ---

def compress(pixels: bytes, bits: int) -> bytes:
    """GIF's own compression (LZW)."""
    clear, stop = 1 << bits, (1 << bits) + 1
    out, held, held_bits = bytearray(), 0, 0
    size = bits + 1
    table = {}
    next_code = stop + 1

    def put(code):
        nonlocal held, held_bits
        held |= code << held_bits
        held_bits += size
        while held_bits >= 8:
            out.append(held & 255)
            held >>= 8
            held_bits -= 8

    put(clear)
    current = pixels[0]
    for pixel in pixels[1:]:
        code = table.get((current, pixel))
        if code is not None:
            current = code
            continue
        put(current)
        if next_code < 4096:
            table[current, pixel] = next_code
            if next_code == 1 << size and size < 12:
                size += 1
            next_code += 1
        else:
            put(clear)
            table, next_code, size = {}, stop + 1, bits + 1
        current = pixel
    put(current)
    put(stop)
    if held_bits:
        out.append(held & 255)
    return bytes(out)

def write_gif(frames: list[tuple[list[list[int]], int]]) -> bytes:
    """frames: [(rows of colors, how long it shows in 1/100 s)]. Loops forever."""
    colors = sorted({color for rows, _ in frames for row in rows for color in row})
    bits = max(2, (len(colors) - 1).bit_length())
    number = {color: index for index, color in enumerate(colors)}
    palette = b"".join(color.to_bytes(3, "big") for color in colors).ljust(3 << bits, b"\0")

    gif = bytearray(b"GIF89a" + struct.pack("<HHBBB", WIDTH * SCALE, HEIGHT * SCALE, 0xF0 | bits - 1, 0, 0) + palette)
    gif += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01\0\0\0"
    before = None
    for rows, duration in frames:
        # Only the part that changed since the last frame
        changed = [(x, y) for y in range(HEIGHT) for x in range(WIDTH) if before is None or rows[y][x] != before[y][x]] or [(0, 0)]
        left, right = min(x for x, _ in changed), max(x for x, _ in changed) + 1
        top, bottom = min(y for _, y in changed), max(y for _, y in changed) + 1
        pixels = b"".join(b"".join(bytes([number[color]]) * SCALE for color in row[left:right]) * SCALE for row in rows[top:bottom])
        gif += b"\x21\xF9\x04\x04" + struct.pack("<H", duration) + b"\0\0"
        gif += b"\x2C" + struct.pack("<HHHHB", *(value * SCALE for value in (left, top, right - left, bottom - top)), 0) + bytes([bits])
        data = compress(pixels, bits)
        for start in range(0, len(data), 255):
            block = data[start:start + 255]
            gif += bytes([len(block)]) + block
        gif += b"\0"
        before = rows
    return bytes(gif + b"\x3B")

@functools.lru_cache(maxsize=64)
def pet_picture(species: str, color: str, stage: int, mood: str, hat: str | None, scene: str) -> bytes:
    """The animated picture as a GIF file. Takes a moment the first time, so run it off the event loop."""
    slow = 90 if mood == "sad" else 45
    beats = ((0, False, slow), (1, False, slow), (0, False, slow), (1, True, 18), (1, False, slow))
    return write_gif([(draw_frame(species, color, stage, mood, hat, scene, bob, blink), duration) for bob, blink, duration in beats])

@functools.lru_cache(maxsize=None)
def portrait(species: str) -> bytes:
    """A small still picture without a background, as a PNG file."""
    size, scale = 40, 3
    cells = draw_pet(species, SPECIES[species][0], 1, "happy", None, 0, False).cells
    rows = []
    for y in range(size):
        spots = [cells.get((x + CENTER - size // 2 + 2, y + GROUND + 3 - size)) for x in range(size)]
        row = b"".join((b"\0\0\0\0" if spot is None else spot.to_bytes(3, "big") + b"\xff") * scale for spot in spots)
        rows.append((b"\0" + row) * scale)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    header = struct.pack(">IIBBBBB", size * scale, size * scale, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")
