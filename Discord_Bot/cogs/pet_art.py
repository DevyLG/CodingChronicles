"""Draws the server pet as a small animated pixel picture.

Everything is drawn with plain Python on a grid of WIDTH x HEIGHT colors, so the bot needs no image library.
"""
import functools
import struct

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
}
SPECIES = ("dragon", "fox", "cat", "axolotl")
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

def draw_pet(species: str, color: str, stage: int, mood: str, hat: str | None, bob: int, blink: bool) -> Grid:
    fur, belly, trim = COLORS[color]
    head_w, head_h, body_w, body_h = SIZES[stage]
    pet, x = Grid(), CENTER
    body_y = GROUND - body_h
    head_y = body_y - body_h - head_h + 4 + bob
    top = head_y - head_h

    # Behind the body
    tail = x + body_w
    if species == "dragon":
        pet.triangle((tail - 3, GROUND - 4), (tail - 2, GROUND), (tail + 8, GROUND - 3), fur)
        pet.triangle((tail + 6, GROUND - 6), (tail + 6, GROUND), (tail + 10, GROUND - 4), trim)
        if stage >= 2:
            reach = 4 + stage * 2
            for side in (-1, 1):
                edge = x + side * (body_w - 2)
                pet.triangle((edge, body_y - 4), (edge, body_y + 3), (edge + side * reach, body_y - 7 + bob * 2), trim)
    elif species == "fox":
        pet.oval(tail + 3, GROUND - 6 + bob, 5, 3 + stage // 2, trim)
        pet.oval(tail + 7, GROUND - 8 + bob, 2, 2, belly)
    elif species == "cat":
        pet.box(tail - 2, GROUND - 2, tail + 5, GROUND, trim)
        pet.box(tail + 4, GROUND - 8 - stage + bob, tail + 6, GROUND - 1, trim)
    else:
        pet.triangle((tail - 3, GROUND - 7), (tail - 3, GROUND), (tail + 9, GROUND - 2 + bob), fur)

    # Ears, horns and gills
    for side in (-1, 1):
        edge = x + side * head_w
        if species == "dragon":
            pet.triangle((x + side * 3, top + 2), (x + side * 7, top + 3), (x + side * (6 + stage // 2), top - 3 - stage // 2), belly)
        elif species == "axolotl":
            for drop in (-3, 1, 5):
                pet.triangle((edge - side * 2, head_y + drop - 1), (edge - side * 2, head_y + drop + 1), (edge + side * 5, head_y + drop * 1.6 - 2), trim)
        else:
            tall = 5 if species == "fox" else 4
            pet.triangle((x + side * 2, top + 1), (edge, top + 6), (edge - side, top - tall), trim)
            pet.triangle((x + side * 5, top + 2), (edge - side, top + 4), (edge - side * 2, top - tall + 3), PINK)

    pet.oval(x, body_y, body_w, body_h, fur)
    pet.oval(x, body_y + 1, body_w - 3, body_h - 1, belly)
    for side in (-1, 1):
        pet.oval(x + side * (body_w - 3), GROUND, 3, 1, fur)
    pet.outline()

    head = Grid()
    head.oval(x, head_y, head_w, head_h, fur)
    if species in ("fox", "cat"):
        head.oval(x, head_y + head_h - 3, head_w - 4, 3, belly)
    head.outline()
    pet.cells.update({spot: shade for spot, shade in head.cells.items() if shade != OUTLINE or spot[1] > head_y or spot not in pet.cells})

    # Face
    eye = head_w // 2
    for side in (-1, 1):
        ex, ey = x + side * eye, head_y + 1
        if blink:
            pet.box(ex - 1, ey + 1, ex + 1, ey + 1, OUTLINE)
        elif mood == "sad":
            pet.box(ex - 1, ey, ex + 1, ey + 2, OUTLINE)
            pet.box(ex - 1, ey - 1, ex + 1, ey - 1, trim)
            pet.dot(ex, ey, WHITE)
        else:
            pet.box(ex - 1, ey - 1, ex + 1, ey + 2, OUTLINE)
            pet.dot(ex - 1, ey - 1, WHITE)
        if mood == "happy":
            pet.box(ex + side * 2 - 1, ey + 4, ex + side * 2 + 1, ey + 4, PINK)
    mouth = head_y + 5
    if species in ("fox", "cat"):
        pet.box(x - 1, mouth - 2, x + 1, mouth - 2, OUTLINE)
    if mood == "sad":
        pet.box(x - 1, mouth, x + 1, mouth, OUTLINE)
        sprinkle(pet, ((x - 2, mouth + 1), (x + 2, mouth + 1)), OUTLINE)
        pet.box(x + eye, head_y + 5 + bob, x + eye, head_y + 6 + bob, 0x7FD4FF)
    else:
        sprinkle(pet, ((x - 2, mouth - 1), (x + 2, mouth - 1), (x - 1, mouth), (x + 1, mouth), (x, mouth)), OUTLINE)
        if mood == "happy":
            pet.dot(x, mouth, PINK)
            pet.dot(x, mouth + 1, OUTLINE)

    if hat:
        worn = Grid()
        HATS[hat](worn, x, top, head_w)
        worn.outline()
        pet.cells.update(worn.cells)
    return pet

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
