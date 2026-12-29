"""Draws the server pet as a small animated pixel picture.

Everything is drawn with plain Python on a grid of WIDTH x HEIGHT colors, so the bot needs no image library.
"""
import colorsys
import functools
import struct
import zlib

from cogs.pet_creatures import CREATURES

WIDTH, HEIGHT, SCALE = 80, 54, 6
CENTER, GROUND = 40, 47
OUTLINE, WHITE, PINK = 0x2B2233, 0xFFFFFF, 0xF58FA8

# name -> (fur, belly, ears and tail)
COLORS = {
    "ember": (0xF0824F, 0xFFE0B8, 0xC4502F), "mint": (0x6CCB9A, 0xE4F9DC, 0x338F78), "sky": (0x6FB1F0, 0xE3F3FF, 0x3D6FC4),
    "grape": (0xA98BE8, 0xF0E4FF, 0x6B4DB8), "rose": (0xF29BB7, 0xFFEAF0, 0xD0587F), "gold": (0xEBB457, 0xFFEFC9, 0xC07F2E),
    "cream": (0xF1DDB4, 0xFFF9EA, 0xCFA873), "coral": (0xF47F72, 0xFFD9CC, 0xB8404F), "sun": (0xFFD95A, 0xFFF6CF, 0xE8963A),
    "sand": (0xDDBB82, 0xF7E6C1, 0xA67C48), "silver": (0xC3CCDD, 0xF3F6FC, 0x7F8CA8), "frost": (0xB5E3F2, 0xF2FCFF, 0x62A5CC),
    "bone": (0xE8E0CC, 0xFBF7EC, 0xA89A7C), "paper": (0xFBF6E9, 0xFFFFFF, 0xD0463F), "ink": (0xE9ECF7, 0xFFFFFF, 0x3F5FA8),
    "fog": (0xA9AFC6, 0xDDE1EE, 0x737A9A), "ash": (0x8D8A93, 0xC4C0C9, 0x5C5964), "granite": (0x6E7489, 0x9BA2B8, 0x474C60),
    "rust": (0xB4623C, 0xE5A878, 0x7D3E2A), "oak": (0xA5683A, 0xE2B04A, 0x74452A), "moss": (0x7D9950, 0xCFDC9B, 0x4F6B35),
    "toxic": (0x93CF3F, 0xE3F7A8, 0x4C8A35), "storm": (0x5577A8, 0xA9C4E6, 0x34507E), "plum": (0x9C4F96, 0xDFA9D6, 0x6A2F6C),
    "walnut": (0x6E4A6B, 0xC79AB0, 0x4B304C), "raven": (0x3B4066, 0x5D6496, 0x272B49), "dusk": (0x5B3F73, 0x86649F, 0x3E2952),
    "shadow": (0x3A3157, 0x6A5C99, 0x8E5BE0), "blood": (0x5A2436, 0x96485C, 0xE0475B), "onyx": (0x4A4560, 0x77709A, 0x2F2B42),
    "abyss": (0x1F4A5E, 0x3F8495, 0x35C4B5), "lava": (0x51302F, 0xF07A35, 0xFF5B36), "night": (0x2B3266, 0x5661A6, 0xE9C46A),
    "oni": (0xDB4A3E, 0xFFDDB5, 0x6E1D2C),
}
# What glows in the dark ones, whose eyes would not be seen otherwise
GLOW = {
    "walnut": 0xFFE08A, "raven": 0xF4F1FF, "dusk": 0xFFD0F5, "shadow": 0xC9A6FF, "blood": 0xFFB3BE, "onyx": 0xFF6B7D,
    "abyss": 0x8CFFF0, "lava": 0xFFD257, "night": 0xFFF0B0, "granite": 0xFF5468,
}
MOODS = ("happy", "okay", "sad")
# How big each stage is: (half the head's width, half its height, half the body's width, half its height)
SIZES = ((8, 7, 5, 4), (10, 8, 7, 6), (11, 9, 9, 8), (13, 10, 11, 9), (13, 10, 12, 9), (13, 10, 12, 9))
CHAMPION, MYTHIC = 4, 5  # The stages that glow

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

def fogpalace(grid: Grid):
    sky(grid, 0x6F7690, 0x858CA6, 0x9BA2BA, 0xB2B8CC)
    for x in (6, 20, 60, 74):
        grid.box(x - 3, 6, x + 3, GROUND - 5, 0x59607A)
        grid.box(x - 1, 6, x, GROUND - 5, 0x6B7390)
        grid.box(x - 5, 4, x + 5, 6, 0x4A5069)
    grid.box(0, 0, WIDTH - 1, 3, 0x4A5069)
    grid.box(0, GROUND - 5, WIDTH - 1, HEIGHT - 1, 0x9AA0B6)
    for x, y in ((14, 33), (66, 30), (30, 20), (52, 17), (5, 24), (76, 20)):
        grid.oval(x, y, 8, 1, 0xC9CEDD)
    sprinkle(grid, ((13, 12), (27, 9), (40, 7), (52, 10), (67, 13), (33, 14)), 0xD9304F)
    sprinkle(grid, ((10, 50), (30, 52), (56, 51), (72, 49)), 0xC9CEDD)

def shadowrealm(grid: Grid):
    sky(grid, 0x17121F, 0x231A2E, 0x33243F, 0x4B3150)
    grid.oval(62, 13, 8, 8, 0xE6DDF5)
    grid.oval(62, 13, 6, 6, 0x0D0A12)
    for x, top, wide in ((5, 14, 5), (14, 25, 4), (24, 31, 3), (57, 30, 3), (75, 21, 5)):
        grid.triangle((x, top), (x - wide, GROUND - 5), (x + wide, GROUND - 5), 0x8C2F45)
        grid.triangle((x, top), (x, GROUND - 5), (x + wide, GROUND - 5), 0x6A2338)
    grid.box(0, GROUND - 5, WIDTH - 1, HEIGHT - 1, 0x201A29)
    sprinkle(grid, ((8, 47), (20, 51), (60, 48), (70, 52), (30, 52)), 0x6B5C86)

def throne(grid: Grid):
    sky(grid, 0x14143A, 0x221F55, 0x35306F, 0x514689)
    sprinkle(grid, STARS, 0xFFE97A)
    for step in range(12):
        grid.triangle((40, 26), (40 + step * 9 - 52, 0), (40 + step * 9 - 49, 0), 0x6A5DA8)
    grid.box(22, 8, 58, GROUND, 0x7A3B4E)
    grid.box(25, 11, 55, GROUND, 0xA3485A)
    for x in (22, 58):
        grid.box(x - 2, 6, x + 2, GROUND, 0xFFC93C)
        grid.oval(x, 4, 3, 3, 0xFFE97A)
    grid.triangle((40, 0), (24, 9), (56, 9), 0xFFC93C)
    grid.oval(40, 6, 2, 2, 0xE8486B)
    grid.box(0, GROUND - 5, WIDTH - 1, HEIGHT - 1, 0x3A3268)
    grid.box(12, GROUND - 3, 68, HEIGHT - 1, 0xB52F45)

SCENES = {
    "meadow": meadow, "beach": beach, "night": night, "snow": snow, "space": space,
    "fogpalace": fogpalace, "shadowrealm": shadowrealm, "throne": throne,
}

SHADOWS = {
    "meadow": 0x4F8A45, "beach": 0xCBB07A, "night": 0x234640, "snow": 0xCBD8E6, "space": 0x77738A,
    "fogpalace": 0x7B829B, "shadowrealm": 0x120E18, "throne": 0x7F1F33,
}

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

def tophat(grid, x, y, w):
    grid.box(x - w + 1, y, x + w - 1, y + 1, 0x33304A)
    grid.box(x - 5, y - 9, x + 5, y - 1, 0x33304A)
    grid.box(x - 5, y - 3, x + 5, y - 2, 0xFFC93C)

def halo(grid, x, y, w):
    for step in range(-8, 9):
        for side in (-1, 1):
            grid.dot(x + step, y - 5 + side * round((1 - (step / 8) ** 2) ** 0.5 * 2), 0xFFE97A)

def eclipse(grid, x, y, w):
    for step in range(-2, 3):
        grid.triangle((x + step * 3, y - 11 + abs(step) * 2), (x + step * 3 - 2, y), (x + step * 3 + 2, y), 0x3A2C52)
    grid.box(x - 8, y - 1, x + 8, y + 1, 0x3A2C52)
    grid.oval(x, y - 3, 2, 2, 0xE6DDF5)
    grid.oval(x, y - 3, 1, 1, 0x0D0A12)

HATS = {
    "party": party, "bow": bow, "beanie": beanie, "headset": headset, "wizard": wizard, "crown": crown,
    "tophat": tophat, "halo": halo, "eclipse": eclipse,
}

# --- The pet ---

GOLD, RUBY, STEEL, DARK = 0xFFD257, 0xFF5468, 0xC9D2E3, 0x1E1A2A

class Body:
    """Where everything goes on a pet of some size, and what it is drawn on. Painters may move head_y, top and the like for what follows."""

    def __init__(self, color: str, stage: int, bob: int, mood: str, blink: bool, parts: tuple):
        self.fur, self.belly, self.trim = shades(color)
        self.shiny = color.endswith("*")
        self.eyes = GLOW.get(color.rstrip("*"), OUTLINE)
        self.stage, self.bob, self.x, self.mood, self.blink, self.parts = stage, bob, CENTER, mood, blink, parts
        self.head_w, self.head_h, self.body_w, self.body_h = SIZES[stage]
        self.body_y = GROUND - self.body_h
        self.head_y = self.body_y - self.body_h - self.head_h + 4 + bob
        self.top = self.head_y - self.head_h
        self.tail = self.x + self.body_w
        self.pet = Grid()

    def has(self, part: str) -> bool:
        return part in self.parts

    def torso(self):
        self.pet.oval(self.x, self.body_y, self.body_w, self.body_h, self.fur)
        self.pet.oval(self.x, self.body_y + 1, self.body_w - 3, self.body_h - 1, self.belly)
        for side in (-1, 1):
            self.pet.oval(self.x + side * (self.body_w - 3), GROUND, 3, 1, self.fur)

    def add(self, part: Grid):
        """Puts an outlined part on top."""
        part.outline()
        self.pet.cells.update(part.cells)

    def behind(self, part: Grid):
        """Puts an outlined part under everything that is there."""
        part.outline()
        self.pet.cells = part.cells | self.pet.cells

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

    def face(self, *, eyes=None, mouth=True, nose=False, eye_y=None, spread=None):
        pet, x, mood = self.pet, self.x, self.mood
        eyes = eyes or self.eyes
        ink = OUTLINE if eyes == OUTLINE else 0xE9E1FF
        spread, y = spread or self.head_w // 2, self.head_y + 1 if eye_y is None else eye_y
        self.eye, self.eye_y = spread, y
        if self.has("faceless"):
            return
        if self.has("mask"):
            for side in (-1, 1):
                pet.oval(x + side * spread, y + 1, 3, 2, self.trim)
            eyes = ink = GOLD
        for side in (-1, 1):
            ex = x + side * spread
            if self.has("blindfold"):
                continue
            if self.has("wideeyes"):
                pet.oval(ex, y, 3, 3, GOLD)
            if self.blink:
                pet.box(ex - 1, y + 1, ex + 1, y + 1, eyes)
            elif mood == "sad":
                pet.box(ex - 1, y, ex + 1, y + 2, eyes)
                pet.box(ex - 1, y - 1, ex + 1, y - 1, self.trim)
                pet.dot(ex, y, WHITE)
            else:
                pet.box(ex - 1, y - 1, ex + 1, y + 2, eyes)
                pet.dot(ex - 1, y - 1, WHITE)
                if eyes != OUTLINE:
                    pet.box(ex, y, ex, y + 1, DARK)
            if mood == "happy" and mouth:
                pet.box(ex + side * 2 - 1, y + 3, ex + side * 2 + 1, y + 3, PINK)
        if self.has("blindfold"):
            pet.box(x - self.head_w + 1, y - 1, x + self.head_w - 1, y + 1, self.trim)
        if self.has("thirdeye"):
            pet.box(x - 1, y - 5, x + 1, y - 4, GOLD)
            pet.dot(x, y - 4, RUBY)
        if mood == "sad":
            pet.box(x + spread, y + 4 + self.bob, x + spread, y + 5 + self.bob, 0x7FD4FF)
        if not mouth:
            return
        y += 4
        if nose:
            pet.box(x - 1, y - 2, x + 1, y - 2, OUTLINE)
            ink = OUTLINE
        if mood == "sad":
            pet.box(x - 1, y, x + 1, y, ink)
            sprinkle(pet, ((x - 2, y + 1), (x + 2, y + 1)), ink)
        else:
            sprinkle(pet, ((x - 2, y - 1), (x + 2, y - 1), (x - 1, y), (x + 1, y), (x, y)), ink)
            if mood == "happy":
                pet.dot(x, y, PINK)
                pet.dot(x, y + 1, ink)
        if self.has("fangs"):
            for side in (-1, 1):
                pet.box(x + side * 2, y, x + side * 2, y + 1, WHITE)

# --- One painter for each shape ---

def beast(b: Body):
    """Anything with four paws. Its ears, tail and muzzle are parts."""
    pet, x, tail = b.pet, b.x, b.tail
    if b.has("mane"):
        for step in range(-3, 4):
            pet.triangle((x + step * 3 - 3, b.head_y), (x + step * 3 + 3, b.head_y), (x + step * (b.head_w / 2.2), b.head_y - b.head_h - 4 + abs(step) * 3), b.trim)
        pet.oval(x, b.head_y + 1, b.head_w + 4, b.head_h + 1, b.trim)
    if b.has("brush"):
        pet.oval(tail + 3, GROUND - 6 + b.bob, 5, 3 + b.stage // 2, b.trim)
        pet.oval(tail + 7, GROUND - 8 + b.bob, 2, 2, b.belly)
    elif b.has("cat"):
        pet.box(tail - 2, GROUND - 2, tail + 5, GROUND, b.trim)
        pet.box(tail + 4, GROUND - 8 - b.stage + b.bob, tail + 6, GROUND - 1, b.trim)
    elif b.has("whip"):
        pet.triangle((tail - 3, GROUND - 6), (tail - 2, GROUND - 1), (tail + 8, GROUND - 11 + b.bob * 3), b.trim)
    elif b.has("puff"):
        pet.oval(tail + 1, GROUND - 5, 3, 3, b.belly)
    for side in (-1, 1):
        edge = x + side * b.head_w
        if b.has("pointy"):
            tall = 5 if b.has("brush") else 4
            pet.triangle((x + side * 2, b.top + 1), (edge, b.top + 6), (edge - side, b.top - tall), b.trim)
            pet.triangle((x + side * 5, b.top + 2), (edge - side, b.top + 4), (edge - side * 2, b.top - tall + 3), PINK)
        elif b.has("round"):
            pet.oval(edge - side * 2, b.top + 2, 3, 3, b.trim)
            pet.oval(edge - side * 2, b.top + 2, 1, 1, PINK)
        elif b.has("long"):
            pet.oval(x + side * (b.head_w // 2), b.top - 3 + b.bob, 2, 6, b.fur)
            pet.oval(x + side * (b.head_w // 2), b.top - 3 + b.bob, 0, 4, PINK)
    b.torso()
    b.head(muzzle=b.has("muzzle"))
    if b.has("floppy"):
        ears = Grid()
        for side in (-1, 1):
            ears.oval(x + side * b.head_w, b.head_y + 1, 2, b.head_h - 3, b.trim)
        b.add(ears)
    b.face(nose=b.has("muzzle") or b.has("long"))

def dragon(b: Body):
    pet, x, tail = b.pet, b.x, b.tail
    pet.triangle((tail - 3, GROUND - 4), (tail - 2, GROUND), (tail + 8, GROUND - 3), b.fur)
    pet.triangle((tail + 6, GROUND - 6), (tail + 6, GROUND), (tail + 10, GROUND - 4), b.trim)
    for side in (-1, 1):
        if b.stage >= 1 and not b.has("featherwings"):
            edge = x + side * (b.body_w - 2)
            pet.triangle((edge, b.body_y - 4), (edge, b.body_y + 3), (edge + side * (4 + b.stage * 2), b.body_y - 7 + b.bob * 2), b.trim)
        if not b.has("horns"):
            pet.triangle((x + side * 3, b.top + 2), (x + side * 7, b.top + 3), (x + side * (6 + b.stage // 2), b.top - 3 - b.stage // 2), b.belly)
    b.torso()
    b.head()
    b.face()

def axolotl(b: Body):
    b.pet.triangle((b.tail - 3, GROUND - 7), (b.tail - 3, GROUND), (b.tail + 9, GROUND - 2 + b.bob), b.fur)
    for side in (-1, 1):
        edge = b.x + side * b.head_w
        for drop in (-3, 1, 5):
            b.pet.triangle((edge - side * 2, b.head_y + drop - 1), (edge - side * 2, b.head_y + drop + 1), (edge + side * 5, b.head_y + drop * 1.6 - 2), b.trim)
    b.torso()
    b.head()
    b.face()

def bird(b: Body):
    pet, x = b.pet, b.x
    if not b.has("featherwings"):
        for side in (-1, 1):
            pet.triangle((x + side * (b.body_w - 3), b.body_y - 5), (x + side * (b.body_w - 3), b.body_y + 4), (x + side * (b.body_w + 6), b.body_y + 5 - b.bob * 4), b.trim)
    for side in (-1, 1):
        pet.box(x + side * 3 - 1, GROUND - 1, x + side * 3 + 1, GROUND, GOLD)
        if b.has("tufts"):
            pet.triangle((x + side * 3, b.top + 1), (x + side * b.head_w, b.top + 5), (x + side * b.head_w, b.top - 3), b.trim)
    if b.has("monocle") or b.has("crest"):
        for step in (-3, 0, 3):
            pet.triangle((x + step - 2, b.top + 2), (x + step + 2, b.top + 2), (x + step + 2, b.top - (4 if b.has("monocle") else 7 - abs(step))), b.trim)
    pet.oval(x, b.body_y - 1, b.body_w, b.body_h, b.fur)
    pet.oval(x, b.body_y, b.body_w - 3, b.body_h - 1, b.belly)
    b.head()
    b.face(mouth=False)
    beak, y = Grid(), b.head_y + 1
    beak.triangle((x - 2, y + 2), (x + 2, y + 2), (x, y + (5 if b.mood == "sad" else 6)), GOLD if b.fur != COLORS["sun"][0] else 0xE8763A)
    b.add(beak)

def squid(b: Body):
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
    if b.has("glow"):
        sprinkle(pet, ((x + 4, b.top + 5), (x + 6, b.top + 9), (x - 7, b.top + 10), (x, b.top + 3)), GOLD)
    b.face()

def figurine(b: Body):
    """A paper doll."""
    pet, x = b.pet, b.x
    shoulder = b.body_y - b.body_h + 2
    pale = 0xFFF1E0 if b.eyes != OUTLINE or b.shiny or b.fur in (COLORS["ember"][0], COLORS["grape"][0], COLORS["gold"][0]) else b.fur
    for side in (-1, 1):
        pet.triangle((x, shoulder + 1), (x + side * (b.body_w + 5), b.body_y - 1 - b.bob * 3), (x + side * (b.body_w + 3), b.body_y + 4 - b.bob * 3), b.fur)
    pet.triangle((x, shoulder - 5), (x - b.body_w - 2, GROUND), (x + b.body_w + 2, GROUND), b.fur)
    pet.box(x - b.body_w + 4, b.body_y + 1, x + b.body_w - 4, b.body_y + 3, b.trim)
    pet.box(x - 1, b.body_y + 4, x + 1, GROUND - 1, b.trim)
    if b.has("pointy"):
        for side in (-1, 1):
            pet.triangle((x + side * 2, b.top + 1), (x + side * b.head_w, b.top + 6), (x + side * (b.head_w - 1), b.top - 5), b.trim)
    b.head()
    hair, face = Grid(), Grid()
    hair.oval(x, b.head_y - 2, b.head_w, b.head_h - 1, 0x33304A if b.fur != COLORS["grape"][0] else 0x4A3428)
    face.oval(x, b.head_y + 3, b.head_w - 2, b.head_h - 3, pale)
    if not b.has("pointy"):
        b.add(hair)
    pet.cells.update(face.cells)
    b.face(eyes=OUTLINE)

def serpent(b: Body):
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
    b.face()
    if not b.blink:
        pet.box(x, b.head_y + 7, x, b.head_y + 9, RUBY)
        sprinkle(pet, ((x - 1, b.head_y + 10), (x + 1, b.head_y + 10)), RUBY)

def steed(b: Body):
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
    b.face(eyes=RUBY, mouth=False, eye_y=b.head_y - 1)
    pet.box(x - 2, b.head_y + b.head_h - 1, x + 2, b.head_y + b.head_h - 1, OUTLINE)

def knight(b: Body):
    pet, x = b.pet, b.x
    b.torso()
    pet.box(x - b.body_w + 3, b.body_y, x + b.body_w - 3, b.body_y + 1, b.trim)
    b.head()
    helmet = Grid()
    helmet.oval(x, b.head_y, b.head_w, b.head_h, b.fur)
    helmet.box(x - 1, b.top - (0 if b.has("crownlet") else 3), x + 1, b.head_y - 2, b.belly)
    b.add(helmet)
    pet.box(x - b.head_w + 2, b.head_y, x + b.head_w - 2, b.head_y + 4, DARK)
    for step in (-3, 0, 3):
        pet.box(x + step, b.head_y + 6, x + step, b.head_y + b.head_h - 2, b.trim)
    b.face(eyes=b.eyes if b.eyes != OUTLINE else GOLD, mouth=False)

def mimic(b: Body):
    pet, x = b.pet, b.x
    wide, tall = b.head_w + 4, b.body_h + 3
    gap = 5 + b.stage // 2 + b.bob
    lip = GROUND - tall
    lid = lip - gap
    b.top, b.head_y = lid - b.head_h, lid
    pet.box(x - wide + 1, lid, x + wide - 1, lip, DARK)  # The dark inside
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
    b.face(mouth=False, eye_y=lid - 5, spread=wide // 2 - 1)
    for step in range(-wide + 1, wide - 1, 4):
        pet.triangle((step + x, lid + 1), (step + x + 2, lid + 1), (step + x + 1, lid + 2), WHITE)
        pet.triangle((step + x, lip - 1), (step + x + 2, lip - 1), (step + x + 1, lip - 3), WHITE)
    tongue = Grid()
    tongue.box(x - 2, lip - 1, x + 2, lip + 4 + b.bob, RUBY)
    if b.mood != "sad":
        b.add(tongue)

def crab(b: Body):
    pet, x = b.pet, b.x
    wide, tall = b.head_w + 4, b.head_h
    b.head_y = GROUND - tall - 1 + b.bob
    b.top = b.head_y - tall
    for side in (-1, 1):
        for step in range(3):
            root = x + side * (wide - 5 + step * 2)
            pet.triangle((root - 1, GROUND - 7), (root + 1, GROUND - 7), (root + side * (3 + step * 2), GROUND + 1), b.trim)
        if not b.has("blades"):
            arm = x + side * (wide + 3)
            pet.box(arm - 1, b.head_y - 2, arm + 1, b.head_y + 4, b.trim)
            pet.oval(arm, b.head_y - 5 - b.bob, 4, 4, b.fur)
            pet.triangle((arm - 1, b.head_y - 10 - b.bob), (arm + 1, b.head_y - 10 - b.bob), (arm, b.head_y - 5 - b.bob), OUTLINE)
    pet.outline()
    shell = Grid()
    shell.oval(x, b.head_y, wide, tall, b.fur)
    shell.oval(x, b.head_y - tall + 4, wide - 5, 2, b.trim)
    shell.oval(x, b.head_y + tall - 2, wide - 4, 2, b.belly)
    b.add(shell)
    b.face()

def spider(b: Body):
    pet, x = b.pet, b.x
    b.head_y = GROUND - b.head_h - 3 + b.bob
    b.top = b.head_y - b.head_h
    for side in (-1, 1):
        for step in range(3):
            knee = (x + side * (b.head_w + 10 - step * 3), b.head_y - 9 + step * 6)
            foot = (x + side * (b.head_w + 14 - step * 4 - step % 2 * b.bob), GROUND + 1)
            for part in range(17):
                pet.dot(x + (knee[0] - x) * part / 16, b.head_y + (knee[1] - b.head_y) * part / 16, b.trim)
                pet.dot(knee[0] + (foot[0] - knee[0]) * part / 16, knee[1] + (foot[1] - knee[1]) * part / 16, b.trim)
    pet.oval(x, b.top - 1, b.body_w + 1, b.body_h - 1, b.fur)
    pet.oval(x, b.top - 4, 3, 2, b.trim)
    b.head()
    b.face()
    glow = b.eyes if b.eyes != OUTLINE else DARK
    for spot in (-4, -1, 1, 4):
        pet.box(x + spot, b.head_y - 4, x + spot, b.head_y - 3, glow)
    b.top -= b.body_h - 2

def ghost(b: Body):
    pet, x = b.pet, b.x
    bottom = GROUND - 2 - b.bob * 2
    b.head_y = bottom - b.head_h - b.body_h + 1
    b.top = b.head_y - b.head_h
    pet.oval(x, b.head_y, b.head_w, b.head_h, b.fur)
    pet.box(x - b.head_w, b.head_y, x + b.head_w, bottom - 3, b.fur)
    for step in range(-b.head_w, b.head_w + 1):
        pet.box(x + step, bottom - 3, x + step, bottom - 3 + (3 if (step + b.head_w + b.bob * 2) % 6 < 3 else 0), b.fur)
    for side in (-1, 1):
        pet.oval(x + side * (b.head_w + 1), b.head_y + b.head_h, 3, 2, b.fur)
    pet.outline()
    pet.oval(x, b.head_y + b.head_h + 2, b.head_w - 4, b.body_h - 4, b.belly)
    b.face()

def eye(b: Body):
    """A floating eyeball."""
    pet, x = b.pet, b.x
    size = b.head_w + 1
    b.head_y = GROUND - size - 7 - b.bob
    b.top, b.eye, b.eye_y = b.head_y - size, 0, b.head_y
    for place in (-0.7, -0.25, 0.25, 0.7):
        for step in range(8):
            pet.box(x + place * size + (step // 3 % 2) * (1 if b.bob else -1), b.head_y + size - 4 + step, x + place * size + 1, b.head_y + size - 4 + step, b.trim)
    pet.oval(x, b.head_y, size, size, b.fur)
    pet.outline()
    if b.blink:
        pet.box(x - size + 3, b.head_y, x + size - 3, b.head_y, OUTLINE)
        return
    lid = 3 if b.mood == "sad" else 0
    white = Grid()
    white.oval(x, b.head_y, size - 2, size - 4, 0xFFF8EE)
    white.oval(x, b.head_y, size - 6, size - 5, b.trim)
    white.oval(x, b.head_y, 2, size - 6, OUTLINE)
    white.box(x - 3, b.head_y - 3, x - 2, b.head_y - 2, WHITE)
    pet.cells.update({spot: shade for spot, shade in white.cells.items() if spot[1] > b.head_y - size + 4 + lid * 2})
    if b.has("fangs"):
        for step in (-4, 0, 4):
            pet.triangle((x + step - 1, b.head_y + size - 3), (x + step + 1, b.head_y + size - 3), (x + step, b.head_y + size), WHITE)
    if b.mood == "sad":
        pet.box(x + 5, b.head_y + 5 + b.bob, x + 5, b.head_y + 7 + b.bob, 0x7FD4FF)

def bones(b: Body):
    pet, x = b.pet, b.x
    light, shade = (b.fur, b.trim) if b.eyes == OUTLINE else (0xE8E0CC, 0xA89A7C)
    for side in (-1, 1):
        pet.box(x + side * 3 - 1, b.body_y + 3, x + side * 3, GROUND - 1, light)
        pet.box(x + side * 4 - 2, GROUND, x + side * 4 + 1, GROUND, light)
        arm = x + side * (b.body_w - 1)
        pet.box(arm - 1, b.body_y - 3 - b.bob, arm, b.body_y + 4 - b.bob, light)
    pet.box(x - 1, b.body_y - b.body_h, x, GROUND - 3, light)
    for step in range(0, b.body_h, 3):
        pet.box(x - b.body_w + 4, b.body_y - b.body_h + 4 + step, x + b.body_w - 4, b.body_y - b.body_h + 4 + step, light)
    pet.outline()
    if b.eyes != OUTLINE:  # Rags
        pet.box(x - b.body_w + 4, b.body_y + 1, x + b.body_w - 4, b.body_y + 4, b.trim)
    skull = Grid()
    skull.oval(x, b.head_y - 1, b.head_w, b.head_h - 1, light)
    skull.box(x - b.head_w + 4, b.head_y + b.head_h - 4, x + b.head_w - 4, b.head_y + b.head_h, light)
    b.add(skull)
    eye, y = b.head_w // 2, b.head_y + 1
    for side in (-1, 1):
        pet.oval(x + side * eye, y, 2, 1 if b.blink else 3 - (b.mood == "sad"), DARK)
        if not b.blink:
            pet.box(x + side * eye, y, x + side * eye, y + 1, b.eyes if b.eyes != OUTLINE else GOLD)
        if b.mood == "happy":
            pet.box(x + side * (eye + 2) - 1, y + 4, x + side * (eye + 2), y + 4, PINK)
    pet.triangle((x - 1, y + 3), (x + 1, y + 3), (x, y + 1), shade)
    for step in range(-b.head_w + 6, b.head_w - 5, 2):
        pet.box(x + step, b.head_y + b.head_h - 1, x + step, b.head_y + b.head_h, OUTLINE)
    if b.mood == "sad":
        pet.box(x + eye, y + 4 + b.bob, x + eye, y + 5 + b.bob, 0x7FD4FF)
    b.eye, b.eye_y = eye, y

def tree(b: Body):
    pet, x = b.pet, b.x
    bark, wood = (0x7A5236, 0x9C7049) if b.eyes == OUTLINE else (0x4A3B4F, 0x67556D)
    trunk = b.head_w - 2
    b.head_y = GROUND - b.head_h - 1
    crown = b.head_y - b.head_h - 1 + b.bob
    pet.box(x - trunk + 1, crown, x + trunk - 1, GROUND, bark)
    for side in (-1, 1):
        pet.triangle((x + side * (trunk - 3), GROUND - 4), (x + side * (trunk - 3), GROUND + 1), (x + side * (trunk + 5), GROUND + 1), bark)
        pet.triangle((x + side * trunk, b.head_y - 2), (x + side * trunk, b.head_y + 1), (x + side * (trunk + 8), b.head_y - 6 + b.bob * 2), bark)
    pet.box(x - trunk + 3, b.head_y - 5, x - trunk + 3, GROUND - 2, wood)
    pet.outline()
    leaves = Grid()
    size = b.body_h - 1
    for dx, dy in ((-size, 1), (size, 1), (0, -3)):
        leaves.oval(x + dx, crown + dy, size + 2, size - 1, b.fur)
    leaves.oval(x - 3, crown - 4, size - 2, 2, b.belly)
    b.add(leaves)
    b.top = crown - size - 2
    b.face(eyes=0xFFE9A8 if b.eyes == OUTLINE else b.eyes, eye_y=b.head_y + 1, spread=trunk // 2)

def golem(b: Body):
    pet, x = b.pet, b.x
    wide = b.body_w + 1
    for side in (-1, 1):
        pet.box(x + side * (wide - 4) - 2, GROUND - 4, x + side * (wide - 4) + 2, GROUND, b.trim)
        arm = x + side * (wide + 3)
        pet.box(arm - 2, b.body_y - b.body_h + 3, arm + 2, b.body_y + 3 - b.bob, b.fur)
        pet.box(arm - 3, b.body_y + 1 - b.bob, arm + 3, b.body_y + 6 - b.bob, b.trim)
    pet.outline()
    chest = Grid()
    chest.box(x - wide, b.body_y - b.body_h + 1, x + wide, GROUND - 4, b.fur)
    chest.box(x - wide + 3, b.body_y - 2, x + wide - 3, b.body_y + 1, b.belly)
    b.add(chest)
    head = Grid()
    head.box(x - b.head_w + 1, b.top + 2, x + b.head_w - 1, b.head_y + b.head_h - 1, b.fur)
    head.box(x - b.head_w + 1, b.top + 2, x + b.head_w - 1, b.top + 3, b.belly)
    b.add(head)
    for step in range(4):  # A crack
        pet.dot(x + b.head_w - 4 + step % 2, b.top + 4 + step, b.trim)
    b.top += 2
    b.face(eyes=b.eyes if b.eyes != OUTLINE else None)

def worm(b: Body):
    pet, x = b.pet, b.x
    count = 3 + b.stage // 2
    for step in range(count, 0, -1):
        part = Grid()
        size = max(3, b.body_h - step // 2)
        part.oval(x + step * (size + 1) - 3, GROUND - size - (step + b.bob) % 2 * 3, size, size, b.fur if step % 2 else b.trim)
        part.oval(x + step * (size + 1) - 3, GROUND - 2 - (step + b.bob) % 2 * 3, size - 3, 1, b.belly)
        b.add(part)
    b.x = x = x - 5
    b.head_y = GROUND - b.head_h + b.bob
    b.top = b.head_y - b.head_h
    for side in (-1, 1):
        pet.triangle((x + side * 2, b.top + 1), (x + side * 4, b.top + 1), (x + side * 6, b.top - 5), b.trim)
    b.head()
    b.face()

def moth(b: Body):
    pet, x = b.pet, b.x
    span = b.head_w - 1
    for side in (-1, 1):
        flap = b.bob * 2
        pet.oval(x + side * (span + 2 - flap), b.body_y - 6, span - 1, b.body_h, b.fur)
        pet.oval(x + side * (span - flap), b.body_y + 3, span - 3, b.body_h - 3, b.trim)
        pet.oval(x + side * (span + 4 - flap), b.body_y - 7, 2, 2, b.trim)
        for step in range(5):
            pet.dot(x + side * (3 + step), b.top + 1 - step, b.trim)
        pet.oval(x + side * 8, b.top - 4, 1, 1, b.belly)
    pet.outline()
    middle = Grid()
    middle.oval(x, b.body_y, 4, b.body_h, b.belly)
    b.add(middle)
    head = Grid()
    head.oval(x, b.head_y + 2, b.head_w - 2, b.head_h - 2, b.belly if b.eyes == OUTLINE else b.fur)
    b.add(head)
    b.top += 2
    b.face(eye_y=b.head_y + 2)

def slime(b: Body):
    pet, x = b.pet, b.x
    wide, tall = b.head_w + 4 + b.bob, b.head_h * 2 - b.bob * 2
    b.head_y, b.top = GROUND - tall // 2 - 1, GROUND - tall
    pet.oval(x, GROUND, wide, tall, b.fur)
    pet.cells = {spot: shade for spot, shade in pet.cells.items() if spot[1] <= GROUND + 1}
    pet.oval(x, GROUND - 1, wide - 4, 2, b.trim)
    pet.outline()
    pet.oval(x - wide // 2, b.top + 5, 2, 1, WHITE)
    sprinkle(pet, ((x + wide // 2, b.top + 7), (x + wide // 2 + 2, b.top + 11), (x - wide + 5, GROUND - 7)), b.belly)
    b.face()
    if b.has("bottle"):
        glass = Grid()
        glass.box(x - 4, b.top - 5, x + 4, b.top, 0xD8F1F5)
        glass.box(x - 3, b.top - 8, x + 3, b.top - 6, 0xA5683A)
        b.add(glass)
        b.top -= 8

def candle(b: Body):
    pet, x = b.pet, b.x
    b.top = b.head_y - 4
    pet.oval(x, GROUND, b.head_w + 4, 1, 0xC07F2E)
    pet.box(x - b.head_w + 1, b.top, x + b.head_w - 1, GROUND - 1, b.fur)
    for step, long in ((-b.head_w + 1, 6), (-b.head_w + 4, 3), (b.head_w - 2, 8)):
        pet.box(x + step, b.top, x + step + 1, b.top + long, WHITE)
    pet.outline()
    pet.box(x, b.top - 3, x, b.top - 1, OUTLINE)
    burning = Grid()
    burning.oval(x, b.top - 6, 3, 4, 0xF0824F)
    burning.oval(x + b.bob, b.top - 5, 1, 2, GOLD)
    b.add(burning)
    b.face()

def lantern(b: Body):
    pet, x = b.pet, b.x
    wide = b.head_w
    b.head_y = GROUND - b.head_h - 4 - b.bob
    b.top = b.head_y - b.head_h - 1
    pet.box(x - wide - 1, GROUND - 5 - b.bob, x + wide + 1, GROUND - 3 - b.bob, b.trim)
    pet.triangle((x - wide - 2, b.top + 3), (x + wide + 2, b.top + 3), (x, b.top - 5), b.trim)
    pet.box(x - wide, b.top + 3, x + wide, GROUND - 6 - b.bob, b.fur)
    pet.outline()
    ring = Grid()
    ring.box(x - 2, b.top - 8, x + 2, b.top - 5, b.trim)
    ring.outline()
    ring.box(x - 1, b.top - 7, x + 1, b.top - 6, OUTLINE)
    b.behind(ring)
    pet.cells = b.pet.cells
    light = 0xFFE9A8 if b.eyes == OUTLINE else 0xCDB8FF
    b.pet.oval(x, b.head_y + 1, wide - 2, b.head_h - 2, light)
    b.face(eyes=OUTLINE)
    b.top -= 3

def book(b: Body):
    pet, x = b.pet, b.x
    wide, tall = b.head_w + 1, b.head_h + 3
    b.head_y = GROUND - tall - 3 + b.bob
    b.top = b.head_y - tall
    for side in (-1, 1):
        pet.box(x + side * 4 - 1, GROUND - 4, x + side * 4 + 1, GROUND, b.trim)
    pet.outline()
    cover = Grid()
    cover.box(x - wide, b.top, x + wide, b.head_y + tall, b.fur)
    cover.box(x - wide, b.top, x - wide + 2, b.head_y + tall, b.trim)
    cover.box(x + wide - 1, b.top + 1, x + wide + 1, b.head_y + tall - 1, 0xFFF9EA)
    for x_side in (-wide + 4, wide - 4):
        for y_side in (b.top + 2, b.head_y + tall - 2):
            cover.box(x + x_side - 1, y_side, x + x_side + 1, y_side, GOLD)
    b.add(cover)
    b.face()

def mask(b: Body):
    pet, x = b.pet, b.x
    b.head_y = GROUND - b.head_h - 8 - b.bob
    b.top = b.head_y - b.head_h
    for side in (-1, 1):
        for step in range(7):
            pet.box(x + side * (b.head_w + step // 2), b.head_y + step * 2, x + side * (b.head_w + step // 2) + 1, b.head_y + step * 2 + 1, RUBY)
    pet.outline()
    shell = Grid()
    shell.oval(x, b.head_y - 2, b.head_w, b.head_h - 1, b.fur)
    shell.triangle((x - b.head_w + 1, b.head_y), (x + b.head_w - 1, b.head_y), (x, b.head_y + b.head_h + 5), b.fur)
    shell.cells = {spot: (b.trim if spot[0] > x else shade) for spot, shade in shell.cells.items()}
    b.add(shell)
    b.face(eyes=DARK, mouth=False)
    for step in range(-4, 5):
        pet.dot(x + step, b.head_y + 6 + (abs(step) // 2 if b.mood == "sad" else -(abs(step) // 2)), DARK)

def fish(b: Body):
    pet, x = b.pet, b.x
    wide, tall = b.head_w + 3, b.head_h + 1
    b.head_y = GROUND - tall - 5 - b.bob * 2
    b.top = b.head_y - tall
    for side in (-1, 1):
        pet.triangle((x + wide - 3, b.head_y), (x + wide + 8, b.head_y + side * 8), (x + wide + 5, b.head_y), b.trim)
        pet.triangle((x + side * (wide - 5), b.head_y + 4), (x + side * (wide - 1), b.head_y + 2), (x + side * (wide + 2), b.head_y + 10 - b.bob * 2), b.trim)
    pet.triangle((x - 4, b.top + 2), (x + 5, b.top + 2), (x + 5, b.top - 5), b.trim)
    pet.outline()
    body = Grid()
    body.oval(x, b.head_y, wide, tall, b.fur)
    body.oval(x, b.head_y + tall - 3, wide - 4, 3, b.belly)
    b.add(body)
    for number, (dx, dy) in enumerate(((-wide - 5, -6), (-wide - 8, -12), (-wide - 4, -15))):
        pet.oval(x + dx, b.head_y + dy + (b.bob if number % 2 else -b.bob), number % 2, number % 2, 0xBFEBF7)
    b.face()

def bat(b: Body):
    pet, x = b.pet, b.x
    b.head_y = GROUND - b.head_h - 7 - b.bob * 2
    b.top = b.head_y - b.head_h
    for side in (-1, 1):
        if not b.has("featherwings"):
            tip = b.head_w + 13 + b.stage
            for step in range(3):
                pet.triangle((x + side * 3, b.head_y - 3), (x + side * tip, b.head_y - 9 + b.bob * 8), (x + side * (tip - 3 - step * 5), b.head_y + 6 + b.bob * 3), b.trim)
        pet.triangle((x + side * 2, b.top + 1), (x + side * b.head_w, b.top + 6), (x + side * b.head_w, b.top - 6), b.fur)
        pet.triangle((x + side * 5, b.top + 2), (x + side * (b.head_w - 1), b.top + 4), (x + side * (b.head_w - 1), b.top - 2), PINK)
        pet.box(x + side * 3 - 1, b.head_y + b.head_h, x + side * 3, b.head_y + b.head_h + 3, b.trim)
    b.head()
    pet.oval(x, b.head_y + b.head_h - 2, b.head_w - 4, 2, b.belly)
    b.face()
    for side in (-1, 1):
        pet.box(x + side * 2, b.head_y + 5, x + side * 2, b.head_y + 6, WHITE)

def turtle(b: Body):
    pet, x = b.pet, b.x
    wide = b.head_w + 5
    b.head_y = GROUND - b.head_h - 1 + b.bob
    shell_y = b.head_y - b.head_h + 5
    for side in (-1, 1):
        pet.oval(x + side * (wide - 3), GROUND - 1, 4, 2, b.fur)
    pet.outline()
    shell = Grid()
    shell.oval(x, shell_y, wide, b.head_h + 2, b.trim)
    for dx, dy in ((-8, 0), (0, -4), (8, 0)):
        shell.oval(x + dx * wide / 16, shell_y + dy, 3, 2, b.belly)
    b.add(shell)
    b.head_y += 1
    head = Grid()
    head.oval(x, b.head_y, b.head_w - 1, b.head_h - 1, b.fur)
    b.add(head)
    b.top = shell_y - b.head_h - 2
    b.face()

def robe(b: Body):
    """Someone whose face stays in the dark."""
    pet, x = b.pet, b.x
    for side in (-1, 1):
        pet.triangle((x + side * 2, b.body_y - b.body_h + 2), (x + side * (b.body_w + 5), b.body_y + 3 - b.bob * 2), (x + side * (b.body_w + 1), b.body_y + 7 - b.bob * 2), b.fur)
    pet.triangle((x, b.body_y - b.body_h - 6), (x - b.body_w - 3, GROUND), (x + b.body_w + 3, GROUND), b.fur)
    pet.box(x - b.body_w - 2, GROUND - 1, x + b.body_w + 2, GROUND, b.trim)
    pet.box(x - 1, b.body_y - 2, x + 1, GROUND - 2, b.belly)
    pet.triangle((x - 5, b.top + 3), (x + 5, b.top + 3), (x + 2, b.top - 4), b.fur)
    b.head()
    pet.oval(x, b.head_y + 1, b.head_w - 3, b.head_h - 3, DARK)
    b.face(eyes=b.eyes if b.eyes != OUTLINE else GOLD)
    b.top -= 2

def clock(b: Body):
    pet, x = b.pet, b.x
    size = b.head_w + 1
    b.head_y = GROUND - size - 4 + b.bob
    b.top = b.head_y - size
    for side in (-1, 1):
        pet.box(x + side * 5 - 1, GROUND - 6, x + side * 5 + 1, GROUND, b.trim)
        pet.oval(x + side * 7, b.top + 1, 3, 3, b.trim)
    pet.oval(x, b.head_y, size, size, b.fur)
    pet.outline()
    pet.oval(x, b.head_y, size - 2, size - 2, 0xFFF9EA)
    for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
        pet.dot(x + dx * (size - 3), b.head_y + dy * (size - 3), OUTLINE)
    for step in range(size - 5):
        pet.dot(x, b.head_y - 2 - step, RUBY)
        if step < size - 8 or step < 3:
            pet.dot(x + step, b.head_y - 2 - step * (1 - b.bob), OUTLINE)
    b.face(eyes=OUTLINE, eye_y=b.head_y + 1, spread=size // 2)

def door(b: Body):
    pet, x = b.pet, b.x
    wide = b.head_w
    b.top = b.head_y - b.head_h - 1
    pet.oval(x, b.top + wide, wide + 2, wide + 1, b.trim)
    pet.box(x - wide - 2, b.top + wide, x + wide + 2, GROUND, b.trim)
    pet.outline()
    pet.oval(x, b.top + wide, wide - 1, wide - 2, b.fur)
    pet.box(x - wide + 1, b.top + wide, x + wide - 1, GROUND, b.fur)
    pet.box(x, b.top + 3, x, GROUND, OUTLINE)
    for side in (-1, 1):
        pet.box(x + side * 2, b.body_y + 1, x + side * 2, b.body_y + 3, GOLD)
        for step in (0, 7):
            pet.box(x + side * (wide - 3) - 1, b.body_y - 1 + step - b.stage // 2, x + side * (wide - 3) + 1, b.body_y + 2 + step - b.stage // 2, b.belly)
    b.head_y = b.top + wide + 1
    b.face(eye_y=b.head_y)

PAINTERS = {painter.__name__: painter for painter in (
    beast, dragon, axolotl, bird, squid, figurine, serpent, steed, knight, mimic, crab, spider, ghost, eye, bones,
    tree, golem, worm, moth, slime, candle, lantern, book, mask, fish, bat, turtle, robe, clock, door
)}

# --- Details that fit on any shape, drawn over it or under it ---

def draw_parts(b: Body):
    x, top, wide = b.x, b.top, b.head_w
    under, over = Grid(), Grid()
    arm = max(abs(spot[0] - x) for spot in b.pet.cells if GROUND - 14 < spot[1] < GROUND - 3) + 1

    for side in (-1, 1):
        if b.has("horns"):
            tall = 6 + b.stage // 2
            under.triangle((x + side * (wide - 6), top + 3), (x + side * (wide - 1), top + 5), (x + side * (wide + 1), top - tall), b.trim if b.eyes != OUTLINE else b.belly)
        if b.has("ram"):
            over.oval(x + side * wide, b.head_y - 3, 4, 4, 0xD9C7A0)
            over.oval(x + side * wide, b.head_y - 2, 1, 1, 0x9C8560)
        if b.has("antlers"):
            for step in range(9):
                under.box(x + side * (4 + step // 2), top - step, x + side * (4 + step // 2) + 1, top - step + 1, 0xC79B63)
            for dx, dy in ((8, 4), (11, 6), (3, 7), (12, 9)):
                under.box(x + side * dx - 1, top - dy, x + side * dx + 1, top - dy, 0xC79B63)
        if b.has("tigerstripes"):
            for dy, long in ((1, 4), (4, 3)):
                left, right = sorted((x + side * (wide - 1), x + side * (wide - long)))
                b.pet.box(left, b.head_y + dy, right, b.head_y + dy, b.trim)
            for dy in (-4, -1, 2):
                left, right = sorted((x + side * (b.body_w - 1), x + side * (b.body_w - 4)))
                b.pet.box(left, b.body_y + dy, right, b.body_y + dy, b.trim)
        if b.has("tusks"):
            over.triangle((x + side * 4, b.head_y + 5), (x + side * 6, b.head_y + 6), (x + side * 7, b.head_y), WHITE)
        if b.has("bat"):
            under.triangle((x + side * 4, b.body_y - 3), (x + side * 5, b.body_y + 4), (x + side * (b.body_w + 9), b.body_y - 9 + b.bob * 3), b.trim)
            under.triangle((x + side * 5, b.body_y - 3), (x + side * (b.body_w + 9), b.body_y - 9 + b.bob * 3), (x + side * (b.body_w + 6), b.body_y + 2), b.trim)
        if b.has("featherwings"):
            for step in range(4):
                under.oval(x + side * (b.body_w + 4 + step * 2), b.body_y - 7 + step * 3 + b.bob * (3 - step), 6 - step, 2, WHITE if step % 2 else 0xE6ECFA)
        if b.has("blades"):
            edge = x + side * (arm + 2)
            over.triangle((edge - 1, GROUND - 6), (edge + 1, GROUND - 6), (edge + side * 3, GROUND - 20 + b.bob), STEEL)
            over.box(edge - 1, GROUND - 5, edge + 1, GROUND - 3, b.trim)
        if b.has("hair"):
            over.oval(x + side * (wide - 1), b.head_y + 3, 2, b.head_h, b.trim)
        if b.has("cape"):
            under.triangle((x, b.head_y + 4), (x + side * (b.body_w + 7), GROUND + 1), (x, GROUND + 1), 0xB52F45 if b.trim != COLORS["paper"][2] else 0x3F5FA8)
    if b.has("hair"):
        over.oval(x, top + 3, wide - 2, 2, b.trim)
    if b.has("spikes"):
        for step in range(-2, 3):
            under.triangle((x + step * wide / 2.4 - 3, top + 5 + abs(step)), (x + step * wide / 2.4 + 3, top + 5 + abs(step)), (x + step * wide / 1.7, top - 5 + abs(step) * 2), b.belly)
    if b.has("thorns"):
        for angle in range(8):
            dx, dy = ((-1, 0), (-0.8, -0.7), (-0.8, 0.7), (1, 0), (0.8, -0.7), (0.8, 0.7), (-0.3, -1), (0.3, -1))[angle]
            under.triangle((x + dx * wide - 2, b.head_y + dy * wide), (x + dx * wide + 2, b.head_y + dy * wide + 2), (x + dx * (wide + 6), b.head_y + dy * (wide + 5)), 0x5F8A3F)
    if b.has("sword"):
        edge = x + arm + 2
        over.box(edge, GROUND - 17 - b.stage * 2 + b.bob, edge + 1, GROUND - 5, STEEL)
        over.box(edge - 2, GROUND - 5, edge + 3, GROUND - 5, GOLD)
        over.box(edge, GROUND - 4, edge + 1, GROUND - 2, b.trim)
    if b.has("club"):  # An iron one with studs
        edge = x - b.body_w - 5
        over.box(edge - 1, GROUND - 7, edge, GROUND - 1, 0x74452A)
        over.box(edge - 2, GROUND - 19 - b.stage + b.bob, edge + 1, GROUND - 8, 0x4B4F63)
        for step in range(3):
            over.box(edge - 3 + step % 2 * 5, GROUND - 17 - b.stage + step * 4 + b.bob, edge - 3 + step % 2 * 5, GROUND - 16 - b.stage + step * 4 + b.bob, GOLD)
    if b.has("tigerstripes"):
        for step in (-3, 0, 3):
            b.pet.box(x + step, top + 1, x + step, top + (4 if step else 5), b.trim)
    if b.has("shield"):
        edge = x - arm - 3
        over.box(edge - 3, GROUND - 11, edge + 4, GROUND - 6, b.trim)
        over.triangle((edge - 3, GROUND - 5), (edge + 4, GROUND - 5), (edge + 0.5, GROUND), b.trim)
        over.box(edge, GROUND - 9, edge + 1, GROUND - 4, GOLD)
    if b.has("lanternarm"):
        over.box(x + arm + 1, GROUND - 11 + b.bob, x + arm + 5, GROUND - 5 + b.bob, GOLD)
        over.box(x + arm + 2, GROUND - 13 + b.bob, x + arm + 4, GROUND - 12 + b.bob, 0x74452A)
    if b.has("book"):
        over.box(x - arm - 5, GROUND - 11 + b.bob, x - arm + 1, GROUND - 4 + b.bob, 0x7D3E2A)
        over.box(x - arm - 3, GROUND - 9 + b.bob, x - arm - 1, GROUND - 9 + b.bob, GOLD)
    if b.has("scales"):  # Of justice
        edge = x - arm - 4
        over.box(edge, GROUND - 16, edge, GROUND - 2, GOLD)
        over.box(edge - 5, GROUND - 16, edge + 5, GROUND - 16, GOLD)
        for side in (-1, 1):
            over.box(edge + side * 5 - 1, GROUND - 11 + side * b.bob, edge + side * 5 + 1, GROUND - 11 + side * b.bob, GOLD)
    if b.has("pipes"):
        for side in (-1, 1):
            under.box(x + side * (wide - 1) - 1, top - 7, x + side * (wide - 1) + 1, top + 3, 0x8A8F9E)
    if b.has("candles"):
        for step in (-6, 0, 6):
            under.box(x + step - 1, top - 4, x + step + 1, top + 1, 0xFFF9EA)
    if b.has("collar") or b.has("scarf"):
        neck = min(b.head_y + b.head_h, GROUND - 6)
        over.box(x - b.body_w + 3, neck, x + b.body_w - 3, neck + (1 if b.has("scarf") else 0), RUBY if b.has("scarf") else 0x4F74C9)
        if b.has("scarf"):
            over.box(x + 2, neck + 1, x + 4, neck + 6 + b.bob, RUBY)
        else:
            over.box(x - 1, neck + 1, x, neck + 2, GOLD)
    if b.has("ruff"):
        for step in range(-3, 4):
            over.oval(x + step * 3, b.head_y + b.head_h + (step % 2), 1, 1, WHITE if step % 2 else RUBY)
    if b.has("lure"):
        for step in range(8):
            under.dot(x - step, top - 1 - (step if step < 5 else 8 - step), b.trim)
            under.dot(x - step - 1, top - 1 - (step if step < 5 else 8 - step), b.trim)
        over.oval(x - 9, top + 1 + b.bob, 2, 2, 0xFFF3A0)
    if b.has("captain"):
        over.oval(x, top + 2, wide + 1, 2, 0x272B49)
        over.triangle((x - 8, top + 1), (x + 8, top + 1), (x, top - 6), 0x272B49)
        over.box(x - 1, top - 1, x + 1, top, GOLD)
    if b.has("tophat"):
        over.box(x - wide + 1, top, x + wide - 1, top + 1, 0x33304A)
        over.box(x - 5, top - 9, x + 5, top - 1, 0x33304A)
        over.box(x - 5, top - 3, x + 5, top - 2, RUBY)
    if b.has("crownlet"):
        over.box(x - 5, top - 1, x + 5, top + 1, GOLD)
        for step in (-4, 0, 4):
            over.triangle((x + step, top - 5), (x + step - 1, top - 1), (x + step + 1, top - 1), GOLD)
    if b.has("headband"):
        band = b.eye_y - 6
        over.box(x - wide + 1, band, x + wide - 1, band + 1, 0x3A4A7A)
        over.box(x - 4, band - 1, x + 4, band + 2, STEEL)
        over.box(x - 1, band, x + 1, band, 0x7F8CA8)
        under.triangle((x + wide - 1, band), (x + wide + 7, band + 3 + b.bob), (x + wide + 6, band + 6 + b.bob), 0x3A4A7A)
    if b.has("strawhat"):
        over.oval(x, top + 2, wide + 5, 2, 0xF2CF77)
        over.oval(x, top - 2, wide - 5, 4, 0xF2CF77)
        over.box(x - wide + 5, top, x + wide - 5, top + 1, RUBY)
    if b.has("chefhat"):
        over.box(x - 5, top - 3, x + 5, top + 1, WHITE)
        for step in (-5, 0, 5):
            over.oval(x + step, top - 6, 4, 3, WHITE)
        over.box(x - 5, top + 1, x + 5, top + 1, 0xC3CCDD)
    if b.has("goggles"):
        lens = b.eye_y - 6
        over.box(x - wide + 1, lens, x + wide - 1, lens + 1, 0x4B304C)
        for side in (-1, 1):
            over.oval(x + side * 4, lens, 3, 2, GOLD)
            over.oval(x + side * 4, lens, 2, 1, 0x8FE3FF)
    if b.has("spiky"):
        for step in range(-2, 3):
            over.triangle((x + step * 4 - 4, top + 4), (x + step * 4 + 4, top + 4), (x + step * 5 + 2, top - 8 + abs(step) * 3), b.belly if b.eyes == OUTLINE else b.trim)
    if b.has("ribbon"):
        spot = x + wide - 4
        for side in (-1, 1):
            over.triangle((spot, top + 2), (spot + side * 6, top - 2), (spot + side * 6, top + 6), RUBY)
        over.box(spot - 1, top + 1, spot + 1, top + 3, PINK)
    if b.has("wand"):
        edge = x - arm - 3
        over.box(edge, GROUND - 14 + b.bob, edge, GROUND - 2, WHITE)
        over.oval(edge, GROUND - 16 + b.bob, 2, 2, 0xFFE066)
        over.dot(edge, GROUND - 19 + b.bob, 0xFFE066)
    if b.has("bamboo"):
        for step in range(3):
            over.box(x - 7 + step * 5, b.eye_y + 6, x - 3 + step * 5, b.eye_y + 7, 0x7FC45A if step % 2 else 0x5F9F45)
    if b.has("ball"):
        spot = x + arm + 6
        over.oval(spot, GROUND - 4 - b.bob * 3, 4, 4, 0xFFF6CF)
        over.box(spot - 3, GROUND - 4 - b.bob * 3, spot + 3, GROUND - 4 - b.bob * 3, 0xE8963A)
        over.box(spot, GROUND - 7 - b.bob * 3, spot, GROUND - 1 - b.bob * 3, 0xE8963A)
    if b.has("haori"):  # A checkered jacket
        for y in range(b.body_y - 2, GROUND - 1):
            for step in range(b.body_w - 3, b.body_w + 1):
                for side in (-1, 1):
                    over.dot(x + side * step, y, 0x338F78 if (step // 2 + y // 2) % 2 else 0x2B3266)
    if b.has("flowers"):
        for number, (dx, dy) in enumerate(((-9, 3), (-3, 0), (5, 2), (10, 5), (0, 5))):
            over.oval(x + dx, top + dy, 1, 1, (PINK, WHITE, 0xFFE066)[number % 3])
    over.outline()
    if b.has("souls"):
        for number, (dx, dy) in enumerate(((-9, 4), (7, 2), (0, 7), (-3, 1))):
            over.box(x + dx, top + dy + (b.bob if number % 2 else 0), x + dx + 1, top + dy + 2 + (b.bob if number % 2 else 0), 0x9FFFE8)
    if b.has("monocle"):
        ex, ey = x + b.eye, b.eye_y
        for step in range(-3, 4):
            for spot in ((step, -3), (step, 4), (-3, step), (3, step)):
                if abs(step) < 3 or spot[1] == 3:
                    over.dot(ex + spot[0], ey + spot[1], GOLD)
        for step in range(5):  # Its chain
            over.dot(ex + 3 + step % 2, ey + 4 + step, GOLD)
    if b.has("glasses"):
        for side in (-1, 1):
            ex = x + side * b.eye
            for step in range(-3, 4):
                for spot in ((step, -3), (step, 4), (-3, step), (3, step)):
                    over.dot(ex + spot[0], b.eye_y + spot[1], 0x33304A if b.eyes == OUTLINE else 0xE9ECF7)
    if b.has("visor"):
        over.box(x - wide + 3, b.eye_y - 2, x + wide - 3, b.eye_y + 2, 0x33304A)
        if not b.blink:
            for side in (-1, 1):
                over.box(x + side * b.eye - 1, b.eye_y - 1, x + side * b.eye + 1, b.eye_y + 1, 0x7FF3FF)
    if b.has("chains"):
        for step in range(-b.body_w - 1, b.body_w + 2):
            over.dot(x + step, GROUND - 10 + step // 2, STEEL if step % 3 else 0x7F8CA8)
            over.dot(x + step, GROUND - 10 - step // 2, STEEL if step % 3 else 0x7F8CA8)
    if b.has("runes"):
        for number, (dx, dy) in enumerate(((-5, -4), (5, -4), (0, -7), (-b.body_w + 4, 8), (b.body_w - 4, 8))):
            glow = 0x7FF3FF if number % 2 == b.bob else 0x3FC1D8
            spot = min(b.head_y + dy + (b.head_h if dy > 0 else 0), GROUND - 4)
            over.box(x + dx, spot, x + dx, spot + 2, glow)
            over.dot(x + dx + 1, spot + number % 3, glow)
    if b.has("manyeyes") and not b.blink:
        for number, (dx, dy) in enumerate(((-wide + 2, -4), (wide - 2, -4), (0, -6), (-4, 8), (5, 9))):
            spot = min(b.head_y + dy, GROUND - 3)
            over.box(x + dx - 1, spot, x + dx + 1, spot + 1, 0xFFF8EE)
            over.box(x + dx + (0 if b.bob else -1), spot, x + dx + (0 if b.bob else -1), spot + 1, RUBY)
    if b.has("clocks"):
        for step in (0, 9, 17):
            over.oval(x + 8 + step, GROUND - 7, 2, 2, 0xFFF9EA)
            over.box(x + 8 + step, GROUND - 8, x + 8 + step, GROUND - 7, OUTLINE)
    if b.has("fangs") and b.eye_y + 6 < GROUND:
        for side in (-1, 1):
            over.box(x + side * 2, b.eye_y + 5, x + side * 2, b.eye_y + 6, WHITE)
    b.pet.cells.update(over.cells)
    b.behind(under)

    glow = Grid()  # These have no outline
    if b.has("halo"):
        lift = 5 + (6 if b.has("crownlet") else 9 if b.has("tophat") else 0)
        for step in range(-7, 8):
            for side in (-1, 1):
                glow.dot(x + step, top - lift - b.bob + side * round((1 - (step / 7) ** 2) ** 0.5 * 2), 0xFFE97A)
    if b.has("flames"):
        for step in range(-4, 5):
            tall = (9, 14, 11, 16)[(step + b.bob * 2) % 4]
            for shade, size in ((0xF0582F, 1), (0xFFB43A, 0.6)):
                base = b.head_y + 3
                glow.triangle((x + step * (wide + 6) / 4 - 4 * size, base), (x + step * (wide + 6) / 4 + 4 * size, base), (x + step * (wide + 6) / 3.6, base - b.head_h * 0.5 - tall * size), shade)
    if b.has("aura"):
        for step in range(-4, 5):
            tall = (8, 13, 10, 15)[(step + b.bob * 2) % 4]
            for shade, size in ((0x7FD8FF if b.fur != COLORS["sun"][0] else 0xFFC93C, 1), (0xE3F7FF if b.fur != COLORS["sun"][0] else 0xFFF6CF, 0.5)):
                base = b.head_y + 5
                glow.triangle((x + step * (wide + 7) / 4 - 3 * size, base), (x + step * (wide + 7) / 4 + 3 * size, base), (x + step * (wide + 6) / 3.8, base - b.head_h * 0.6 - tall * size), shade)
    if b.has("tails"):
        fan = Grid()
        for step in (-4, 4, -3, 3, -2, 2, -1, 1, 0):
            tip = (x + step * (24 + b.stage) / 4, GROUND - 32 + step * step * 1.3 - (b.bob if step % 2 else 0))
            for part in range(12):
                fan.oval(x + (tip[0] - x) * part / 11, GROUND - 6 + (tip[1] - GROUND + 6) * part / 11, 2, 2, (b.fur if step % 2 else b.trim) if part < 9 else b.belly)
        fan.outline()
        glow.cells |= fan.cells
    if b.has("orb"):
        for size, shade in ((4, 0x3FC1D8), (3, 0x7FF3FF), (1, WHITE)):
            glow.oval(x + arm + 6, b.head_y + 3 - b.bob * 2, size, size, shade)
    if b.has("moon"):
        full, bite = Grid(), Grid()
        blood = b.fur == COLORS["blood"][0]
        full.oval(x - wide - 6, top + 1 + b.bob, 5, 5, RUBY if blood else 0xFFF3C4)
        bite.oval(x - wide - 4, top - 1 + b.bob, 4, 4, 0)
        glow.cells.update({spot: shade for spot, shade in full.cells.items() if spot not in bite.cells})
    if b.has("stars"):
        for number, (dx, dy) in enumerate(((-18, 2), (17, -2), (-15, 16), (19, 12), (13, -6), (-9, -6))):
            if number % 2 == b.bob:
                glow.box(x + dx - 1, top + dy, x + dx + 1, top + dy, 0xFFF3C4)
                glow.box(x + dx, top + dy - 1, x + dx, top + dy + 1, 0xFFF3C4)
            else:
                glow.dot(x + dx, top + dy, 0xFFF3C4)
    if b.has("lightning"):
        for side in (-1, 1):
            for number, (dx, dy) in enumerate(((0, 0), (1, 1), (2, 2), (0, 3), (1, 4), (2, 5), (0, 6), (1, 7))):
                glow.box(x + side * (wide + 6 + dx), top - 2 + dy + (b.bob * 5 if side > 0 else 0), x + side * (wide + 6 + dx) + 1, top - 2 + dy + (b.bob * 5 if side > 0 else 0), 0xFFF06B)
    if b.has("mist"):
        for number, (dx, dy) in enumerate(((-17, 3), (17, 0), (-14, -12), (15, -13))):
            glow.oval(x + dx * (0.7 + b.stage * 0.1) + (b.bob if number % 2 else -b.bob), b.head_y + dy, 4, 0, 0xEEF0F7)
    if b.has("strings"):
        for step in (-10, 0, 10):
            glow.box(x + step, 0, x + step, b.head_y + (6 if step else -5), 0xE9ECF7)
    b.pet.cells = glow.cells | b.pet.cells

def draw_pet(species: str, color: str, stage: int, mood: str, hat: str | None, bob: int, blink: bool) -> Grid:
    creature = CREATURES[species]
    body = Body(color, stage, bob, mood, blink, creature.parts)
    PAINTERS[creature.shape](body)
    draw_parts(body)
    if hat:
        worn = Grid()
        HATS[hat](worn, body.x, body.top, body.head_w)
        body.add(worn)
    return body.pet

def with_aura(pet: Grid, color: str, stage: int, bob: int) -> Grid:
    """What the last stages have around them: a champion glows in blue, and a mythic pet burns in gold. Shiny pets sparkle at any age."""
    if color.endswith("*"):
        spots = list(pet.cells)
        left, right, top = min(x for x, _ in spots), max(x for x, _ in spots), min(y for _, y in spots)
        for number, (across, down) in enumerate(((0, 3), (1, 8), (0.08, 26), (0.95, 27), (-0.06, 14), (0.9, 0))):
            if number % 2 == bob:
                x, y = round(left + (right - left) * across), top + down
                pet.box(x - 2, y, x + 2, y, 0xFFF7D1)
                pet.box(x, y - 2, x, y + 2, 0xFFF7D1)
                pet.box(x - 1, y - 1, x + 1, y + 1, WHITE)
    if stage < CHAMPION:
        return pet
    aura, spots = Grid(), pet.cells
    inner, outer = (0xFFF6B8, 0xFFC23D) if stage == MYTHIC else (WHITE, 0x6FD3FF)
    for ring, shade in ((2, outer), (1, inner)):
        for x, y in spots:
            for dx in range(-ring, ring + 1):
                for dy in range(abs(dx) - ring, ring - abs(dx) + 1):
                    if y + dy <= GROUND + 1:
                        aura.cells[x + dx, y + dy] = shade
    if stage == MYTHIC:  # Flames that rise from its outline
        tops = {}
        for x, y in aura.cells:
            tops[x] = min(y, tops.get(x, y))
        for x, y in tops.items():
            tall = (0, 2, 5, 3, 1, 4, 7, 3)[(x + bob * 3) % 8]
            for step in range(1, tall + 1):
                aura.cells.setdefault((x, y - step), 0xFF8A2B if step > tall / 2 else 0xFFC23D)
    left, right, top = min(x for x, _ in spots), max(x for x, _ in spots), min(y for _, y in spots)
    for number, (x, y) in enumerate(((left - 6, top + 14), (right + 6, top + 10), (left - 4, top + 2), (right + 4, top), (left - 7, top + 26), (right + 7, top + 24))):
        if number % 2 == bob:
            aura.box(x - 1, y, x + 1, y, outer)
            aura.box(x, y - 1, x, y + 1, outer)
            aura.dot(x, y, WHITE)
    aura.cells |= spots
    return aura

def shades(color: str) -> tuple[int, int, int]:
    """(fur, belly, ears and tail). A shiny pet, with a * behind its color, has them turned around the color wheel."""
    if not color.endswith("*"):
        return COLORS[color]

    def turn(shade: int) -> int:
        hue, light, strong = colorsys.rgb_to_hls(*(part / 255 for part in shade.to_bytes(3, "big")))
        return int.from_bytes(bytes(round(part * 255) for part in colorsys.hls_to_rgb((hue + 0.45) % 1, min(0.9, light + 0.05), max(strong, 0.55))), "big")
    return tuple(map(turn, COLORS[color[:-1]]))

def draw_frame(species, color, stage, mood, hat, scene, bob, blink) -> list[list[int]]:
    picture = Grid()
    SCENES[scene](picture)
    shadow = SIZES[stage][2] + 5
    picture.oval(CENTER, GROUND + 2, shadow, 1, SHADOWS[scene])
    picture.cells.update(with_aura(draw_pet(species, color, stage, mood, hat, bob, blink), color, stage, bob).cells)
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

def write_gif(frames: list[tuple[list[list[int]], int]], scale: int = SCALE) -> bytes:
    """frames: [(rows of colors, how long it shows in 1/100 s)]. Loops forever."""
    colors = sorted({color for rows, _ in frames for row in rows for color in row})
    bits = max(2, (len(colors) - 1).bit_length())
    number = {color: index for index, color in enumerate(colors)}
    palette = b"".join(color.to_bytes(3, "big") for color in colors).ljust(3 << bits, b"\0")

    height, width = len(frames[0][0]), len(frames[0][0][0])
    gif = bytearray(b"GIF89a" + struct.pack("<HHBBB", width * scale, height * scale, 0xF0 | bits - 1, 0, 0) + palette)
    gif += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01\0\0\0"
    before = None
    for rows, duration in frames:
        # Only the part that changed since the last frame
        changed = [(x, y) for y in range(height) for x in range(width) if before is None or rows[y][x] != before[y][x]] or [(0, 0)]
        left, right = min(x for x, _ in changed), max(x for x, _ in changed) + 1
        top, bottom = min(y for _, y in changed), max(y for _, y in changed) + 1
        pixels = b"".join(b"".join(bytes([number[color]]) * scale for color in row[left:right]) * scale for row in rows[top:bottom])
        gif += b"\x21\xF9\x04\x04" + struct.pack("<H", duration) + b"\0\0"
        gif += b"\x2C" + struct.pack("<HHHHB", *(value * scale for value in (left, top, right - left, bottom - top)), 0) + bytes([bits])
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

# --- A team on an adventure ---

WIDE = 160
FLOOR = GROUND - 5

def stripes(grid: Grid, *bands):
    for y in range(FLOOR):
        grid.box(0, y, WIDE - 1, y, bands[y * len(bands) // FLOOR])

def ground(grid: Grid, color: int, spots: int):
    grid.box(0, FLOOR, WIDE - 1, HEIGHT - 1, color)
    for number in range(22):
        grid.box(number * 37 % WIDE, FLOOR + 2 + number * 5 % 9, number * 37 % WIDE + 2, FLOOR + 2 + number * 5 % 9, spots)

def scatter(grid: Grid, color: int, count: int = 26, low: int = 30):
    for number in range(count):
        grid.dot(number * 61 % WIDE, (number * number * 7 + 3) % low, color)

def harbor(grid: Grid):
    stripes(grid, 0x4B5478, 0x5F6A90, 0x7B86A8, 0x99A2BD)
    grid.box(0, 30, WIDE - 1, FLOOR, 0x3E5F80)
    for x, tall in ((12, 26), (54, 18), (100, 22), (146, 28)):
        grid.box(x, FLOOR - tall, x + 1, FLOOR, 0x33304A)
        grid.oval(x, FLOOR - tall - 1, 5, 4, 0x8D8860)
        grid.oval(x, FLOOR - tall - 1, 2, 2, 0xFFE08A)
    grid.triangle((70, 12), (70, 29), (86, 29), 0xDDE1EE)
    grid.box(62, 30, 88, 33, 0x74452A)
    ground(grid, 0x7A5A42, 0x5F4432)

def mushrooms(grid: Grid):
    stripes(grid, 0x1F3A3D, 0x285049, 0x346655, 0x43795D)
    for x, tall, wide, color in ((14, 24, 13, 0xD0587F), (42, 14, 8, 0xE8963A), (82, 28, 15, 0x9C4F96), (118, 16, 9, 0xD0587F), (146, 26, 13, 0xE8963A)):
        grid.box(x - 2, FLOOR - tall, x + 2, FLOOR, 0xE8E0CC)
        grid.oval(x, FLOOR - tall, wide, 6, color)
        grid.box(x - wide, FLOOR - tall + 3, x + wide, FLOOR - tall + 6, 0x2F5E52)
        sprinkle(grid, [(x + dx, FLOOR - tall + dy) for dx, dy in ((-wide // 2, -2), (0, -4), (wide // 2, -2))], WHITE)
        grid.box(x - 2, FLOOR - tall + 3, x + 2, FLOOR, 0xE8E0CC)
    scatter(grid, 0xB8F7A0, 18, 40)
    ground(grid, 0x4F6B35, 0x7D9950)

def dunes(grid: Grid):
    stripes(grid, 0xE58A5B, 0xF0A66B, 0xF7C486, 0xFBDDA6)
    grid.oval(128, 12, 7, 7, 0xFFF3C4)
    for x, wide, tall in ((20, 50, 12), (90, 60, 16), (150, 40, 11)):
        grid.oval(x, FLOOR + 4, wide, tall, 0xDDB072)
    for x in range(44, 90, 8):  # Ribs of something big
        grid.box(x, 18 + abs(x - 66) // 4, x + 1, FLOOR, 0xF7F0DC)
        grid.box(x + 2, 17 + abs(x - 66) // 4, x + 4, 18 + abs(x - 66) // 4, 0xF7F0DC)
    ground(grid, 0xE8C98A, 0xC79B63)

def library(grid: Grid):
    stripes(grid, 0x5B7FA6, 0x7199BD, 0x8CB3D1, 0xA9CBE0)
    for x in (4, 36, 98, 130):
        grid.box(x, 6, x + 26, FLOOR, 0x4A6485)
        for row in range(4):
            for book in range(8):
                grid.box(x + 2 + book * 3, 9 + row * 9, x + 3 + book * 3, 14 + row * 9, (0xE3F3FF, 0xB5E3F2, 0x9C4F96, 0x3D6FC4)[(book * 3 + row) % 4])
    for x in range(2, WIDE, 11):
        grid.triangle((x - 2, 0), (x + 2, 0), (x, 5 + x % 7), 0xE8F7FF)
    ground(grid, 0xE4F1F8, 0xB5D5E6)

def caldera(grid: Grid):
    stripes(grid, 0x2A1420, 0x451B24, 0x6E2828, 0x9C3F2C)
    for x, wide, top in ((30, 34, 12), (118, 44, 7)):
        grid.triangle((x, top), (x - wide, FLOOR), (x + wide, FLOOR), 0x351A22)
        grid.triangle((x, top), (x - 5, top + 6), (x + 5, top + 6), 0xFF8A3C)
        for step in range(top + 5, FLOOR):
            grid.box(x + step % 5 - 2, step, x + step % 5 - 1, step, 0xFF5B36)
    scatter(grid, 0xFFB43A, 24, 38)
    ground(grid, 0x44242A, 0xFF7A3A)

def cathedral(grid: Grid):
    stripes(grid, 0x12405A, 0x174F69, 0x1E6079, 0x2A748A)
    for x in (18, 80, 142):
        grid.box(x - 11, 14, x + 11, FLOOR, 0x2B4F66)
        grid.triangle((x, 1), (x - 11, 14), (x + 11, 14), 0x2B4F66)
        grid.oval(x, 18, 5, 5, 0x7FF3E0)
        grid.oval(x, 18, 3, 3, 0xF29BB7)
        grid.box(x - 4, 29, x + 4, FLOOR, 0x123247)
    for number in range(16):
        grid.oval(number * 47 % WIDE, number * 13 % 36 + 2, number % 2, number % 2, 0x9DE8F2)
    ground(grid, 0x3C6E6A, 0xF47F72)

def festival(grid: Grid):
    stripes(grid, 0x1D2148, 0x2B2B62, 0x453A7C, 0x6A4C93)
    scatter(grid, 0xFFF3C4, 24, 26)
    grid.oval(80, 11, 8, 8, 0xFFF3C4)
    for x in range(6, WIDE, 18):
        grid.oval(x, 14 + abs(x - 80) // 8, 4, 4, 0xFF6B4A)
        grid.box(x - 1, 12 + abs(x - 80) // 8, x + 1, 15 + abs(x - 80) // 8, 0xFFE08A)
    for x in (22, 138):
        for side in (-8, 8):
            grid.box(x + side - 1, 20, x + side + 1, FLOOR, 0xD0463F)
        grid.box(x - 14, 17, x + 14, 19, 0xD0463F)
        grid.box(x - 10, 24, x + 10, 25, 0xD0463F)
    ground(grid, 0x4A3F6B, 0xF29BB7)

def shattered(grid: Grid):
    stripes(grid, 0x7FB9F0, 0x9ACCF5, 0xB9DFFA, 0xDDF1FD)
    for x, y, wide in ((22, 20, 14), (76, 11, 11), (128, 23, 16)):
        grid.triangle((x - wide, y), (x + wide, y), (x, y + 13), 0x8A7A9C)
        grid.oval(x, y, wide, 2, 0x7DBF62)
    for x, y in ((48, 30), (100, 33), (4, 36), (152, 9)):
        grid.oval(x, y, 9, 2, WHITE)
    for start in (40, 110):  # Cracks
        for step in range(14):
            grid.dot(start + step + step % 3, 2 + step, 0x4B5FA8)
    ground(grid, 0xF3F6FC, 0xC3CCDD)

def tower(grid: Grid):
    stripes(grid, 0x26101C, 0x431626, 0x6B1D30, 0x8F2B3C)
    grid.oval(34, 12, 7, 7, 0xFF8A8A)
    grid.box(96, 0, 124, FLOOR, 0x2B0F1B)
    for y in range(3, FLOOR, 9):
        grid.box(99, y, 121, y, 0x45182A)
        grid.box(108, y + 2, 111, y + 5, 0xFFD257)
    for x, tall in ((8, 14), (18, 9), (58, 12), (68, 18), (140, 16), (152, 10)):
        grid.triangle((x, FLOOR - tall), (x - 4, FLOOR), (x + 4, FLOOR), 0xE0475B)
        grid.triangle((x, FLOOR - tall), (x, FLOOR), (x + 4, FLOOR), 0xA82A44)
    ground(grid, 0x3A1524, 0xE0475B)

def dreams(grid: Grid):
    stripes(grid, 0x120E26, 0x241A4A, 0x463080, 0x8656B0)
    scatter(grid, WHITE, 44, 40)
    for x, y, size, color in ((26, 13, 8, 0xF29BB7), (128, 10, 6, 0x7FF3FF), (92, 20, 3, 0xFFE066)):
        grid.oval(x, y, size, size, color)
        grid.box(x - size - 4, y, x + size + 4, y, WHITE)
    ground(grid, 0xC9A6FF, WHITE)

BACKDROPS = (harbor, mushrooms, dunes, library, caldera, cathedral, festival, shattered, tower, dreams)

@functools.lru_cache(maxsize=64)
def team_picture(world: int, team: tuple[tuple[str, str, int], ...], mood: str, hat: str | None) -> bytes:
    """The team walking through a world, as an animated GIF. team: (species, color, stage), with the main pet first."""
    count = len(team)
    # The main pet walks in front, in the middle
    places = sorted(range(count), key=lambda place: abs(place - (count - 1) / 2))
    frames = []
    for beat in range(2):
        picture = Grid()
        BACKDROPS[world - 1](picture)
        for number in reversed(range(count)):
            species, color, stage = team[number]
            middle = round(WIDE * (places[number] + 0.5) / count)
            size = min(2 if number == 0 else 1, stage)  # There is no room for the biggest ones
            pet = draw_pet(species, color, size, mood if number == 0 else "happy", hat if number == 0 else None, (beat + number) % 2, False)
            pet = with_aura(pet, color, stage, beat)
            drop = 3 if number == 0 else 0
            picture.oval(middle, GROUND + 1 + drop, SIZES[size][2] + 4, 1, OUTLINE)
            for (x, y), shade in pet.cells.items():
                picture.dot(x - CENTER + middle, y + drop, shade)
        frames.append(([[picture.cells.get((x, y), OUTLINE) for x in range(WIDE)] for y in range(HEIGHT)], 45))
    return write_gif(frames, 4)

# --- The weekend boss ---

NIGHTMARE = (0x120A1E, 0x2A1440, 0x46205E, 0x6B2C74, 0x9C3A74, 0xD9505F, 0xFFA060)  # Dark to light
BOSS_HEIGHT = 90

def darkened(color: int) -> int:
    light = ((color >> 16) * 3 + (color >> 8 & 255) * 6 + (color & 255)) / 2560
    return NIGHTMARE[min(len(NIGHTMARE) - 1, int(light * len(NIGHTMARE)))]

@functools.lru_cache(maxsize=4)
def boss_picture(species: str) -> bytes:
    """A legendary pet as a huge nightmare, twice as big as normal, as an animated GIF."""
    floor, frames = BOSS_HEIGHT - 12, []
    for beat in range(2):
        picture = Grid()
        for y in range(BOSS_HEIGHT):
            picture.box(0, y, WIDE - 1, y, (0x1B1030, 0x2B1540, 0x431C4C, 0x642850)[min(3, y * 4 // floor)] if y < floor else 0x150C22)
        picture.oval(124, 20, 13, 13, 0xC23B4E)
        picture.oval(129, 17, 10, 11, 0x2B1540)
        for number in range(26):  # Sparks that rise
            picture.box(number * 61 % WIDE, (number * 29 + 3 - beat * 2) % floor, number * 61 % WIDE, (number * 29 + 3 - beat * 2) % floor + number % 2, 0xFF7A5C if number % 3 else 0xFFC27A)
        for x in range(0, WIDE, 7):
            picture.triangle((x, floor), (x + 7, floor), (x + 3, floor - 3 - x * 5 % 6), 0x150C22)
        for (x, y), shade in draw_pet(species, CREATURES[species].colors[0], 4, "sad", None, beat, False).cells.items():
            left, top = (x - CENTER) * 2 + WIDE // 2, (y - GROUND) * 2 + floor + 4
            picture.box(left, top, left + 1, top + 1, darkened(shade))
        frames.append(([[picture.cells.get((x, y), OUTLINE) for x in range(WIDE)] for y in range(BOSS_HEIGHT)], 55))
    return write_gif(frames, 4)

@functools.lru_cache(maxsize=None)
def portrait(species: str) -> bytes:
    """A small still picture without a background, as a PNG file."""
    size, scale = 40, 3
    cells = draw_pet(species, CREATURES[species].colors[0], 1, "happy", None, 0, False).cells
    rows = []
    for y in range(size):
        spots = [cells.get((x + CENTER - size // 2 + 2, y + GROUND + 3 - size)) for x in range(size)]
        row = b"".join((b"\0\0\0\0" if spot is None else spot.to_bytes(3, "big") + b"\xff") * scale for spot in spots)
        rows.append((b"\0" + row) * scale)

    return write_png(size * scale, size * scale, b"".join(rows), 6)

def write_png(width: int, height: int, rows: bytes, kind: int) -> bytes:
    """kind is 6 for colors that can be see-through, or 2 for normal ones. Every row starts with a 0."""
    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    header = struct.pack(">IIBBBBB", width, height, 8, kind, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")

@functools.lru_cache(maxsize=32)
def book_page(pets: tuple[tuple[str, str | None], ...]) -> bytes:
    """A page of the collection book, as a PNG file. pets: (species, color), without a color for the ones that are missing."""
    across, size, scale, page = 8, 40, 2, Grid()
    down = -(-len(pets) // across)
    for number, (species, color) in enumerate(pets):
        left, top = number % across * size, number // across * size
        page.box(left + 1, top + 1, left + size - 2, top + size - 2, 0x3A4570 if color else 0x26283A)
        for (x, y), shade in draw_pet(species, color or CREATURES[species].colors[0], 0, "happy", None, 0, False).cells.items():
            x, y = x + left - CENTER + size // 2, y + top - GROUND + size - 5
            if left < x < left + size - 1 and top < y < top + size - 1:
                page.dot(x, y, shade if color else 0x14151F)
    rows = []
    for y in range(down * size):
        rows.append((b"\0" + b"".join(page.cells.get((x, y), 0x1B1D2B).to_bytes(3, "big") * scale for x in range(across * size))) * scale)
    return write_png(across * size * scale, down * size * scale, b"".join(rows), 2)

def battle_picture(left: tuple[str, str, int], right: tuple[str, str, int], world: int) -> bytes:
    """Two main pets facing each other, as an animated GIF. Each is (species, color, stage)."""
    frames = []
    for beat in range(2):
        picture = Grid()
        BACKDROPS[world - 1](picture)
        for side, (species, color, stage) in ((-1, left), (1, right)):
            middle = WIDE // 2 + side * (38 - beat * 3)
            pet = with_aura(draw_pet(species, color, stage, "happy", None, beat, False), color, stage, beat)
            picture.oval(middle, GROUND + 2, SIZES[stage][2] + 4, 1, OUTLINE)
            for (x, y), shade in pet.cells.items():
                picture.dot(middle - side * (x - CENTER), y + 1, shade)
        for number in range(8):  # Sparks where they meet
            if number % 2 == beat:
                picture.box(WIDE // 2 + (number * 7) % 9 - 4, 16 + number * 3, WIDE // 2 + (number * 7) % 9 - 3, 17 + number * 3, 0xFFE066)
        frames.append(([[picture.cells.get((x, y), OUTLINE) for x in range(WIDE)] for y in range(HEIGHT)], 45))
    return write_gif(frames, 4)
