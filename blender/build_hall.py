"""Цех KSM для экрана «Насквозь»: строит зал, стеллажи и стол резки и рендерит фон.

Запуск:
  Blender -b -P blender/build_hall.py -- preview        # быстрый пробный кадр
  Blender -b -P blender/build_hall.py -- final          # кадр 2560x1440, глубина, панорама, scene.json

Стекло на стеллажах в кадр не попадает: его рисует браузер по данным склада.
"""
import bpy, bmesh, sys, os, json, math, random, zlib, struct
from mathutils import Vector, Matrix, Euler

ARGS = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
MODE = ARGS[0] if ARGS else 'preview'
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'out')
WEB = os.path.join(os.path.dirname(HERE), 'web', 'assets')
os.makedirs(OUT, exist_ok=True)
os.makedirs(WEB, exist_ok=True)

# ---------------------------------------------------------------- раскладка (метры, Z вверх)
HALL = dict(x0=-13.0, x1=13.0, y0=-11.0, y1=38.0, h=9.6)
LEAN = 0.105
RACKS = [
    dict(id='A', x=-5.7, y=2.4, rot=math.radians(10)),
    dict(id='B', x=-3.3, y=5.1, rot=math.radians(10)),
    dict(id='C', x=-0.9, y=7.8, rot=math.radians(10)),
    dict(id='D', x=1.5, y=10.5, rot=math.radians(10)),
    dict(id='E', x=3.9, y=13.2, rot=math.radians(10)),
]
TABLE = dict(x=-1.1, y=-2.1, top=0.92, w=3.7, d=2.7, rot=0.0)
CAM = dict(pos=(0.1, -8.6, 3.35), target=(-0.75, 4.6, 0.7), lens=27.0)
SUN_DIR = Vector((0.70, -0.43, -0.57)).normalized()     # куда летит свет
DEPTH_NEAR, DEPTH_FAR = 0.5, 80.0

random.seed(7)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
col = scene.collection


# ---------------------------------------------------------------- материалы
def principled(name, color, rough=0.5, metal=0.0, **extra):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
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


def concrete():
    m = principled('Concrete', (0.56, 0.56, 0.545), rough=0.2)
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    co = nt.nodes.new('ShaderNodeTexCoord')
    big = nt.nodes.new('ShaderNodeTexNoise'); big.inputs['Scale'].default_value = 0.22; big.inputs['Detail'].default_value = 6
    fine = nt.nodes.new('ShaderNodeTexNoise'); fine.inputs['Scale'].default_value = 9.0; fine.inputs['Detail'].default_value = 8
    nt.links.new(co.outputs['Object'], big.inputs['Vector'])
    nt.links.new(co.outputs['Object'], fine.inputs['Vector'])
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.3; ramp.color_ramp.elements[0].color = (0.47, 0.47, 0.455, 1)
    ramp.color_ramp.elements[1].position = 0.75; ramp.color_ramp.elements[1].color = (0.63, 0.63, 0.615, 1)
    nt.links.new(big.outputs['Fac'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], b.inputs['Base Color'])
    rr = nt.nodes.new('ShaderNodeMapRange')
    rr.inputs['To Min'].default_value = 0.06; rr.inputs['To Max'].default_value = 0.24
    nt.links.new(big.outputs['Fac'], rr.inputs['Value'])
    nt.links.new(rr.outputs['Result'], b.inputs['Roughness'])
    bump = nt.nodes.new('ShaderNodeBump'); bump.inputs['Strength'].default_value = 0.06; bump.inputs['Distance'].default_value = 0.01
    nt.links.new(fine.outputs['Fac'], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], b.inputs['Normal'])
    return m


def sheet_glass(name, tint):
    """Настоящее стекло для листов на дальней стойке; тени пропускает."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    g = nt.nodes.new('ShaderNodeBsdfGlass'); g.inputs['Color'].default_value = (*tint, 1); g.inputs['Roughness'].default_value = 0.0; g.inputs['IOR'].default_value = 1.52
    t = nt.nodes.new('ShaderNodeBsdfTransparent'); t.inputs['Color'].default_value = (*[0.5 + 0.5 * c for c in tint], 1)
    lp = nt.nodes.new('ShaderNodeLightPath')
    mix = nt.nodes.new('ShaderNodeMixShader')
    o = nt.nodes.new('ShaderNodeOutputMaterial')
    nt.links.new(lp.outputs['Is Shadow Ray'], mix.inputs[0])
    nt.links.new(g.outputs[0], mix.inputs[1]); nt.links.new(t.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], o.inputs['Surface'])
    return m


M = dict(
    concrete=concrete(),
    white=principled('WhitePaint', (0.86, 0.87, 0.87), rough=0.55),
    wall=principled('Wall', (0.82, 0.83, 0.83), rough=0.7),
    roof=principled('Roof', (0.74, 0.75, 0.76), rough=0.6),
    steel=principled('RackSteel', (0.60, 0.63, 0.67), rough=0.38, metal=0.85),
    dark=principled('DarkSteel', (0.09, 0.095, 0.10), rough=0.42, metal=0.6),
    alu=principled('Aluminium', (0.78, 0.79, 0.80), rough=0.28, metal=1.0),
    rubber=principled('Rubber', (0.02, 0.02, 0.022), rough=0.85),
    wood=principled('Wood', (0.52, 0.36, 0.20), rough=0.62),
    felt=principled('Felt', (0.028, 0.03, 0.034), rough=0.95),
    yellow=principled('LineYellow', (0.92, 0.66, 0.05), rough=0.55),
    orange=principled('Orange', (0.95, 0.33, 0.06), rough=0.4),
    red=principled('Red', (0.62, 0.05, 0.04), rough=0.35),
    card=principled('Cardboard', (0.56, 0.42, 0.27), rough=0.8),
    joint=principled('Joint', (0.2, 0.2, 0.2), rough=0.8),
    grass=principled('Grass', (0.12, 0.22, 0.07), rough=0.9),
    leaf=None,
    trunk=principled('Trunk', (0.30, 0.24, 0.18), rough=0.9),
    black=principled('Black', (0.01, 0.01, 0.01), rough=0.5),
    lamp=emission('Lamp', (1.0, 0.97, 0.92), 14.0),
    screen=emission('Screen', (0.35, 0.75, 1.0), 2.5),
    glass_clear=sheet_glass('SheetClear', (0.86, 0.97, 0.93)),
    glass_grey=sheet_glass('SheetGrey', (0.34, 0.38, 0.42)),
    glass_bronze=sheet_glass('SheetBronze', (0.62, 0.42, 0.22)),
)


def leaves():
    m = principled('Leaf', (0.16, 0.36, 0.09), rough=0.7)
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    co = nt.nodes.new('ShaderNodeTexCoord')
    nz = nt.nodes.new('ShaderNodeTexNoise'); nz.inputs['Scale'].default_value = 2.6; nz.inputs['Detail'].default_value = 10
    nt.links.new(co.outputs['Object'], nz.inputs['Vector'])
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.3; ramp.color_ramp.elements[0].color = (0.10, 0.24, 0.07, 1)
    ramp.color_ramp.elements[1].position = 0.7; ramp.color_ramp.elements[1].color = (0.44, 0.66, 0.24, 1)
    nt.links.new(nz.outputs['Fac'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], b.inputs['Base Color'])
    bump = nt.nodes.new('ShaderNodeBump'); bump.inputs['Strength'].default_value = 0.9; bump.inputs['Distance'].default_value = 0.4
    nt.links.new(nz.outputs['Fac'], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], b.inputs['Normal'])
    return m


M['leaf'] = leaves()


# ---------------------------------------------------------------- геометрия
def box(name, size, loc, mat, rot=(0, 0, 0), bevel=0.0, parent=None):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Diagonal((size[0], size[1], size[2], 1.0)))
    bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    ob.rotation_euler = rot
    me.materials.append(mat)
    col.objects.link(ob)
    if bevel > 0:
        mod = ob.modifiers.new('Bevel', 'BEVEL')
        mod.width = bevel; mod.segments = 2; mod.limit_method = 'ANGLE'
    if parent is not None:
        ob.parent = parent
    return ob


def empty(name, loc, rot_z=0.0, parent=None):
    e = bpy.data.objects.new(name, None)
    e.location = loc
    e.rotation_euler = (0, 0, rot_z)
    col.objects.link(e)
    if parent is not None:
        e.parent = parent
    return e


def text(name, body, size, loc, rot, mat, parent=None):
    cu = bpy.data.curves.new(name, 'FONT')
    cu.body = body; cu.size = size; cu.align_x = 'CENTER'; cu.align_y = 'CENTER'; cu.extrude = 0.004
    ob = bpy.data.objects.new(name, cu)
    ob.location = loc; ob.rotation_euler = rot
    cu.materials.append(mat)
    col.objects.link(ob)
    if parent is not None:
        ob.parent = parent
    return ob


def hall():
    x0, x1, y0, y1, h = HALL['x0'], HALL['x1'], HALL['y0'], HALL['y1'], HALL['h']
    w, l = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    box('Floor', (w + 0.6, l + 0.6, 0.3), (cx, cy, -0.15), M['concrete'])
    for i in range(1, int(w // 6) + 1):          # деформационные швы
        box('JointY', (0.012, l, 0.002), (x0 + i * 6.0 - 1.0, cy, 0.0005), M['joint'])
    for j in range(1, int(l // 6) + 1):
        box('JointX', (w, 0.012, 0.002), (cx, y0 + j * 6.0 - 1.0, 0.0005), M['joint'])
    box('Roof', (w + 0.6, l + 0.6, 0.25), (cx, cy, h + 0.125), M['roof'])
    box('WallFront', (w, 0.3, h), (cx, y0 - 0.15, h / 2), M['wall'])
    # правая стена: глухая, с лентой окон наверху
    box('WallR_low', (0.3, l, 5.2), (x1 + 0.15, cy, 2.6), M['wall'])
    box('WallR_top', (0.3, l, h - 7.4), (x1 + 0.15, cy, 7.4 + (h - 7.4) / 2), M['wall'])
    for k in range(int(l // 3) + 1):
        box('WallR_post', (0.3, 0.16, 2.2), (x1 + 0.15, y0 + k * 3.0, 6.3), M['white'])
    # левая и задняя стены: цоколь, остекление от 1.0 до 7.6 м, фриз
    sill, top = 1.0, 7.6
    box('WallL_sill', (0.3, l, sill), (x0 - 0.15, cy, sill / 2), M['wall'])
    box('WallL_top', (0.3, l, h - top), (x0 - 0.15, cy, top + (h - top) / 2), M['wall'])
    box('WallB_sill', (w, 0.3, sill), (cx, y1 + 0.15, sill / 2), M['wall'])
    box('WallB_top', (w, 0.3, h - top), (cx, y1 + 0.15, top + (h - top) / 2), M['wall'])
    n = int(l // 1.5)
    for k in range(n + 1):
        big = k % 4 == 0
        box('MullL_v', (0.16 if big else 0.07, 0.14 if big else 0.06, top - sill), (x0 - 0.02, y0 + k * (l / n), (sill + top) / 2), M['white'])
    n = int(w // 1.5)
    for k in range(n + 1):
        big = k % 4 == 0
        box('MullB_v', (0.14 if big else 0.06, 0.16 if big else 0.07, top - sill), (x0 + k * (w / n), y1 + 0.02, (sill + top) / 2), M['white'])
    for z in (sill + 1.65, sill + 3.3, sill + 4.95):
        box('MullL_h', (0.07, l, 0.07), (x0 - 0.02, cy, z), M['white'])
        box('MullB_h', (w, 0.07, 0.07), (cx, y1 + 0.02, z), M['white'])
    # колонны и фермы через 6 м
    ys = [y0 + 1.0 + 6.0 * k for k in range(int(l // 6) + 1)]
    for y in ys:
        for x in (x0 + 0.35, x1 - 0.35):
            box('Column', (0.34, 0.34, h), (x, y, h / 2), M['white'], bevel=0.01)
        box('TrussBottom', (w - 0.7, 0.2, 0.2), (cx, y, h - 1.5), M['white'])
        box('TrussTop', (w - 0.7, 0.2, 0.2), (cx, y, h - 0.25), M['white'])
        m = 10
        for k in range(m + 1):
            x = x0 + 0.6 + k * (w - 1.2) / m
            box('TrussPost', (0.1, 0.1, 1.05), (x, y, h - 0.875), M['white'])
            if k < m:
                d = (w - 1.2) / m
                ang = math.atan2(1.05, d) * (1 if k % 2 == 0 else -1)
                box('TrussDiag', (math.hypot(d, 1.05), 0.08, 0.08), (x + d / 2, y, h - 0.875), M['white'], rot=(0, -ang, 0))
    for x in [x0 + 2.0 + 2.2 * k for k in range(int((w - 4) // 2.2) + 1)]:
        box('Purlin', (0.1, l, 0.14), (x, cy, h - 0.07), M['white'])
    # светильники
    for y in [y0 + 4.0 + 6.0 * k for k in range(int(l // 6))]:
        for x in (-9.0, -4.5, 0.0, 4.5, 9.0):
            box('LampBody', (0.22, 1.5, 0.06), (x, y, h - 1.72), M['white'])
            box('Lamp', (0.16, 1.44, 0.02), (x, y, h - 1.76), M['lamp'])
    # улица
    box('Ground', (400, 400, 0.2), (0, 0, -0.45), M['grass'])
    from mathutils import noise
    for _ in range(70):
        side = random.random()
        if side < 0.6:
            px, py = x0 - random.uniform(8, 34), random.uniform(y0 - 5, y1 + 14)
        else:
            px, py = random.uniform(x0 - 14, x1 + 10), y1 + random.uniform(8, 34)
        hgt = random.uniform(7.0, 13.0); r = random.uniform(2.4, 4.2)
        box('Trunk', (0.4, 0.4, hgt * 0.55), (px, py, hgt * 0.27), M['trunk'])
        for c in range(random.randint(3, 5)):
            me = bpy.data.meshes.new('Crown'); bm = bmesh.new()
            bmesh.ops.create_icosphere(bm, subdivisions=4, radius=r * random.uniform(0.55, 0.9))
            seed = Vector((random.uniform(0, 50), random.uniform(0, 50), random.uniform(0, 50)))
            for v in bm.verts:
                v.co *= 1.0 + 0.28 * noise.noise(v.co * 0.55 + seed) + 0.1 * noise.noise(v.co * 1.7 + seed)
            for f in bm.faces:
                f.smooth = True
            bm.to_mesh(me); bm.free()
            ob = bpy.data.objects.new('Crown', me)
            ob.location = (px + random.uniform(-r, r) * 0.55, py + random.uniform(-r, r) * 0.55, hgt * 0.55 + random.uniform(0.2, 1.0) * r)
            ob.scale = (1, 1, random.uniform(0.8, 1.1))
            me.materials.append(M['leaf']); col.objects.link(ob)


def rack(cfg):
    g = empty('Rack_' + cfg['id'], (cfg['x'], cfg['y'], 0), cfg['rot'])
    S, P = M['steel'], g
    for sy in (-0.66, 0.66):
        box('RackBase', (2.5, 0.08, 0.08), (0, sy, 0.12), S, bevel=0.006, parent=P)
    for sx in (-1.14, 1.14):
        box('RackCross', (0.08, 1.4, 0.08), (sx, 0, 0.08), S, bevel=0.006, parent=P)
        box('RackPost', (0.06, 0.06, 1.66), (sx, 0, 0.99), S, bevel=0.005, parent=P)
        for sy in (-1, 1):
            box('RackBrace', (0.05, 0.05, 1.7), (sx, sy * 0.3, 0.94), S, rot=(sy * 0.36, 0, 0), bevel=0.005, parent=P)
    box('RackSpine', (2.34, 0.06, 0.06), (0, 0, 1.8), S, bevel=0.005, parent=P)
    box('RackRail', (2.34, 0.05, 0.05), (0, 0, 1.12), S, bevel=0.005, parent=P)
    for sy in (-0.39, 0.39):
        box('RackPad', (2.34, 0.58, 0.04), (0, sy, 0.185), M['rubber'], bevel=0.004, parent=P)
        for k in range(5):                                  # деревянные бруски под стеклом
            box('RackSlat', (0.09, 0.56, 0.02), (-0.95 + k * 0.475, sy, 0.215), M['wood'], bevel=0.003, parent=P)
    for sx in (-1.14, 1.14):
        for sy in (-0.66, 0.66):
            box('RackFoot', (0.14, 0.14, 0.08), (sx, sy, 0.04), M['rubber'], bevel=0.01, parent=P)
    # табличка с буквой, лицом к камере
    box('SignPlate', (0.46, 0.012, 0.46), (-1.14, -0.04, 2.1), M['white'], bevel=0.004, parent=P)
    box('SignStem', (0.03, 0.03, 0.14), (-1.14, 0, 1.87), S, parent=P)
    text('SignText', cfg['id'], 0.36, (-1.14, -0.052, 2.1), (math.pi / 2, 0, 0), M['black'], parent=P)
    # невидимая в кадре «стопка», которая даёт мягкую тень там, где стоит стекло
    for sy in (-1, 1):
        pr = box('ShadowProxy', (2.1, 0.3, 0.95), (0, sy * 0.33, 0.72), M['glass_grey'], rot=(sy * LEAN, 0, 0), parent=P)
        pr.visible_camera = False
        pr.visible_glossy = False
        pr.visible_diffuse = False
        pr.visible_transmission = False


def table():
    t = TABLE
    g = empty('Table', (t['x'], t['y'], 0), t['rot'])
    top = t['top']
    for sx in (-1, 1):
        for sy in (-1, 1):
            box('TableLeg', (0.1, 0.1, top - 0.14), (sx * (t['w'] / 2 - 0.12), sy * (t['d'] / 2 - 0.12), (top - 0.14) / 2), M['dark'], bevel=0.006, parent=g)
            box('TableFoot', (0.16, 0.16, 0.03), (sx * (t['w'] / 2 - 0.12), sy * (t['d'] / 2 - 0.12), 0.015), M['rubber'], parent=g)
    box('TableFrame', (t['w'], t['d'], 0.12), (0, 0, top - 0.09), M['dark'], bevel=0.008, parent=g)
    box('TableFelt', (t['w'] - 0.1, t['d'] - 0.1, 0.03), (0, 0, top - 0.015), M['felt'], bevel=0.004, parent=g)
    for sy in (-1, 1):
        box('TableRail', (t['w'] + 0.1, 0.07, 0.07), (0, sy * (t['d'] / 2 + 0.02), top + 0.05), M['alu'], bevel=0.006, parent=g)
        box('BridgeLeg', (0.14, 0.12, 0.3), (t['w'] / 2 - 0.18, sy * (t['d'] / 2 + 0.02), top + 0.22), M['dark'], bevel=0.008, parent=g)
    box('Bridge', (0.16, t['d'] + 0.32, 0.16), (t['w'] / 2 - 0.18, 0, top + 0.42), M['alu'], bevel=0.01, parent=g)
    box('Head', (0.22, 0.2, 0.3), (t['w'] / 2 - 0.34, 0.5, top + 0.3), M['dark'], bevel=0.01, parent=g)
    box('HeadStripe', (0.225, 0.205, 0.05), (t['w'] / 2 - 0.34, 0.5, top + 0.36), M['orange'], parent=g)
    box('Console', (0.36, 0.34, 1.05), (t['w'] / 2 + 0.75, -0.9, 0.525), M['dark'], bevel=0.01, parent=g)
    box('ConsoleScreen', (0.3, 0.02, 0.2), (t['w'] / 2 + 0.75, -1.07, 1.2), M['screen'], rot=(math.radians(-25), 0, 0), parent=g)


def dressing():
    # стойка с новыми листами 3210x2250 у левой стены
    g = empty('SheetRack', (-10.6, 14.5, 0), math.radians(90))
    box('SheetBase', (7.2, 1.0, 0.1), (0, 0, 0.05), M['steel'], bevel=0.006, parent=g)
    for sx in (-3.4, 0, 3.4):
        box('SheetPost', (0.08, 0.08, 2.7), (sx, 0.42, 1.4), M['steel'], rot=(0.1, 0, 0), bevel=0.005, parent=g)
    box('SheetTop', (7.2, 0.06, 0.06), (0, 0.55, 2.55), M['steel'], parent=g)
    mats = ['glass_clear', 'glass_clear', 'glass_grey', 'glass_clear', 'glass_bronze', 'glass_clear']
    for i, mk in enumerate(mats):
        sx = -1.75 if i < 3 else 1.75
        y = 0.18 - (i % 3) * 0.07
        p = empty('SheetPivot', (sx, y, 0.1), 0, parent=g); p.rotation_euler = (0.1, 0, 0)
        box('Sheet', (3.21, 0.016, 2.25), (0, 0, 1.125), M[mk], parent=p)
    # разметка проходов
    def line_rect(xa, ya, xb, yb):
        for (sx, sy, px, py) in ((xb - xa, 0.08, (xa + xb) / 2, ya), (xb - xa, 0.08, (xa + xb) / 2, yb), (0.08, yb - ya, xa, (ya + yb) / 2), (0.08, yb - ya, xb, (ya + yb) / 2)):
            box('Line', (sx, sy, 0.002), (px, py, 0.0012), M['yellow'])
    line_rect(TABLE['x'] - 2.6, TABLE['y'] - 2.2, TABLE['x'] + 3.2, TABLE['y'] + 2.2)
    box('LineAisle', (0.1, 34.0, 0.002), (8.2, 9.0, 0.0012), M['yellow'])
    # поддоны с коробками у правой стены
    for (px, py, n) in ((10.6, 3.0, 3), (10.6, 7.4, 2), (10.4, 20.0, 3)):
        for k in range(5):
            box('PalletSlat', (1.2, 0.1, 0.022), (px, py - 0.4 + k * 0.2, 0.133), M['wood'])
        for sx in (-0.5, 0, 0.5):
            box('PalletBlock', (0.1, 0.8, 0.1), (px + sx, py, 0.06), M['wood'])
        for k in range(n):
            box('Carton', (1.05, 0.72, 0.38), (px, py, 0.335 + k * 0.385), M['card'], rot=(0, 0, random.uniform(-0.05, 0.05)), bevel=0.006)
    # огнетушитель на колонне
    box('Ext', (0.14, 0.14, 0.5), (HALL['x1'] - 0.62, HALL['y0'] + 13.0, 1.25), M['red'], bevel=0.03)


hall()
for r in RACKS:
    rack(r)
table()
dressing()

# ---------------------------------------------------------------- свет и небо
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
azim = math.atan2(-SUN_DIR.x, -SUN_DIR.y)          # положение солнца на небе
for attr, val in (('sun_elevation', elev), ('sun_rotation', azim), ('sun_disc', False), ('sun_direction', (-SUN_DIR).normalized())):
    try:
        setattr(sky, attr, val)
    except Exception:
        pass
wn.links.new(sky.outputs[0], bg.inputs['Color'])
bg.inputs['Strength'].default_value = 0.22
sun = bpy.data.lights.new('Sun', 'SUN'); sun.energy = 5.2; sun.angle = math.radians(1.6); sun.color = (1.0, 0.96, 0.9)
so = bpy.data.objects.new('Sun', sun); col.objects.link(so)
so.rotation_euler = (-SUN_DIR).to_track_quat('Z', 'Y').to_euler()

# ---------------------------------------------------------------- камера
cam = bpy.data.cameras.new('Cam'); cam.lens = CAM['lens']; cam.sensor_width = 36.0; cam.clip_start = 0.1; cam.clip_end = 400
co = bpy.data.objects.new('Cam', cam); col.objects.link(co)
co.location = CAM['pos']
co.rotation_euler = (Vector(CAM['target']) - Vector(CAM['pos'])).to_track_quat('-Z', 'Y').to_euler()
scene.camera = co

# ---------------------------------------------------------------- рендер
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
cy.use_adaptive_sampling = True; cy.adaptive_threshold = 0.02
cy.max_bounces = 8; cy.diffuse_bounces = 4; cy.glossy_bounces = 4; cy.transmission_bounces = 8; cy.transparent_max_bounces = 12
cy.caustics_reflective = False; cy.caustics_refractive = False
cy.sample_clamp_indirect = 8.0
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
vs.exposure = 0.55
bpy.context.view_layer.update()


def render_to(path, w, h, samples, fmt='JPEG'):
    scene.render.resolution_x = w; scene.render.resolution_y = h; scene.render.resolution_percentage = 100
    cy.samples = samples
    s = scene.render.image_settings
    s.file_format = fmt
    if fmt == 'JPEG':
        s.quality = 92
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


def render_depth(w, h, name='hall_depth.png'):
    import numpy as np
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
    old = (bg.inputs['Strength'].default_value, cy.samples, cy.use_denoising, cy.max_bounces, vs.exposure)
    for l in list(wn.links):
        if l.to_node == bg:
            wn.links.remove(l)
    bg.inputs['Color'].default_value = (1, 1, 1, 1); bg.inputs['Strength'].default_value = 1000.0
    cy.use_denoising = False; cy.max_bounces = 0; cy.use_adaptive_sampling = False
    cy.pixel_filter_type = 'BOX'; cy.filter_width = 0.01
    hidden = [ob for ob in scene.objects if ob.name.startswith('ShadowProxy')]
    for ob in hidden:
        ob.hide_render = True
    scene.render.resolution_x = w; scene.render.resolution_y = h
    cy.samples = 1
    s = scene.render.image_settings
    s.file_format = 'OPEN_EXR'; s.color_depth = '32'; s.color_mode = 'RGB'
    path = os.path.join(OUT, 'depth.exr')
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path)
    px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)[::-1, :, 0]      # сверху вниз
    d = np.clip((px - DEPTH_NEAR) / (DEPTH_FAR - DEPTH_NEAR), 0.0, 1.0)
    q = np.round(d * 65535.0).astype(np.uint16).reshape(-1)
    write_png_rg(os.path.join(WEB, name), w, h, (q >> 8).astype(np.uint8).tobytes(), (q & 255).astype(np.uint8).tobytes())
    print('DEPTH range', float(px.min()), float(np.percentile(px, 50)), float(px[px < 900].max()))
    vl.material_override = None
    for ob in hidden:
        ob.hide_render = False
    wn.links.new(sky.outputs[0], bg.inputs['Color'])
    bg.inputs['Strength'].default_value, cy.samples, cy.use_denoising, cy.max_bounces, vs.exposure = old
    cy.use_adaptive_sampling = True; cy.pixel_filter_type = 'BLACKMAN_HARRIS'; cy.filter_width = 1.5


def render_env():
    pc = bpy.data.cameras.new('Pano'); pc.type = 'PANO'
    for holder in (pc, getattr(pc, 'cycles', None)):
        try:
            holder.panorama_type = 'EQUIRECTANGULAR'
        except Exception:
            pass
    po = bpy.data.objects.new('Pano', pc); col.objects.link(po)
    po.location = (-1.0, 4.0, 1.7)
    po.rotation_euler = (math.pi / 2, 0, -math.pi / 2)        # центр кадра смотрит вдоль +X
    scene.camera = po
    scene.render.resolution_x = 1024; scene.render.resolution_y = 512
    cy.samples = 48
    s = scene.render.image_settings
    s.file_format = 'HDR'; s.color_mode = 'RGB'
    scene.render.filepath = os.path.join(WEB, 'hall_env.hdr')
    bpy.ops.render.render(write_still=True)
    scene.camera = co


def to_three(v):
    return [v[0], v[2], -v[1]]


def export_json(w, h):
    conv = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))       # Blender -> three.js
    mw = conv @ co.matrix_world
    hfov = 2 * math.atan(cam.sensor_width / (2 * cam.lens))
    vfov = 2 * math.atan(math.tan(hfov / 2) * h / w)
    data = dict(
        image='hall.jpg', depth='hall_depth.png', env='hall_env.hdr', width=w, height=h,
        camera=dict(matrix=[mw[r][c] for c in range(4) for r in range(4)], vfov=math.degrees(vfov), aspect=w / h),
        depthRange=[DEPTH_NEAR, DEPTH_FAR],
        lean=LEAN,
        racks=[dict(id=r['id'], pos=to_three((r['x'], r['y'], 0)), rot=r['rot']) for r in RACKS],
        table=dict(pos=to_three((TABLE['x'], TABLE['y'], 0)), top=TABLE['top'], w=TABLE['w'], d=TABLE['d'], rot=TABLE['rot']),
        sunDir=to_three(SUN_DIR),
        exposure=vs.exposure,
    )
    json.dump(data, open(os.path.join(WEB, 'scene.json'), 'w'), indent=1)


if MODE == 'preview':
    render_to(os.path.join(OUT, 'preview.jpg'), 1280, 720, 40)
elif MODE == 'final':
    W, H = 2560, 1440
    render_to(os.path.join(WEB, 'hall.jpg'), W, H, 220)
    render_depth(W, H)
    render_env()
    export_json(W, H)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'hall.blend'))
elif MODE in ('show', 'showpreview'):
    # угол-витрина: чистая стена между колоннами, на неё браузер вешает изделие
    SHOW = dict(pos=(7.0, 33.5, 1.55), target=(13.0, 35.0, 1.15), lens=28.0, wall_x=12.985, wall_y=35.2)
    box('Baseboard', (0.03, 5.5, 0.1), (12.985, 35.1, 0.05), M['dark'])
    sc = bpy.data.cameras.new('ShowCam'); sc.lens = SHOW['lens']; sc.sensor_width = 36.0; sc.clip_start = 0.1; sc.clip_end = 400
    so2 = bpy.data.objects.new('ShowCam', sc); col.objects.link(so2)
    so2.location = SHOW['pos']
    so2.rotation_euler = (Vector(SHOW['target']) - Vector(SHOW['pos'])).to_track_quat('-Z', 'Y').to_euler()
    scene.camera = so2
    bpy.context.view_layer.update()
    if MODE == 'showpreview':
        render_to(os.path.join(OUT, 'show_preview.jpg'), 1280, 720, 48)
    else:
        W, H = 2560, 1440
        render_to(os.path.join(WEB, 'show.jpg'), W, H, 220)
        render_depth(W, H, 'show_depth.png')
        conv = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))
        mw = conv @ so2.matrix_world
        hfov = 2 * math.atan(sc.sensor_width / (2 * sc.lens))
        vfov = 2 * math.atan(math.tan(hfov / 2) * H / W)
        json.dump(dict(
            image='show.jpg', depth='show_depth.png', env='hall_env.hdr', width=W, height=H,
            camera=dict(matrix=[mw[r][c] for c in range(4) for r in range(4)], vfov=math.degrees(vfov), aspect=W / H),
            depthRange=[DEPTH_NEAR, DEPTH_FAR],
            wall=dict(pos=to_three((SHOW['wall_x'], SHOW['wall_y'], 0)), normal=to_three((-1, 0, 0)), right=to_three((0, -1, 0))),
            sunDir=to_three(SUN_DIR), exposure=vs.exposure,
        ), open(os.path.join(WEB, 'show.json'), 'w'), indent=1)
print('DONE', MODE)
