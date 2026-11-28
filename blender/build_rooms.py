"""Комнаты для витрины клиента: ванная, прихожая, кухня, гостиная. Изделие из стекла браузер ставит
к задней стене в настоящем размере, рядом с узнаваемыми вещами (раковина, дверь, комод, плита, диван).

Запуск (Blender 5.2 без окна):
  Blender -b -P blender/build_rooms.py -- preview [bath hall kitchen living]   # пробные кадры в blender/out/
  Blender -b -P blender/build_rooms.py -- final   [bath hall kitchen living]   # кадры, глубина, панорама, room_*.json

На каждую комнату два кадра: широкий (компьютер) и высокий (телефон), у каждого своя глубина и свой json
в том же виде, что show.json: кадр + глубина + камера + стена. В json ещё «места» (spots) — куда браузер
ставит каждое изделие, в метрах в осях стены: x вдоль стены вправо, y вверх от пола, z от стены в комнату.
"""
import bpy, bmesh, sys, os, json, math, random, zlib, struct
from mathutils import Vector, Matrix

ARGS = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
MODE = ARGS[0] if ARGS else 'preview'
ROOMS = [a for a in ARGS[1:]] or ['bath', 'hall', 'kitchen', 'living']
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'out')
WEB = os.path.join(os.path.dirname(HERE), 'web', 'assets')
os.makedirs(OUT, exist_ok=True)

RW, RD, RH = 5.0, 4.6, 2.7                 # комната: ширина, глубина, высота; задняя стена — плоскость y = 0
DEPTH_NEAR, DEPTH_FAR = 0.3, 20.0
SUN_DIR = Vector((0.86, 0.33, -0.38)).normalized()     # низкое солнце через окно в левой стене


# ---------------------------------------------------------------- материалы
def bsdf(m):
    return next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')


def principled(name, color, rough=0.5, metal=0.0, **extra):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = bsdf(m)
    b.inputs['Base Color'].default_value = (*color, 1)
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = metal
    for k, v in extra.items():
        if k in b.inputs:
            b.inputs[k].default_value = v
    return m


def emission(name, color, strength):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    e = nt.nodes.new('ShaderNodeEmission')
    e.inputs['Color'].default_value = (*color, 1)
    e.inputs['Strength'].default_value = strength
    o = nt.nodes.new('ShaderNodeOutputMaterial')
    nt.links.new(e.outputs[0], o.inputs['Surface'])
    return m


def sock(n, name, kind=None, out=False):
    return next(s for s in (n.outputs if out else n.inputs) if s.name == name and (kind is None or s.type == kind) and s.enabled)


def math_node(nt, op, a, b=None):
    n = nt.nodes.new('ShaderNodeMath')
    n.operation = op
    for i, v in enumerate((a, b)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = v
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[0]


def mixc(nt, fac, a, b):
    n = nt.nodes.new('ShaderNodeMix')
    n.data_type = 'RGBA'
    for s, v in ((sock(n, 'Factor', 'VALUE'), fac), (sock(n, 'A', 'RGBA'), a), (sock(n, 'B', 'RGBA'), b)):
        if isinstance(v, (int, float)):
            s.default_value = v
        elif isinstance(v, tuple):
            s.default_value = v if len(v) == 4 else (*v, 1)
        else:
            nt.links.new(v, s)
    return sock(n, 'Result', 'RGBA', out=True)


def coord(nt, axis):
    co = nt.nodes.new('ShaderNodeTexCoord')
    dot = nt.nodes.new('ShaderNodeVectorMath')
    dot.operation = 'DOT_PRODUCT'
    nt.links.new(co.outputs['Object'], dot.inputs[0])
    dot.inputs[1].default_value = axis
    return sock(dot, 'Value', out=True)


def grout(nt, axis, period, width):
    """1 на шве плитки шириной width, 0 на самой плитке."""
    f = math_node(nt, 'FRACT', math_node(nt, 'MULTIPLY', coord(nt, axis), 1.0 / period))
    return math_node(nt, 'LESS_THAN', f, width / period)


def tiles(name, color, joint, size, rough=0.12, axes=((1, 0, 0), (0, 0, 1))):
    """Плитка: цвет, цвет шва, размер (a, b) по двум осям объекта."""
    m = principled(name, color, rough=rough)
    nt = m.node_tree
    b = bsdf(m)
    g = math_node(nt, 'MAXIMUM', grout(nt, axes[0], size[0], 0.003), grout(nt, axes[1], size[1], 0.003))
    nt.links.new(mixc(nt, g, color, joint), b.inputs['Base Color'])
    nt.links.new(math_node(nt, 'ADD', math_node(nt, 'MULTIPLY', g, 0.6), rough), b.inputs['Roughness'])
    return m


def planks(name, color, period=0.19):
    """Паркет: доски вдоль X, у каждой свой оттенок."""
    m = principled(name, color, rough=0.35)
    nt = m.node_tree
    b = bsdf(m)
    row = math_node(nt, 'FLOOR', math_node(nt, 'MULTIPLY', coord(nt, (0, 1, 0)), 1.0 / period))
    shift = math_node(nt, 'MULTIPLY', math_node(nt, 'FRACT', math_node(nt, 'MULTIPLY', row, 0.618)), 1.7)
    along = math_node(nt, 'FLOOR', math_node(nt, 'ADD', math_node(nt, 'MULTIPLY', coord(nt, (1, 0, 0)), 1 / 1.2), shift))
    seed = math_node(nt, 'FRACT', math_node(nt, 'MULTIPLY', math_node(nt, 'ADD', row, math_node(nt, 'MULTIPLY', along, 7.31)), 0.7548))
    dark = tuple(c * 0.78 for c in color)
    base = mixc(nt, seed, color, dark)
    seam = math_node(nt, 'LESS_THAN', math_node(nt, 'FRACT', math_node(nt, 'MULTIPLY', coord(nt, (0, 1, 0)), 1.0 / period)), 0.012)
    nt.links.new(mixc(nt, seam, base, tuple(c * 0.45 for c in color)), b.inputs['Base Color'])
    return m


M = {}


def make_materials():
    M.update(
        plaster=principled('Plaster', (0.83, 0.82, 0.79), rough=0.92),
        plaster_warm=principled('PlasterWarm', (0.80, 0.76, 0.70), rough=0.92),
        plaster_sage=principled('PlasterSage', (0.70, 0.74, 0.68), rough=0.92),
        ceiling=principled('Ceiling', (0.9, 0.9, 0.89), rough=0.95),
        tile_wall=tiles('TileWall', (0.86, 0.85, 0.82), (0.62, 0.61, 0.58), (0.6, 0.3), rough=0.1),
        tile_floor=tiles('TileFloor', (0.58, 0.56, 0.53), (0.36, 0.35, 0.33), (0.6, 0.6), rough=0.35, axes=((1, 0, 0), (0, 1, 0))),
        oak_floor=planks('OakFloor', (0.62, 0.47, 0.32)),
        oak=principled('Oak', (0.55, 0.39, 0.24), rough=0.45),
        walnut=principled('Walnut', (0.28, 0.17, 0.10), rough=0.4),
        ceramic=principled('Ceramic', (0.93, 0.93, 0.92), rough=0.06, **{'Coat Weight': 0.6}),
        chrome=principled('Chrome', (0.9, 0.9, 0.9), rough=0.07, metal=1.0),
        black=principled('BlackMetal', (0.025, 0.025, 0.027), rough=0.35, metal=0.6),
        steel=principled('Steel', (0.62, 0.63, 0.64), rough=0.25, metal=1.0),
        door=principled('Door', (0.24, 0.15, 0.09), rough=0.42),
        trim=principled('Trim', (0.9, 0.9, 0.88), rough=0.5),
        sage=principled('Cabinet', (0.42, 0.50, 0.44), rough=0.55),
        quartz=principled('Quartz', (0.9, 0.89, 0.86), rough=0.18),
        hob=principled('Hob', (0.01, 0.01, 0.012), rough=0.05, **{'Coat Weight': 1.0}),
        fridge=principled('Fridge', (0.86, 0.86, 0.85), rough=0.3, metal=0.2),
        sofa=principled('Sofa', (0.64, 0.61, 0.56), rough=0.95),
        terracotta=principled('Terracotta', (0.66, 0.33, 0.21), rough=0.9),
        mustard=principled('Mustard', (0.78, 0.58, 0.20), rough=0.9),
        towel=principled('Towel', (0.47, 0.56, 0.49), rough=0.98),
        rug=principled('Rug', (0.80, 0.75, 0.66), rough=1.0),
        leaf=principled('Leaf', (0.13, 0.28, 0.12), rough=0.45),
        pot=principled('Pot', (0.88, 0.86, 0.82), rough=0.6),
        book1=principled('Book1', (0.20, 0.30, 0.42), rough=0.7),
        book2=principled('Book2', (0.82, 0.78, 0.70), rough=0.7),
        lemon=principled('Lemon', (0.85, 0.68, 0.10), rough=0.4),
        board=principled('Board', (0.66, 0.50, 0.32), rough=0.55),
        shade=emission('LampShade', (1.0, 0.86, 0.66), 2.5),
        frame=principled('WinFrame', (0.92, 0.92, 0.9), rough=0.4),
        dark=principled('Dark', (0.06, 0.06, 0.065), rough=0.6),
        print_=principled('Print', (0.74, 0.66, 0.55), rough=0.8),
        water=principled('BathInner', (0.9, 0.9, 0.9), rough=0.08),
    )


# ---------------------------------------------------------------- геометрия
def col():
    return bpy.context.scene.collection


def box(name, size, loc, mat, rot=(0, 0, 0), bevel=0.0, seg=3):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Diagonal((size[0], size[1], size[2], 1.0)))
    bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    ob.rotation_euler = rot
    me.materials.append(mat)
    col().objects.link(ob)
    if bevel > 0:
        for p in me.polygons:
            p.use_smooth = True
        mod = ob.modifiers.new('Bevel', 'BEVEL')
        mod.width = bevel; mod.segments = seg; mod.limit_method = 'ANGLE'
        try:
            mod.harden_normals = True
        except Exception:
            pass
    return ob


def cyl(name, r, h, loc, mat, axis='Z', seg=32, r2=None, rot=None):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=seg, radius1=r, radius2=r if r2 is None else r2, depth=h)
    if axis == 'X':
        bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, 'Y'))
    elif axis == 'Y':
        bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, 'X'))
    bm.normal_update()
    ax = {'X': Vector((1, 0, 0)), 'Y': Vector((0, 1, 0)), 'Z': Vector((0, 0, 1))}[axis]
    for f in bm.faces:
        f.smooth = abs(f.normal.dot(ax)) < 0.5
    bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    if rot:
        ob.rotation_euler = rot
    me.materials.append(mat)
    col().objects.link(ob)
    return ob


def ball(name, r, loc, mat, scale=(1, 1, 1), cut_top=False, shell=0.0):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=40, v_segments=20, radius=r)
    if cut_top:                                   # чаша: верхняя половина срезана
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z > 1e-4], context='VERTS')
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc; ob.scale = scale
    me.materials.append(mat)
    col().objects.link(ob)
    if shell:
        s = ob.modifiers.new('Shell', 'SOLIDIFY'); s.thickness = shell; s.offset = 1.0
    return ob


def blade(name, loc, h, w, tilt, turn, mat):
    """Лист сансевиерии: сплюснутый конус."""
    o = cyl(name, w, h, (0, 0, 0), mat, seg=12, r2=0.002)
    o.scale = (1, 0.18, 1)
    o.rotation_euler = (tilt, 0, turn)
    o.location = (loc[0] + math.sin(turn) * math.sin(tilt) * h / 2, loc[1] - math.cos(turn) * math.sin(tilt) * h / 2, loc[2] + math.cos(tilt) * h / 2)
    return o


def plant(x, y, size=1.0):
    cyl('Pot', 0.16 * size, 0.32 * size, (x, y, 0.16 * size), M['pot'], r2=0.13 * size)
    rnd = random.Random(int(x * 100 + y * 10))
    for i in range(9):
        a = i / 9 * math.tau + rnd.uniform(-0.2, 0.2)
        blade('Leaf', (x + 0.04 * math.cos(a) * size, y + 0.04 * math.sin(a) * size, 0.3 * size), rnd.uniform(0.55, 0.95) * size,
              rnd.uniform(0.035, 0.05) * size, rnd.uniform(0.05, 0.28), a, M['leaf'])


def shell_room(wall_mat, floor_mat, window=True):
    """Пол, задняя и боковые стены, потолок; окно в левой стене. Передней стены нет — оттуда мягкий свет."""
    box('Floor', (RW + 0.4, RD + 1.2, 0.1), (0, -RD / 2 + 0.3, -0.05), floor_mat)
    box('Back', (RW + 0.4, 0.2, RH), (0, 0.1, RH / 2), wall_mat)
    box('Right', (0.2, RD + 1.2, RH), (RW / 2 + 0.1, -RD / 2 + 0.3, RH / 2), wall_mat)
    box('Ceiling', (RW + 0.4, RD + 1.2, 0.1), (0, -RD / 2 + 0.3, RH + 0.05), M['ceiling'])
    box('Skirting', (RW, 0.015, 0.07), (0, -0.0075, 0.035), M['trim'])
    box('SkirtingR', (0.015, RD, 0.07), (RW / 2 - 0.0075, -RD / 2, 0.035), M['trim'])
    # левая стена с окном: проём y −1.75…−0.35, z 0.75…2.35
    x = -RW / 2 - 0.1
    y0, y1, z0, z1 = -1.75, -0.35, 0.75, 2.35
    box('LeftA', (0.2, abs(y0 - (-RD - 0.3)), RH), (x, (y0 + (-RD - 0.3)) / 2, RH / 2), wall_mat)
    box('LeftB', (0.2, abs(0.2 - y1), RH), (x, (y1 + 0.2) / 2, RH / 2), wall_mat)
    box('LeftLow', (0.2, y1 - y0, z0), (x, (y0 + y1) / 2, z0 / 2), wall_mat)
    box('LeftHigh', (0.2, y1 - y0, RH - z1), (x, (y0 + y1) / 2, (RH + z1) / 2), wall_mat)
    if window:
        f = 0.05
        for (sy, sz, py, pz) in ((y1 - y0, f, (y0 + y1) / 2, z0 + f / 2), (y1 - y0, f, (y0 + y1) / 2, z1 - f / 2),
                                 (f, z1 - z0, y0 + f / 2, (z0 + z1) / 2), (f, z1 - z0, y1 - f / 2, (z0 + z1) / 2),
                                 (f * 0.8, z1 - z0, (y0 + y1) / 2, (z0 + z1) / 2), (y1 - y0, f * 0.8, (y0 + y1) / 2, z0 + (z1 - z0) * 0.62)):
            box('WinFrame', (0.07, sy, sz), (x + 0.02, py, pz), M['frame'])
        box('Sill', (0.28, y1 - y0 + 0.1, 0.03), (x + 0.12, (y0 + y1) / 2, z0 - 0.015), M['trim'])


def switch(x, z):
    box('Switch', (0.085, 0.012, 0.085), (x, -0.006, z), M['trim'], bevel=0.006)


def outlet(x, z):
    box('Outlet', (0.085, 0.012, 0.085), (x, -0.006, z), M['trim'], bevel=0.006)
    cyl('OutletHole', 0.024, 0.004, (x, -0.0125, z), M['dark'], axis='Y')


# ---------------------------------------------------------------- комнаты
# Места изделий: x вдоль стены, y высота, z от стены. 'bottom' — нижний край изделия на стене,
# 'top' — высота стола, 'rim' — борт ванны, 'floor' — стоит на полу, 'ceil' — потолок (выше не поднимать).
def bath():
    shell_room(M['tile_wall'], M['tile_floor'])
    # тумба с накладной раковиной слева
    vx = -1.0
    box('Vanity', (0.9, 0.48, 0.5), (vx, -0.24, 0.6), M['oak'], bevel=0.01)
    box('VanityGap', (0.86, 0.005, 0.004), (vx, -0.482, 0.6), M['walnut'])
    box('VanityTop', (0.92, 0.5, 0.03), (vx, -0.25, 0.865), M['quartz'], bevel=0.004)
    ball('Basin', 0.26, (vx, -0.27, 0.88 + 0.13), M['ceramic'], scale=(1.0, 0.72, 0.5), cut_top=True, shell=0.014)
    cyl('Drain', 0.025, 0.004, (vx, -0.27, 0.885), M['chrome'])
    # смеситель из стены
    cyl('MixerPlate', 0.035, 0.01, (vx, -0.005, 1.12), M['chrome'], axis='Y')
    cyl('Spout', 0.011, 0.2, (vx, -0.1, 1.12), M['chrome'], axis='Y')
    cyl('Lever', 0.006, 0.07, (vx + 0.05, -0.03, 1.15), M['chrome'], rot=(0, math.radians(60), 0))
    # ванна
    tx0, tx1, td, th = -0.35, 1.35, 0.75, 0.56
    tx = (tx0 + tx1) / 2
    box('TubFront', (tx1 - tx0, 0.07, th), (tx, -td + 0.035, th / 2), M['ceramic'], bevel=0.02)
    box('TubBack', (tx1 - tx0, 0.07, th), (tx, -0.035, th / 2), M['ceramic'], bevel=0.02)
    box('TubL', (0.07, td, th), (tx0 + 0.035, -td / 2, th / 2), M['ceramic'], bevel=0.02)
    box('TubR', (0.07, td, th), (tx1 - 0.035, -td / 2, th / 2), M['ceramic'], bevel=0.02)
    box('TubIn', (tx1 - tx0 - 0.1, td - 0.1, 0.2), (tx, -td / 2, 0.15), M['water'], bevel=0.06)
    # смеситель и лейка у левого края ванны
    cyl('TubMixer', 0.03, 0.012, (tx0 + 0.35, -0.006, 0.78), M['chrome'], axis='Y')
    cyl('TubSpout', 0.012, 0.16, (tx0 + 0.35, -0.08, 0.76), M['chrome'], axis='Y')
    cyl('ShowerRail', 0.011, 0.9, (tx0 + 0.35, -0.03, 1.55), M['chrome'])
    cyl('ShowerHead', 0.05, 0.03, (tx0 + 0.35, -0.08, 1.95), M['chrome'], axis='Y', rot=None)
    # полотенцесушитель справа и полотенце
    for k in range(5):
        cyl('Rail', 0.011, 0.5, (2.0, -0.07, 0.9 + k * 0.12), M['chrome'], axis='X')
    for sx in (-0.25, 0.25):
        cyl('RailPost', 0.013, 0.6, (2.0 + sx, -0.07, 1.14), M['chrome'])
    box('Towel', (0.42, 0.05, 0.5), (2.0, -0.11, 1.0), M['towel'], bevel=0.02)
    plant(1.85, -0.55, 0.9)
    switch(-2.1, 1.0)
    return dict(
        mirror=dict(x=vx, bottom=1.22, ceil=2.6, maxw=1.6),
        shelf=dict(x=0.55, y=1.18, ceil=2.6),
        shower=dict(x=tx0 + 0.04, rim=th, z=td - 0.035),        # шторка на переднем борту ванны
    ), dict(wide=dict(pos=(0.55, -3.85, 1.5), target=(-0.2, 0, 1.15), lens=26.0),
            tall=dict(pos=(0.05, -3.45, 1.78), target=(-0.4, 0, 0.5), lens=19.0))


def hall():
    shell_room(M['plaster_warm'], M['oak_floor'])
    # входная дверь в наличнике
    dx = -1.35
    box('Door', (0.9, 0.05, 2.05), (dx, -0.03, 1.025), M['door'], bevel=0.004)
    for (sx, sz, px, pz) in ((0.07, 2.12, dx - 0.485, 1.06), (0.07, 2.12, dx + 0.485, 1.06), (1.04, 0.07, dx, 2.085)):
        box('Casing', (sx, 0.02, sz), (px, -0.012, pz), M['trim'], bevel=0.003)
    cyl('Handle', 0.009, 0.14, (dx + 0.34, -0.09, 1.0), M['chrome'], axis='X')
    cyl('Rose', 0.025, 0.012, (dx + 0.39, -0.06, 1.0), M['chrome'], axis='Y')
    cyl('Lock', 0.016, 0.01, (dx + 0.39, -0.06, 1.12), M['chrome'], axis='Y')
    # крючки для одежды
    box('HookRail', (0.7, 0.025, 0.08), (-0.25, -0.012, 1.7), M['oak'], bevel=0.004)
    for k in range(4):
        cyl('Hook', 0.012, 0.07, (-0.49 + k * 0.16, -0.06, 1.69), M['black'], axis='Y')
    box('Bag', (0.32, 0.08, 0.38), (-0.33, -0.1, 1.43), M['terracotta'], bevel=0.03)
    # комод
    cx = 0.85
    box('Chest', (1.2, 0.42, 0.72), (cx, -0.21, 0.5), M['oak'], bevel=0.008)
    for z in (0.38, 0.62):
        box('Seam', (1.16, 0.004, 0.004), (cx, -0.422, z), M['walnut'])
    for z in (0.26, 0.5, 0.74):
        box('Pull', (0.16, 0.02, 0.012), (cx, -0.43, z), M['black'])
    for sx in (-0.54, 0.54):
        for sy in (-0.06, -0.36):
            cyl('Leg', 0.014, 0.14, (cx + sx, sy, 0.07), M['black'])
    # на комоде: лампа, книги, чаша
    cyl('LampBase', 0.06, 0.28, (cx + 0.38, -0.2, 0.86 + 0.14), M['ceramic'], r2=0.04)
    cyl('LampShade', 0.13, 0.18, (cx + 0.38, -0.2, 1.2), M['shade'], r2=0.1)
    box('Book', (0.24, 0.17, 0.035), (cx - 0.3, -0.2, 0.877), M['book1'])
    box('Book', (0.22, 0.16, 0.03), (cx - 0.3, -0.2, 0.91), M['book2'], rot=(0, 0, 0.12))
    ball('Bowl', 0.1, (cx - 0.02, -0.22, 0.9), M['terracotta'], scale=(1, 1, 0.5), cut_top=True, shell=0.008)
    box('Runner', (1.4, 2.2, 0.008), (-0.1, -1.6, 0.004), M['rug'], bevel=0.003)
    plant(2.05, -0.4, 1.15)
    switch(dx + 0.65, 1.0)
    return dict(
        mirror=dict(x=cx, bottom=1.02, ceil=2.6, maxw=1.6),
        shelf=dict(x=-0.25, y=1.98, ceil=2.6),
    ), dict(wide=dict(pos=(0.55, -3.9, 1.5), target=(-0.15, 0, 1.12), lens=26.0),
            tall=dict(pos=(0.55, -3.45, 1.78), target=(0.35, 0, 0.5), lens=19.0))


def kitchen():
    shell_room(M['plaster'], M['oak_floor'])
    x0, x1 = -2.3, 0.9                      # нижние шкафы
    w = x1 - x0
    box('Base', (w, 0.58, 0.8), (x0 + w / 2, -0.29, 0.44), M['sage'], bevel=0.004)
    box('Plinth', (w, 0.5, 0.1), (x0 + w / 2, -0.26, 0.05), M['dark'])
    n = 5
    for k in range(1, n):
        box('FrontSeam', (0.004, 0.004, 0.76), (x0 + w * k / n, -0.582, 0.46), M['dark'])
    for k in range(n):
        box('Pull', (0.2, 0.02, 0.012), (x0 + w * (k + 0.5) / n, -0.6, 0.78), M['black'])
    box('Counter', (w + 0.02, 0.62, 0.04), (x0 + w / 2, -0.31, 0.88), M['quartz'], bevel=0.004)
    # мойка и смеситель
    sx = -1.25
    box('Sink', (0.55, 0.42, 0.006), (sx, -0.3, 0.9005), M['steel'])
    box('SinkIn', (0.5, 0.38, 0.004), (sx, -0.3, 0.902), M['dark'])
    cyl('TapBody', 0.018, 0.34, (sx, -0.08, 1.07), M['chrome'])
    cyl('TapArm', 0.013, 0.2, (sx, -0.17, 1.23), M['chrome'], axis='Y')
    cyl('TapNose', 0.013, 0.06, (sx, -0.26, 1.2), M['chrome'])
    # варочная панель и кастрюля
    hx = 0.15
    box('Hob', (0.58, 0.5, 0.006), (hx, -0.3, 0.903), M['hob'])
    cyl('PotK', 0.11, 0.14, (hx - 0.12, -0.33, 0.976), M['steel'])
    # доска у стены, лимоны
    box('Board', (0.36, 0.02, 0.46), (-0.55, -0.04, 1.13), M['board'], rot=(math.radians(-8), 0, 0), bevel=0.006)
    for (lx, ly) in ((-2.0, -0.25), (-1.9, -0.32), (-1.96, -0.18)):
        ball('Lemon', 0.035, (lx, ly, 0.935), M['lemon'], scale=(1.2, 1, 1))
    # верхние шкафы слева
    ux0, ux1 = -2.3, -0.75
    uw = ux1 - ux0
    box('Upper', (uw, 0.34, 0.72), (ux0 + uw / 2, -0.17, 1.95), M['sage'], bevel=0.004)
    box('UpperSeam', (0.004, 0.004, 0.7), (ux0 + uw / 2, -0.342, 1.95), M['dark'])
    for sxp in (ux0 + uw / 2 - 0.06, ux0 + uw / 2 + 0.06):
        box('UPull', (0.012, 0.02, 0.16), (sxp, -0.36, 1.7), M['black'])
    # холодильник справа
    box('Fridge', (0.7, 0.66, 2.05), (1.75, -0.33, 1.025), M['fridge'], bevel=0.01)
    box('FridgeSeam', (0.7, 0.004, 0.004), (1.75, -0.662, 1.25), M['dark'])
    box('FridgePull', (0.02, 0.03, 0.6), (1.45, -0.68, 1.6), M['steel'])
    outlet(-0.3, 1.08)
    return dict(
        backsplash=dict(x=-0.7, bottom=0.905, ceil=1.585, maxw=3.0),
        shelf=dict(x=0.6, y=1.5, ceil=2.6),
        insert=dict(x=0.05, left=ux1, y=1.95, ceil=2.6),      # left: вплотную к верхним шкафам
        door=dict(x=0.05, left=ux1, y=1.95, ceil=2.6),
    ), dict(wide=dict(pos=(0.35, -3.9, 1.55), target=(-0.4, 0, 1.2), lens=26.0),
            tall=dict(pos=(0.0, -3.45, 1.8), target=(-0.3, 0, 0.62), lens=19.0))


def living():
    shell_room(M['plaster_sage'], M['oak_floor'])
    # диван у стены слева
    sx, sw, sd = -1.25, 2.0, 0.9
    box('SofaBase', (sw, sd, 0.3), (sx, -sd / 2 - 0.02, 0.22), M['sofa'], bevel=0.04)
    box('SofaBack', (sw - 0.3, 0.24, 0.48), (sx, -0.14, 0.6), M['sofa'], bevel=0.08, seg=5)
    for k in (-1, 1):
        box('SofaArm', (0.17, sd, 0.56), (sx + k * (sw / 2 - 0.085), -sd / 2 - 0.02, 0.35), M['sofa'], bevel=0.07, seg=5)
        box('Seat', ((sw - 0.34) / 2 - 0.01, sd - 0.3, 0.16), (sx + k * (sw - 0.34) / 4, -sd / 2 - 0.1, 0.44), M['sofa'], bevel=0.06, seg=5)
    box('Pillow', (0.44, 0.14, 0.42), (sx - 0.55, -0.32, 0.66), M['terracotta'], rot=(math.radians(-14), 0, math.radians(6)), bevel=0.07, seg=5)
    box('Pillow', (0.4, 0.14, 0.38), (sx + 0.6, -0.32, 0.64), M['mustard'], rot=(math.radians(-14), 0, math.radians(-8)), bevel=0.07, seg=5)
    for k in (-1, 1):
        cyl('SofaLeg', 0.018, 0.07, (sx + k * (sw / 2 - 0.1), -0.12, 0.035), M['black'])
        cyl('SofaLeg', 0.018, 0.07, (sx + k * (sw / 2 - 0.1), -sd + 0.1, 0.035), M['black'])
    # торшер слева от дивана
    cyl('LampPole', 0.012, 1.5, (-2.32, -0.35, 0.75), M['black'])
    cyl('LampFoot', 0.14, 0.02, (-2.32, -0.35, 0.01), M['black'])
    cyl('LampShade2', 0.2, 0.26, (-2.32, -0.35, 1.58), M['shade'], r2=0.16)
    # ковёр, приставной столик, растение, картина справа
    box('Rug', (2.6, 1.9, 0.01), (-0.2, -1.55, 0.005), M['rug'], bevel=0.004)
    plant(2.05, -0.45, 1.2)
    box('PrintFrame', (0.52, 0.025, 0.7), (1.45, -0.013, 1.55), M['black'], bevel=0.003)
    box('Print', (0.44, 0.005, 0.62), (1.45, -0.027, 1.55), M['print_'])
    outlet(0.55, 0.3)
    return dict(
        mirror=dict(x=sx, bottom=1.02, ceil=2.6, maxw=2.0),
        top=dict(x=0.6, top=0.74, z=0.3),
        wall=dict(x=0.6, z=0.6, floor=0.0),
    ), dict(wide=dict(pos=(0.7, -4.0, 1.5), target=(0.1, 0, 1.0), lens=25.0),
            tall=dict(pos=(0.45, -3.7, 1.95), target=(0.2, 0, 0.2), lens=19.0))


BUILD = dict(bath=bath, hall=hall, kitchen=kitchen, living=living)


# ---------------------------------------------------------------- свет, камера, рендер
def setup_world(scene):
    world = bpy.data.worlds.new('Sky'); world.use_nodes = True; scene.world = world
    wn = world.node_tree
    bg = next(n for n in wn.nodes if n.type == 'BACKGROUND')
    sky = wn.nodes.new('ShaderNodeTexSky')
    kinds = [i.identifier for i in bpy.types.ShaderNodeTexSky.bl_rna.properties['sky_type'].enum_items]
    for want in ('MULTIPLE_SCATTERING', 'NISHITA', 'HOSEK_WILKIE', 'PREETHAM'):
        if want in kinds:
            sky.sky_type = want
            break
    elev = math.asin(-SUN_DIR.z)
    azim = math.atan2(-SUN_DIR.x, -SUN_DIR.y)
    for attr, val in (('sun_elevation', elev), ('sun_rotation', azim), ('sun_disc', False), ('sun_direction', (-SUN_DIR).normalized())):
        try:
            setattr(sky, attr, val)
        except Exception:
            pass
    wn.links.new(sky.outputs[0], bg.inputs['Color'])
    bg.inputs['Strength'].default_value = 0.4
    sun = bpy.data.lights.new('Sun', 'SUN'); sun.energy = 4.2; sun.angle = math.radians(1.5); sun.color = (1.0, 0.9, 0.78)
    so = bpy.data.objects.new('Sun', sun); col().objects.link(so)
    so.rotation_euler = (-SUN_DIR).to_track_quat('Z', 'Y').to_euler()
    # мягкий свет со стороны зрителя: как большое окно за спиной
    fill = bpy.data.lights.new('Fill', 'AREA'); fill.shape = 'RECTANGLE'; fill.size = 4.4; fill.size_y = 2.2
    fill.energy = 110.0; fill.color = (1.0, 0.97, 0.93)
    fo = bpy.data.objects.new('Fill', fill); col().objects.link(fo)
    fo.location = (0.4, -RD - 0.2, 1.7)
    fo.rotation_euler = (Vector((0, 0, 1.1)) - Vector(fo.location)).to_track_quat('-Z', 'Y').to_euler()
    return wn, bg, sky


def make_cam(name, pos, target, lens, vertical=False):
    c = bpy.data.cameras.new(name)
    c.lens = lens; c.clip_start = 0.05; c.clip_end = 100
    if vertical:
        c.sensor_fit = 'VERTICAL'; c.sensor_height = 36.0
    else:
        c.sensor_fit = 'HORIZONTAL'; c.sensor_width = 36.0
    o = bpy.data.objects.new(name, c); col().objects.link(o)
    o.location = pos
    o.rotation_euler = (Vector(target) - Vector(pos)).to_track_quat('-Z', 'Y').to_euler()
    return o


def setup_render(scene):
    scene.render.engine = 'CYCLES'
    try:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        prefs.compute_device_type = 'METAL'
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == 'METAL'
        scene.cycles.device = 'GPU'
    except Exception as e:
        print('GPU недоступен:', e)
    cy = scene.cycles
    cy.use_adaptive_sampling = True; cy.adaptive_threshold = 0.015
    cy.max_bounces = 8; cy.diffuse_bounces = 5; cy.glossy_bounces = 4; cy.transmission_bounces = 8; cy.transparent_max_bounces = 16
    cy.caustics_reflective = False; cy.caustics_refractive = False
    cy.sample_clamp_indirect = 6.0
    cy.use_denoising = True
    try:
        cy.denoiser = 'OPENIMAGEDENOISE'
    except Exception:
        pass
    vs = scene.view_settings
    try:
        vs.view_transform = 'AgX'
        vs.look = 'AgX - Medium High Contrast'
    except Exception:
        pass
    vs.exposure = 0.05
    return cy, vs


def render_to(scene, path, w, h, samples, fmt='JPEG'):
    scene.render.resolution_x = w; scene.render.resolution_y = h; scene.render.resolution_percentage = 100
    scene.cycles.samples = samples
    s = scene.render.image_settings
    s.file_format = fmt
    if fmt == 'JPEG':
        s.quality = 88
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)


def write_png_rg(path, w, h, hi, lo):
    """PNG RGB8: старший байт глубины в R, младший в G."""
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        row = bytearray(w * 3)
        row[0::3] = hi[y * w:(y + 1) * w]
        row[1::3] = lo[y * w:(y + 1) * w]
        raw += row

    def chunk(tag, data):
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(bytes(raw), 9)) + chunk(b'IEND', b'')
    open(path, 'wb').write(png)


def render_depth(scene, wn, bg, sky, w, h, name):
    import numpy as np
    cy, vs = scene.cycles, scene.view_settings
    dm = bpy.data.materials.new('DepthOverride'); dm.use_nodes = True
    nt = dm.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    cd = nt.nodes.new('ShaderNodeCameraData')
    em = nt.nodes.new('ShaderNodeEmission')
    o = nt.nodes.new('ShaderNodeOutputMaterial')
    nt.links.new(cd.outputs['View Z Depth'], em.inputs['Strength'])
    nt.links.new(em.outputs[0], o.inputs['Surface'])
    vl = bpy.context.view_layer
    vl.material_override = dm
    lights = [ob for ob in scene.objects if ob.type == 'LIGHT']
    for ob in lights:
        ob.hide_render = True
    old = (bg.inputs['Strength'].default_value, cy.samples, cy.use_denoising, cy.max_bounces, vs.exposure, vs.view_transform, vs.look)
    for l in list(wn.links):
        if l.to_node == bg:
            wn.links.remove(l)
    bg.inputs['Color'].default_value = (1, 1, 1, 1); bg.inputs['Strength'].default_value = 1000.0
    cy.use_denoising = False; cy.max_bounces = 0; cy.use_adaptive_sampling = False
    cy.pixel_filter_type = 'BOX'; cy.filter_width = 0.01
    vs.view_transform = 'Standard'; vs.exposure = 0.0
    try:
        vs.look = 'None'
    except Exception:
        pass
    scene.render.resolution_x = w; scene.render.resolution_y = h
    cy.samples = 1
    s = scene.render.image_settings
    s.file_format = 'OPEN_EXR'; s.color_depth = '32'; s.color_mode = 'RGB'
    path = os.path.join(OUT, 'room_depth.exr')
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path)
    px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)[::-1, :, 0]
    bpy.data.images.remove(img)
    d = np.clip((px - DEPTH_NEAR) / (DEPTH_FAR - DEPTH_NEAR), 0.0, 1.0)
    q = np.round(d * 65535.0).astype(np.uint16).reshape(-1)
    write_png_rg(os.path.join(WEB, name), w, h, (q >> 8).astype(np.uint8).tobytes(), (q & 255).astype(np.uint8).tobytes())
    print('DEPTH', name, float(px.min()), float(np.percentile(px, 50)), float(px[px < 900].max()))
    vl.material_override = None
    for ob in lights:
        ob.hide_render = False
    wn.links.new(sky.outputs[0], bg.inputs['Color'])
    bg.inputs['Strength'].default_value, cy.samples, cy.use_denoising, cy.max_bounces, vs.exposure, vs.view_transform, vs.look = old
    s.file_format = 'JPEG'; s.color_depth = '8'
    cy.use_adaptive_sampling = True; cy.pixel_filter_type = 'BLACKMAN_HARRIS'; cy.filter_width = 1.5


def render_env(scene, loc, name):
    pc = bpy.data.cameras.new('Pano'); pc.type = 'PANO'
    for holder in (pc, getattr(pc, 'cycles', None)):
        try:
            holder.panorama_type = 'EQUIRECTANGULAR'
        except Exception:
            pass
    po = bpy.data.objects.new('Pano', pc); col().objects.link(po)
    po.location = loc
    po.rotation_euler = (math.pi / 2, 0, -math.pi / 2)        # центр кадра смотрит вдоль +X
    keep = scene.camera
    scene.camera = po
    scene.render.resolution_x = 1024; scene.render.resolution_y = 512
    scene.cycles.samples = 96
    s = scene.render.image_settings
    s.file_format = 'HDR'; s.color_mode = 'RGB'
    scene.render.filepath = os.path.join(WEB, name)
    bpy.ops.render.render(write_still=True)
    s.file_format = 'JPEG'
    scene.camera = keep


def to_three(v):
    return [v[0], v[2], -v[1]]


def cam_json(o, w, h):
    bpy.context.view_layer.update()
    conv = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))       # Blender -> three.js
    mw = conv @ o.matrix_world
    c = o.data
    if c.sensor_fit == 'VERTICAL':
        vfov = 2 * math.atan(c.sensor_height / (2 * c.lens))
    else:
        hfov = 2 * math.atan(c.sensor_width / (2 * c.lens))
        vfov = 2 * math.atan(math.tan(hfov / 2) * h / w)
    return dict(matrix=[mw[r][cc] for cc in range(4) for r in range(4)], vfov=math.degrees(vfov), aspect=w / h)


SIZES = dict(wide=(2560, 1440), tall=(1080, 1920))


def run(room):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    random.seed(11)
    scene = bpy.context.scene
    M.clear(); make_materials()
    spots, cams = BUILD[room]()
    wn, bg, sky = setup_world(scene)
    setup_render(scene)
    for key, cfg in cams.items():
        o = make_cam('Cam_' + key, cfg['pos'], cfg['target'], cfg['lens'], vertical=(key == 'tall'))
        scene.camera = o
        bpy.context.view_layer.update()
        W, H = SIZES[key]
        base = 'room_%s%s' % (room, '_tall' if key == 'tall' else '')
        if MODE == 'preview':
            render_to(scene, os.path.join(OUT, base + '_preview.jpg'), W // 4, H // 4, 48)
            continue
        render_to(scene, os.path.join(WEB, base + '.jpg'), W, H, 200 if key == 'wide' else 180)
        render_depth(scene, wn, bg, sky, W // 2, H // 2, base + '_depth.png')
        json.dump(dict(
            image=base + '.jpg', depth=base + '_depth.png', env='room_%s_env.hdr' % room, width=W, height=H,
            camera=cam_json(o, W, H), depthRange=[DEPTH_NEAR, DEPTH_FAR],
            wall=dict(pos=to_three((0, 0, 0)), normal=to_three((0, -1, 0)), right=to_three((1, 0, 0))),
            spots=spots, room=dict(w=RW, d=RD, h=RH),
            sunDir=to_three(SUN_DIR), exposure=scene.view_settings.exposure,
        ), open(os.path.join(WEB, base + '.json'), 'w'), indent=1)
    if MODE == 'final':
        render_env(scene, (0.0, -1.7, 1.4), 'room_%s_env.hdr' % room)


for r in ROOMS:
    run(r)
    print('ROOM DONE', r)
print('DONE', MODE, ROOMS)
