"""Цех KSM для экрана «Насквозь»: зал, стеллажи, линия резки (загрузка, стол с порталом, ломка) и фон.

Запуск:
  Blender -b -P blender/build_hall.py -- preview        # быстрый пробный кадр общего плана
  Blender -b -P blender/build_hall.py -- final          # общий план 2560x1440, глубина, панорама, scene.json
  Blender -b -P blender/build_hall.py -- tablepreview   # пробные кадры стола резки (широкий и высокий)
  Blender -b -P blender/build_hall.py -- table          # кадры стола для подбора, глубина, панорама у стола, портал в gantry.glb
  Blender -b -P blender/build_hall.py -- show           # угол-витрина

Стекло на стеллажах и на столе в кадр не попадает: его рисует браузер по данным склада.
На крупных планах стола нет и портала: он живой (gantry.glb) и ездит в браузере.
"""
import bpy, bmesh, sys, os, json, math, random, zlib, struct
from mathutils import Vector, Matrix, noise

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
TABLE = dict(x=-1.1, y=-2.1, top=0.92, w=3.7, d=2.7, rot=0.0)      # стол резки (рабочее поле войлока)
SIDE = 2.6                                                          # длина столов загрузки и ломки
GAP = 0.06
RAIL_Y = TABLE['d'] / 2 + 0.1                                       # ось рельса портала от середины стола
PARK_X = -1.72                                                      # где стоит портал, пока не режет
CAM = dict(pos=(0.1, -8.6, 3.35), target=(-0.75, 4.6, 0.7), lens=27.0)
# Низкое солнце через левое остекление: полосы от импостов ложатся на пол и на стол резки.
SUN_ELEV = math.radians(23.0)
_az = Vector((0.70, -0.43)).normalized()
SUN_DIR = Vector((_az.x * math.cos(SUN_ELEV), _az.y * math.cos(SUN_ELEV), -math.sin(SUN_ELEV))).normalized()
DEPTH_NEAR, DEPTH_FAR = 0.5, 80.0

random.seed(7)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
col = scene.collection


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


def mixc(nt, fac, a, b):
    """Смешать два цвета; любое из значений может быть выходом другого узла."""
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


def stripes(nt, axis, period):
    """fract(dot(координата объекта, axis) / period) — основа для полос, зубьев и гофры."""
    co = nt.nodes.new('ShaderNodeTexCoord')
    dot = nt.nodes.new('ShaderNodeVectorMath')
    dot.operation = 'DOT_PRODUCT'
    nt.links.new(co.outputs['Object'], dot.inputs[0])
    dot.inputs[1].default_value = axis
    return math_node(nt, 'FRACT', math_node(nt, 'MULTIPLY', sock(dot, 'Value', out=True), 1.0 / period))


def bump(nt, height, strength, distance):
    b = nt.nodes.new('ShaderNodeBump')
    b.inputs['Strength'].default_value = strength
    b.inputs['Distance'].default_value = distance
    nt.links.new(height, b.inputs['Height'])
    return b.outputs['Normal']


def concrete():
    m = principled('Concrete', (0.56, 0.56, 0.545), rough=0.2)
    nt = m.node_tree
    b = bsdf(m)
    co = nt.nodes.new('ShaderNodeTexCoord')
    big = nt.nodes.new('ShaderNodeTexNoise'); big.inputs['Scale'].default_value = 0.22; big.inputs['Detail'].default_value = 6
    fine = nt.nodes.new('ShaderNodeTexNoise'); fine.inputs['Scale'].default_value = 9.0; fine.inputs['Detail'].default_value = 8
    wear = nt.nodes.new('ShaderNodeTexNoise'); wear.inputs['Scale'].default_value = 1.4; wear.inputs['Detail'].default_value = 12; wear.inputs['Roughness'].default_value = 0.7
    for t in (big, fine, wear):
        nt.links.new(co.outputs['Object'], t.inputs['Vector'])
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.3; ramp.color_ramp.elements[0].color = (0.47, 0.47, 0.455, 1)
    ramp.color_ramp.elements[1].position = 0.75; ramp.color_ramp.elements[1].color = (0.63, 0.63, 0.615, 1)
    nt.links.new(big.outputs['Fac'], ramp.inputs['Fac'])
    # потёртости: пятна темнее и матовее
    wr = nt.nodes.new('ShaderNodeValToRGB')
    wr.color_ramp.elements[0].position = 0.55; wr.color_ramp.elements[1].position = 0.8
    nt.links.new(wear.outputs['Fac'], wr.inputs['Fac'])
    scuff = math_node(nt, 'MULTIPLY', wr.outputs['Color'], 0.35)
    nt.links.new(mixc(nt, scuff, ramp.outputs['Color'], (0.36, 0.36, 0.35, 1)), b.inputs['Base Color'])
    rr = nt.nodes.new('ShaderNodeMapRange')
    rr.inputs['To Min'].default_value = 0.06; rr.inputs['To Max'].default_value = 0.24
    nt.links.new(big.outputs['Fac'], rr.inputs['Value'])
    nt.links.new(math_node(nt, 'ADD', rr.outputs['Result'], math_node(nt, 'MULTIPLY', wr.outputs['Color'], 0.3)), b.inputs['Roughness'])
    nt.links.new(bump(nt, fine.outputs['Fac'], 0.06, 0.01), b.inputs['Normal'])
    return m


def felt():
    """Войлок стола резки: волокна, светлая стеклянная пыль вдоль подачи, отверстия воздушной подушки через 10 см."""
    m = principled('Felt', (0.06, 0.066, 0.066), rough=0.9, **{'Sheen Weight': 0.6, 'Sheen Roughness': 0.35})
    nt = m.node_tree
    b = bsdf(m)
    co = nt.nodes.new('ShaderNodeTexCoord')
    fib = nt.nodes.new('ShaderNodeTexNoise'); fib.inputs['Scale'].default_value = 380.0; fib.inputs['Detail'].default_value = 3
    nt.links.new(co.outputs['Object'], fib.inputs['Vector'])
    mp = nt.nodes.new('ShaderNodeMapping'); mp.inputs['Scale'].default_value = (0.7, 2.2, 1.0)
    nt.links.new(co.outputs['Object'], mp.inputs['Vector'])
    dust = nt.nodes.new('ShaderNodeTexNoise'); dust.inputs['Scale'].default_value = 2.0; dust.inputs['Detail'].default_value = 9; dust.inputs['Roughness'].default_value = 0.68
    nt.links.new(mp.outputs['Vector'], dust.inputs['Vector'])
    dr = nt.nodes.new('ShaderNodeMapRange')
    dr.inputs['From Min'].default_value = 0.5; dr.inputs['From Max'].default_value = 0.8
    nt.links.new(dust.outputs['Fac'], dr.inputs['Value'])
    # отверстия: длина (fract(xy*10) - 0.5) < 0.035
    sc = nt.nodes.new('ShaderNodeVectorMath'); sc.operation = 'SCALE'
    nt.links.new(co.outputs['Object'], sc.inputs[0]); sock(sc, 'Scale').default_value = 10.0
    fr = nt.nodes.new('ShaderNodeVectorMath'); fr.operation = 'FRACTION'
    nt.links.new(sc.outputs[0], fr.inputs[0])
    sub = nt.nodes.new('ShaderNodeVectorMath'); sub.operation = 'SUBTRACT'
    nt.links.new(fr.outputs[0], sub.inputs[0]); sub.inputs[1].default_value = (0.5, 0.5, 0.0)
    sep = nt.nodes.new('ShaderNodeSeparateXYZ'); nt.links.new(sub.outputs[0], sep.inputs[0])
    cmb = nt.nodes.new('ShaderNodeCombineXYZ')
    nt.links.new(sep.outputs['X'], cmb.inputs['X']); nt.links.new(sep.outputs['Y'], cmb.inputs['Y'])
    ln = nt.nodes.new('ShaderNodeVectorMath'); ln.operation = 'LENGTH'
    nt.links.new(cmb.outputs[0], ln.inputs[0])
    hole = math_node(nt, 'LESS_THAN', sock(ln, 'Value', out=True), 0.035)
    base = mixc(nt, fib.outputs['Fac'], (0.04, 0.046, 0.046, 1), (0.085, 0.093, 0.092, 1))
    dusty = mixc(nt, math_node(nt, 'MULTIPLY', dr.outputs['Result'], 0.3), base, (0.19, 0.195, 0.19, 1))
    nt.links.new(mixc(nt, hole, dusty, (0.006, 0.006, 0.006, 1)), b.inputs['Base Color'])
    nt.links.new(bump(nt, math_node(nt, 'SUBTRACT', fib.outputs['Fac'], math_node(nt, 'MULTIPLY', hole, 0.6)), 0.25, 0.003), b.inputs['Normal'])
    return m


def hazard():
    m = principled('Hazard', (0.95, 0.66, 0.03), rough=0.45)
    nt = m.node_tree
    on = math_node(nt, 'GREATER_THAN', stripes(nt, (1.0, 1.0, 1.0), 0.16), 0.5)
    nt.links.new(mixc(nt, on, (0.93, 0.62, 0.03, 1), (0.015, 0.015, 0.015, 1)), bsdf(m).inputs['Base Color'])
    return m


def corrugated(name, color):
    m = principled(name, color, rough=0.42, metal=0.55)
    nt = m.node_tree
    wave = math_node(nt, 'SINE', math_node(nt, 'MULTIPLY', stripes(nt, (1.0, 1.0, 0.0), 0.2), 6.2832))
    nt.links.new(bump(nt, wave, 0.7, 0.025), bsdf(m).inputs['Normal'])
    return m


def gear_rack():
    m = principled('GearRack', (0.32, 0.33, 0.35), rough=0.3, metal=1.0)
    nt = m.node_tree
    tooth = math_node(nt, 'PINGPONG', stripes(nt, (1.0, 0.0, 0.0), 0.0063), 0.5)
    nt.links.new(bump(nt, tooth, 1.0, 0.004), bsdf(m).inputs['Normal'])
    return m


def glass_mat(name, tint, camera_only=False):
    """Стекло. camera_only: окна — камера видит стекло с отражениями, весь остальной свет проходит как в открытый проём."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    g = nt.nodes.new('ShaderNodeBsdfGlass'); g.inputs['Color'].default_value = (*tint, 1); g.inputs['Roughness'].default_value = 0.0; g.inputs['IOR'].default_value = 1.52
    t = nt.nodes.new('ShaderNodeBsdfTransparent'); t.inputs['Color'].default_value = (*[0.55 + 0.45 * c for c in tint], 1)
    lp = nt.nodes.new('ShaderNodeLightPath')
    mix = nt.nodes.new('ShaderNodeMixShader')
    o = nt.nodes.new('ShaderNodeOutputMaterial')
    if camera_only:
        nt.links.new(lp.outputs['Is Camera Ray'], mix.inputs[0])
        nt.links.new(t.outputs[0], mix.inputs[1]); nt.links.new(g.outputs[0], mix.inputs[2])
    else:
        nt.links.new(lp.outputs['Is Shadow Ray'], mix.inputs[0])
        nt.links.new(g.outputs[0], mix.inputs[1]); nt.links.new(t.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], o.inputs['Surface'])
    return m


def leaves():
    m = principled('Leaf', (0.16, 0.36, 0.09), rough=0.7)
    nt = m.node_tree
    b = bsdf(m)
    co = nt.nodes.new('ShaderNodeTexCoord')
    nz = nt.nodes.new('ShaderNodeTexNoise'); nz.inputs['Scale'].default_value = 7.0; nz.inputs['Detail'].default_value = 10
    nt.links.new(co.outputs['Object'], nz.inputs['Vector'])
    big = nt.nodes.new('ShaderNodeTexNoise'); big.inputs['Scale'].default_value = 0.9; big.inputs['Detail'].default_value = 3
    nt.links.new(co.outputs['Generated'], big.inputs['Vector'])
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.35; ramp.color_ramp.elements[0].color = (0.07, 0.16, 0.05, 1)
    ramp.color_ramp.elements[1].position = 0.7; ramp.color_ramp.elements[1].color = (0.36, 0.52, 0.17, 1)
    nt.links.new(math_node(nt, 'MULTIPLY', nz.outputs['Fac'], math_node(nt, 'ADD', big.outputs['Fac'], 0.5)), ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], b.inputs['Base Color'])
    nt.links.new(bump(nt, nz.outputs['Fac'], 0.9, 0.15), b.inputs['Normal'])
    return m


M = dict(
    concrete=concrete(),
    felt=felt(),
    hazard=hazard(),
    gearrack=gear_rack(),
    corr_a=corrugated('CorrA', (0.62, 0.66, 0.70)),
    corr_b=corrugated('CorrB', (0.72, 0.72, 0.70)),
    leaf=leaves(),
    white=principled('WhitePaint', (0.86, 0.87, 0.87), rough=0.55),
    wall=principled('Wall', (0.82, 0.83, 0.83), rough=0.7),
    roof=principled('Roof', (0.74, 0.75, 0.76), rough=0.6),
    steel=principled('RackSteel', (0.60, 0.63, 0.67), rough=0.38, metal=0.85),
    dark=principled('DarkSteel', (0.09, 0.095, 0.10), rough=0.42, metal=0.6),
    alu=principled('Aluminium', (0.80, 0.81, 0.82), rough=0.24, metal=1.0),
    rail=principled('RailSteel', (0.6, 0.62, 0.64), rough=0.16, metal=1.0),
    chrome=principled('Chrome', (0.92, 0.92, 0.93), rough=0.06, metal=1.0),
    carbide=principled('Carbide', (0.72, 0.72, 0.74), rough=0.14, metal=1.0),
    machine=principled('MachineWhite', (0.80, 0.815, 0.825), rough=0.3, **{'Coat Weight': 0.3, 'Coat Roughness': 0.08}),
    graphite=principled('Graphite', (0.04, 0.045, 0.05), rough=0.36, **{'Coat Weight': 0.15}),
    lime=principled('Lime', (0.56, 0.86, 0.10), rough=0.32, **{'Coat Weight': 0.3}),
    plastic=principled('Plastic', (0.02, 0.022, 0.025), rough=0.45),
    oil=principled('Oil', (0.95, 0.56, 0.14), rough=0.04, **{'Transmission Weight': 1.0, 'IOR': 1.47}),
    led=principled('Led', (1.0, 1.0, 1.0), rough=0.3, **{'Emission Color': (1.0, 0.98, 0.94, 1.0), 'Emission Strength': 6.0}),
    rubber=principled('Rubber', (0.02, 0.02, 0.022), rough=0.85),
    wood=principled('Wood', (0.52, 0.36, 0.20), rough=0.62),
    yellow=principled('LineYellow', (0.92, 0.66, 0.05), rough=0.55),
    crane=principled('CraneYellow', (0.93, 0.6, 0.02), rough=0.42, **{'Coat Weight': 0.2}),
    red=principled('Red', (0.62, 0.05, 0.04), rough=0.35),
    card=principled('Cardboard', (0.56, 0.42, 0.27), rough=0.8),
    joint=principled('Joint', (0.2, 0.2, 0.2), rough=0.8),
    grass=principled('Grass', (0.12, 0.22, 0.07), rough=0.9),
    asphalt=principled('Asphalt', (0.085, 0.085, 0.09), rough=0.88),
    trunk=principled('Trunk', (0.24, 0.2, 0.16), rough=0.9),
    black=principled('Black', (0.01, 0.01, 0.01), rough=0.5),
    winglass=principled('DarkGlass', (0.03, 0.04, 0.05), rough=0.05, metal=0.3),
    lamp=emission('Lamp', (1.0, 0.97, 0.92), 14.0),
    screen=emission('Screen', (0.06, 0.08, 0.1), 1.2),
    screen_lime=emission('ScreenLime', (0.36, 0.62, 0.16), 1.1),
    window=glass_mat('Window', (0.93, 0.975, 0.955), camera_only=True),
    glass_clear=glass_mat('SheetClear', (0.86, 0.97, 0.93)),
    glass_grey=glass_mat('SheetGrey', (0.34, 0.38, 0.42)),
    glass_bronze=glass_mat('SheetBronze', (0.62, 0.42, 0.22)),
)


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
        # скруглённые грани ловят блики; плоские стороны остаются плоскими
        try:
            me.shade_smooth()
        except Exception:
            for p in me.polygons:
                p.use_smooth = True
        mod = ob.modifiers.new('Bevel', 'BEVEL')
        mod.width = bevel; mod.segments = 3; mod.limit_method = 'ANGLE'
        try:
            mod.harden_normals = True
        except Exception:
            pass
    if parent is not None:
        ob.parent = parent
    return ob


def cyl(name, r, h, loc, mat, axis='Z', seg=28, parent=None, r2=None, rot=None):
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
    col.objects.link(ob)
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
    box('PaneR', (0.012, l, 2.2), (x1 + 0.15, cy, 6.3), M['window'])
    # левая и задняя стены: цоколь, остекление от 1.0 до 7.6 м, фриз
    sill, top = 1.0, 7.6
    box('WallL_sill', (0.3, l, sill), (x0 - 0.15, cy, sill / 2), M['wall'])
    box('WallL_top', (0.3, l, h - top), (x0 - 0.15, cy, top + (h - top) / 2), M['wall'])
    box('WallB_sill', (w, 0.3, sill), (cx, y1 + 0.15, sill / 2), M['wall'])
    box('WallB_top', (w, 0.3, h - top), (cx, y1 + 0.15, top + (h - top) / 2), M['wall'])
    box('PaneL', (0.012, l, top - sill), (x0 - 0.07, cy, (sill + top) / 2), M['window'])
    box('PaneB', (w, 0.012, top - sill), (cx, y1 + 0.07, (sill + top) / 2), M['window'])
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
            box('ColumnGuard', (0.4, 0.4, 0.9), (x, y, 0.45), M['hazard'], bevel=0.01)
            box('Corbel', (0.5, 0.4, 0.3), (x + (0.2 if x < 0 else -0.2), y, 6.6), M['white'], bevel=0.01)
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
            for sy in (-0.6, 0.6):
                box('LampWire', (0.006, 0.006, 1.66), (x, y + sy, h - 0.86), M['dark'])
    # вентиляция и кабельный лоток
    cyl('Duct', 0.36, l - 1.0, (8.3, cy, h - 1.25), M['alu'], axis='Y', seg=40)
    for k in range(int(l // 3)):
        cyl('DuctRing', 0.375, 0.05, (8.3, y0 + 1.0 + k * 3.0, h - 1.25), M['alu'], axis='Y', seg=40)
        box('DuctHanger', (0.02, 0.02, 0.9), (8.3, y0 + 1.0 + k * 3.0, h - 0.5), M['dark'])
    box('CableTray', (0.32, l - 1.0, 0.07), (x0 + 0.75, cy, 6.1), M['steel'], bevel=0.004)


def outside():
    x0, x1, y0, y1 = HALL['x0'], HALL['x1'], HALL['y0'], HALL['y1']
    w, l = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    box('Ground', (400, 400, 0.2), (0, 0, -0.45), M['grass'])
    box('Apron', (w + 30, l + 26, 0.06), (cx, cy + 3, -0.33), M['asphalt'])
    # соседние корпуса промзоны
    for (bx, by, sx, sy, sh, mk) in ((-12, 80, 74, 26, 12.0, 'corr_a'), (-60, 16, 26, 64, 9.0, 'corr_b'), (42, 72, 34, 30, 15.0, 'corr_b'), (-48, 70, 22, 20, 7.0, 'corr_a')):
        box('Neighbour', (sx, sy, sh), (bx, by, sh / 2 - 0.3), M[mk])
        box('NeighbourRoof', (sx + 0.5, sy + 0.5, 0.4), (bx, by, sh - 0.1), M['graphite'])
        fy = by - sy / 2 - 0.05
        box('NeighbourBand', (sx * 0.86, 0.1, 1.3), (bx, fy, sh * 0.62), M['winglass'])
        fx = bx + sx / 2 + 0.05
        box('NeighbourBandX', (0.1, sy * 0.86, 1.3), (fx, by, sh * 0.62), M['winglass'])
        box('NeighbourGate', (5.0, 0.12, 4.6), (bx - sx * 0.25, fy, 2.0), M['steel'])
    # забор и фонари
    for k in range(70):
        box('FencePost', (0.06, 0.06, 2.2), (-40 + k * 1.2, 52.0, 0.8), M['dark'])
    box('FenceRail', (84, 0.05, 0.05), (1.5, 52.0, 1.85), M['dark'])
    box('FenceRailLow', (84, 0.05, 0.05), (1.5, 52.0, 0.2), M['dark'])
    for (px, py) in ((-22, 44), (-4, 46), (16, 45), (-26, 6), (-26, 26)):
        cyl('Pole', 0.09, 9.0, (px, py, 4.2), M['steel'], r2=0.06)
        box('PoleArm', (1.4, 0.08, 0.08), (px + 0.6, py, 8.6), M['steel'])
        box('PoleLamp', (0.6, 0.3, 0.12), (px + 1.2, py, 8.55), M['graphite'], bevel=0.02)
    # деревья: крона из многих комков листвы, общий меш
    me = bpy.data.meshes.new('Clump')
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)
    for v in bm.verts:
        v.co *= 1.0 + 0.32 * noise.noise(v.co * 2.0) + 0.14 * noise.noise(v.co * 5.0 + Vector((3, 1, 2)))
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(me); bm.free()
    me.materials.append(M['leaf'])
    spots = []
    for _ in range(14):
        spots.append((random.uniform(-40, -19), random.uniform(-4, 46)))
    for _ in range(12):
        spots.append((random.uniform(-38, 30), random.uniform(55, 64)))
    for (px, py) in spots:
        hgt = random.uniform(8.0, 13.0); r = random.uniform(2.6, 4.0)
        cyl('Trunk', 0.24, hgt * 0.62, (px, py, hgt * 0.31 - 0.3), M['trunk'], r2=0.1, seg=12)
        cz = hgt * 0.64
        for _ in range(70):
            while True:
                d = Vector((random.uniform(-1, 1), random.uniform(-1, 1), random.uniform(-1, 1)))
                if d.length <= 1.0:
                    break
            ob = bpy.data.objects.new('Clump', me)
            ob.location = (px + d.x * r * 0.85, py + d.y * r * 0.85, cz + d.z * r * 0.72)
            s = random.uniform(0.5, 1.0) * r * 0.27
            ob.scale = (s, s, s * 0.85)
            ob.rotation_euler = (random.random() * 6.3, random.random() * 6.3, random.random() * 6.3)
            col.objects.link(ob)


def rack(cfg):
    g = empty('Rack_' + cfg['id'], (cfg['x'], cfg['y'], 0), cfg['rot'])
    S, P = M['steel'], g
    for sy in (-0.66, 0.66):
        box('RackBase', (2.5, 0.08, 0.08), (0, sy, 0.12), S, bevel=0.006, parent=P)
    for sx in (-1.14, 1.14):
        box('RackCross', (0.08, 1.4, 0.08), (sx, 0, 0.08), S, bevel=0.006, parent=P)
        box('RackPost', (0.06, 0.06, 1.66), (sx, 0, 0.99), S, bevel=0.005, parent=P)
        box('RackSleeve', (0.07, 0.07, 0.5), (sx, 0, 1.45), M['rubber'], bevel=0.008, parent=P)
        for sy in (-1, 1):
            box('RackBrace', (0.05, 0.05, 1.7), (sx, sy * 0.3, 0.94), S, rot=(sy * 0.36, 0, 0), bevel=0.005, parent=P)
    box('RackSpine', (2.34, 0.06, 0.06), (0, 0, 1.8), S, bevel=0.005, parent=P)
    box('RackRail', (2.34, 0.05, 0.05), (0, 0, 1.12), S, bevel=0.005, parent=P)
    box('RackSpinePad', (2.3, 0.08, 0.02), (0, 0, 1.84), M['rubber'], bevel=0.004, parent=P)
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


def felt_table(name, cx, length, depth, top, parent, legs=3):
    g = empty(name, (cx, 0, 0), 0, parent=parent)
    box('Felt', (length, depth, 0.014), (0, 0, top - 0.007), M['felt'], parent=g)
    box('Frame', (length + 0.08, depth + 0.08, 0.13), (0, 0, top - 0.079), M['graphite'], bevel=0.008, parent=g)
    for sy in (-1, 1):            # алюминиевый кант вровень с войлоком
        box('Trim', (length + 0.08, 0.04, 0.016), (0, sy * (depth / 2 + 0.02), top - 0.008), M['alu'], bevel=0.003, parent=g)
    for sx in (-1, 1):
        box('TrimX', (0.04, depth, 0.016), (sx * (length / 2 + 0.02), 0, top - 0.008), M['alu'], bevel=0.003, parent=g)
    box('Skirt', (length + 0.04, depth + 0.04, 0.3), (0, 0, top - 0.3), M['machine'], bevel=0.01, parent=g)
    box('SkirtStripe', (length + 0.044, depth + 0.044, 0.024), (0, 0, top - 0.205), M['lime'], parent=g)
    for sy in (-1, 1):
        for k in range(int(length // 0.5)):
            box('Vent', (0.22, 0.006, 0.012), (-length / 2 + 0.35 + k * 0.5, sy * (depth / 2 + 0.023), top - 0.33), M['graphite'], parent=g)
    xs = [(-length / 2 + 0.2) + k * (length - 0.4) / (legs - 1) for k in range(legs)]
    for x in xs:
        for sy in (-1, 1):
            box('Leg', (0.09, 0.09, top - 0.48), (x, sy * (depth / 2 - 0.15), (top - 0.48) / 2 + 0.03), M['graphite'], bevel=0.005, parent=g)
            cyl('Foot', 0.05, 0.03, (x, sy * (depth / 2 - 0.15), 0.015), M['rubber'], parent=g)
    box('Blower', (0.6, 0.45, 0.36), (length / 2 - 0.6, 0, 0.3), M['graphite'], bevel=0.01, parent=g)
    cyl('BlowerFan', 0.13, 0.02, (length / 2 - 0.6, -0.235, 0.3), M['alu'], axis='Y', parent=g)
    return g


def cutting_line():
    t = TABLE
    line = empty('Line', (t['x'], t['y'], 0))
    felt_table('CutTable', 0.0, t['w'], t['d'], t['top'], line, legs=3)
    off = t['w'] / 2 + GAP + SIDE / 2
    felt_table('BreakTable', -off, SIDE, t['d'], t['top'], line, legs=2)
    felt_table('LoadTable', off, SIDE, t['d'], t['top'], line, legs=2)
    ry, top = RAIL_Y, t['top']
    for sy in (-1, 1):
        box('RailBeam', (t['w'] + 0.3, 0.1, 0.1), (0, sy * ry, top - 0.02), M['alu'], bevel=0.006, parent=line)
        box('RailGuide', (t['w'] + 0.3, 0.03, 0.022), (0, sy * ry, top + 0.041), M['rail'], bevel=0.002, parent=line)
        box('GearRack', (t['w'] + 0.3, 0.012, 0.03), (0, sy * (ry + 0.056), top + 0.005), M['gearrack'], parent=line)
        for x in (-1.75, 0.0, 1.75):
            box('RailBracket', (0.08, 0.12, 0.12), (x, sy * (ry - 0.03), top - 0.13), M['graphite'], bevel=0.004, parent=line)
        for sx in (-1, 1):
            box('RailStop', (0.04, 0.08, 0.07), (sx * (t['w'] / 2 + 0.13), sy * ry, top + 0.065), M['rubber'], bevel=0.006, parent=line)
    for dx in (-0.45, 0.45):       # ломочные шины на столе ломки
        box('BreakBar', (0.025, t['d'] - 0.06, 0.004), (-off + dx, 0, top - 0.0015), M['alu'], parent=line)


def gantry():
    """Портал резки. Отдельной иерархией: GANTRY (ездит по X) -> HEAD (по балке, Y) -> TOOL (колесо, вверх-вниз и поворот)."""
    t = TABLE
    root = empty('GANTRY', (t['x'] + PARK_X, t['y'], t['top']))
    ry = RAIL_Y
    for sy in (-1, 1):
        y = sy * ry
        box('CarLow', (0.30, 0.13, 0.09), (0, y, 0.097), M['graphite'], bevel=0.008, parent=root)
        box('CarBody', (0.34, 0.17, 0.34), (0, y, 0.31), M['machine'], bevel=0.02, parent=root)
        box('CarStripe', (0.343, 0.173, 0.03), (0, y, 0.42), M['lime'], bevel=0.004, parent=root)
        for k in range(4):
            box('CarVent', (0.16, 0.006, 0.012), (-0.02, sy * (ry + 0.086), 0.2 + k * 0.028), M['graphite'], parent=root)
        cyl('CarMotor', 0.05, 0.13, (0.07, sy * (ry + 0.15), 0.27), M['graphite'], axis='Y', parent=root)
        cyl('CarMotorCap', 0.052, 0.012, (0.07, sy * (ry + 0.22), 0.27), M['alu'], axis='Y', parent=root)
        box('CarPlate', (0.2, 0.004, 0.06), (-0.04, sy * (ry + 0.087), 0.35), M['alu'], parent=root)
    L = 2 * ry + 0.17
    box('Beam', (0.16, L, 0.18), (0, 0, 0.57), M['alu'], bevel=0.01, parent=root)
    for z in (0.52, 0.62):
        box('BeamGroove', (0.004, L - 0.04, 0.008), (-0.081, 0, z), M['graphite'], parent=root)
    for sx in (-0.045, 0.045):
        box('BeamTopGroove', (0.008, L - 0.04, 0.004), (sx, 0, 0.6605), M['graphite'], parent=root)
    for sy in (-1, 1):
        box('BeamCap', (0.168, 0.012, 0.188), (0, sy * (L / 2 + 0.006), 0.57), M['graphite'], bevel=0.004, parent=root)
    for z in (0.525, 0.615):
        box('GuideRail', (0.016, L - 0.12, 0.02), (0.088, 0, z), M['rail'], bevel=0.002, parent=root)
    box('LedBar', (0.03, L - 0.4, 0.008), (-0.03, 0, 0.476), M['led'], parent=root)
    box('ChainTray', (0.11, L - 0.3, 0.012), (0, 0, 0.666), M['alu'], parent=root)
    y = -L / 2 + 0.25
    while y < L / 2 - 0.25:
        box('ChainLink', (0.075, 0.036, 0.046), (0, y, 0.695), M['plastic'], bevel=0.004, parent=root)
        y += 0.04
    head = empty('HEAD', (0, 0, 0), parent=root)
    box('HeadPlate', (0.03, 0.24, 0.2), (0.111, 0, 0.57), M['graphite'], bevel=0.004, parent=head)
    box('HeadBody', (0.13, 0.16, 0.30), (0.19, 0, 0.47), M['machine'], bevel=0.016, parent=head)
    box('HeadStripe', (0.133, 0.163, 0.022), (0.19, 0, 0.575), M['lime'], bevel=0.003, parent=head)
    box('HeadWindow', (0.004, 0.09, 0.05), (0.256, 0, 0.5), M['plastic'], parent=head)
    cyl('HeadMotor', 0.042, 0.12, (0.19, 0, 0.68), M['graphite'], parent=head)
    for k in range(5):
        cyl('HeadFin', 0.047, 0.005, (0.19, 0, 0.632 + k * 0.022), M['alu'], parent=head)
    cyl('HeadCap', 0.03, 0.02, (0.19, 0, 0.75), M['alu'], parent=head)
    cyl('OilCup', 0.022, 0.075, (0.19, 0.105, 0.47), M['oil'], parent=head)
    cyl('OilLid', 0.024, 0.014, (0.19, 0.105, 0.515), M['plastic'], parent=head)
    box('OilBracket', (0.03, 0.03, 0.02), (0.19, 0.085, 0.43), M['alu'], parent=head)
    cyl('LiftCyl', 0.018, 0.12, (0.19, -0.06, 0.27), M['chrome'], parent=head)
    tool = empty('TOOL', (0.19, 0, 0), parent=head)
    cyl('Spindle', 0.012, 0.25, (0, 0, 0.165), M['chrome'], parent=tool)
    cyl('Collar', 0.02, 0.02, (0, 0, 0.06), M['graphite'], parent=tool)
    box('ForkTop', (0.016, 0.02, 0.012), (0, 0, 0.026), M['graphite'], bevel=0.002, parent=tool)
    for sx in (-1, 1):
        box('ForkCheek', (0.003, 0.016, 0.02), (sx * 0.0045, 0, 0.012), M['graphite'], parent=tool)
    cyl('WHEEL', 0.0055, 0.0025, (0, 0, 0.0055), M['carbide'], axis='X', seg=32, parent=tool)
    return root


def console():
    g = empty('Console', (TABLE['x'] + 2.4, TABLE['y'] - 2.35, 0), 0)
    box('ConBase', (0.5, 0.42, 0.06), (0, 0, 0.03), M['graphite'], bevel=0.008, parent=g)
    box('ConPost', (0.14, 0.14, 1.0), (0, 0.05, 0.55), M['machine'], bevel=0.01, parent=g)
    desk = empty('ConDeskPivot', (0, -0.02, 1.06), parent=g); desk.rotation_euler = (math.radians(-12), 0, 0)
    box('ConDesk', (0.62, 0.36, 0.05), (0, 0, 0), M['graphite'], bevel=0.008, parent=desk)
    box('ConKeys', (0.42, 0.14, 0.012), (0, -0.06, 0.03), M['plastic'], parent=desk)
    cyl('EStop', 0.025, 0.03, (0.24, -0.08, 0.04), M['red'], parent=desk)
    box('ConStem', (0.05, 0.05, 0.22), (0, 0.13, 1.2), M['graphite'], parent=g)
    mon = empty('Mon', (0, 0.12, 1.45), parent=g); mon.rotation_euler = (math.radians(-10), 0, 0)
    box('MonBody', (0.62, 0.05, 0.4), (0, 0, 0), M['graphite'], bevel=0.01, parent=mon)
    box('MonScreen', (0.57, 0.004, 0.35), (0, -0.026, 0), M['screen'], parent=mon)
    for (x, z, w, h) in ((-0.17, 0.06, 0.18, 0.14), (0.03, 0.06, 0.16, 0.14), (-0.12, -0.1, 0.28, 0.1), (0.17, -0.06, 0.1, 0.2)):
        box('MonTile', (w, 0.002, h), (x, -0.029, z), M['screen_lime'], parent=mon)


def crane():
    """Мостовой кран с вакуумным захватом: в цехах стекла листы носят так."""
    x0, x1, y0, y1 = HALL['x0'], HALL['x1'], HALL['y0'], HALL['y1']
    zr = 6.75
    for x in (x0 + 0.45, x1 - 0.45):
        box('Runway', (0.32, y1 - y0 - 1.0, 0.5), (x, (y0 + y1) / 2, zr + 0.25), M['crane'], bevel=0.008)
        box('RunwayRail', (0.06, y1 - y0 - 1.0, 0.06), (x, (y0 + y1) / 2, zr + 0.53), M['rail'])
    yc, xt = 20.0, -2.6
    for dy in (-0.6, 0.6):
        box('Girder', (x1 - x0 - 1.2, 0.4, 0.9), (0, yc + dy, zr + 1.0), M['crane'], bevel=0.012)
    for x in (x0 + 0.45, x1 - 0.45):
        box('EndTruck', (0.5, 3.4, 0.55), (x, yc, zr + 0.8), M['crane'], bevel=0.015)
        box('EndHazard', (0.52, 0.5, 0.56), (x, yc + 1.75, zr + 0.8), M['hazard'])
    box('Trolley', (1.4, 1.7, 0.6), (xt, yc, zr + 1.75), M['graphite'], bevel=0.02)
    cyl('Drum', 0.28, 1.1, (xt, yc, zr + 1.75), M['crane'], axis='X')
    zh = 3.25
    for dx in (-0.12, 0.12):
        cyl('Rope', 0.012, zr + 1.4 - zh, (xt + dx, yc, (zr + 1.4 + zh) / 2), M['dark'], seg=8)
    box('HookBlock', (0.36, 0.26, 0.5), (xt, yc, zh), M['crane'], bevel=0.02)
    box('HookHazard', (0.37, 0.27, 0.12), (xt, yc, zh - 0.15), M['hazard'])
    # захват: рама с присосками держит лист 3210x2250 вертикально
    box('LifterBeam', (2.4, 0.12, 0.12), (xt, yc, zh - 0.5), M['graphite'], bevel=0.01)
    box('LifterMast', (0.1, 0.1, 1.3), (xt, yc, zh - 1.1), M['graphite'], bevel=0.006)
    box('LifterCross', (0.1, 0.1, 1.0), (xt - 0.9, yc, zh - 1.0), M['graphite'], bevel=0.006)
    box('LifterCross', (0.1, 0.1, 1.0), (xt + 0.9, yc, zh - 1.0), M['graphite'], bevel=0.006)
    for (dx, dz) in ((-0.9, -0.6), (0.9, -0.6), (-0.9, -1.4), (0.9, -1.4), (0.0, -1.0)):
        cyl('Cup', 0.14, 0.05, (xt + dx, yc - 0.1, zh + dz), M['rubber'], axis='Y')
    box('LiftSheet', (3.21, 0.008, 2.25), (xt, yc - 0.13, zh - 1.0), M['glass_clear'])


def cullet_bin():
    g = empty('Cullet', (TABLE['x'] - 5.4, TABLE['y'] - 2.2, 0), math.radians(8))
    W, D, H = 1.3, 0.9, 0.75
    box('BinFloor', (W, D, 0.04), (0, 0, 0.14), M['crane'], parent=g)
    box('BinBack', (W, 0.04, H), (0, D / 2, 0.14 + H / 2), M['crane'], bevel=0.006, parent=g)
    box('BinFront', (W, 0.04, H * 0.6), (0, -D / 2, 0.14 + H * 0.3), M['crane'], bevel=0.006, parent=g)
    for sx in (-1, 1):
        box('BinSide', (0.04, D, H), (sx * W / 2, 0, 0.14 + H / 2), M['crane'], bevel=0.006, parent=g)
    for sx in (-0.35, 0.35):
        box('BinPocket', (0.22, D, 0.12), (sx, 0, 0.06), M['graphite'], parent=g)
    box('BinLabel', (0.5, 0.005, 0.16), (0, -D / 2 - 0.022, 0.38), M['hazard'], parent=g)
    for _ in range(24):
        box('Shard', (random.uniform(0.15, 0.55), 0.006, random.uniform(0.12, 0.4)),
            (random.uniform(-0.45, 0.45), random.uniform(-0.25, 0.3), random.uniform(0.25, 0.62)),
            M['glass_clear'], rot=(random.uniform(-1.2, 1.2), random.uniform(-0.6, 0.6), random.uniform(0, 3.1)), parent=g)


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

    def line_rect(xa, ya, xb, yb):
        for (sx, sy, px, py) in ((xb - xa, 0.08, (xa + xb) / 2, ya), (xb - xa, 0.08, (xa + xb) / 2, yb), (0.08, yb - ya, xa, (ya + yb) / 2), (0.08, yb - ya, xb, (ya + yb) / 2)):
            box('Line', (sx, sy, 0.002), (px, py, 0.0012), M['yellow'])
    off = TABLE['w'] / 2 + GAP + SIDE
    line_rect(TABLE['x'] - off - 0.45, TABLE['y'] - 3.0, TABLE['x'] + off + 0.45, TABLE['y'] + 1.95)
    box('LineAisle', (0.1, 34.0, 0.002), (8.2, 9.0, 0.0012), M['yellow'])
    box('HatchZone', (1.4, 0.9, 0.002), (TABLE['x'] + 2.4, TABLE['y'] - 3.35, 0.0013), M['hazard'])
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
    # столбики-отбойники у прохода
    for (bx, by) in ((7.6, -3.0), (7.6, 1.0), (7.6, 5.0)):
        cyl('Bollard', 0.08, 1.1, (bx, by, 0.55), M['hazard'])


hall()
outside()
for r in RACKS:
    rack(r)
cutting_line()
GANTRY = gantry()
console()
crane()
cullet_bin()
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
azim = math.atan2(-SUN_DIR.x, -SUN_DIR.y)
for attr, val in (('sun_elevation', elev), ('sun_rotation', azim), ('sun_disc', False), ('sun_direction', (-SUN_DIR).normalized())):
    try:
        setattr(sky, attr, val)
    except Exception:
        pass
wn.links.new(sky.outputs[0], bg.inputs['Color'])
bg.inputs['Strength'].default_value = 0.24
sun = bpy.data.lights.new('Sun', 'SUN'); sun.energy = 6.0; sun.angle = math.radians(1.2); sun.color = (1.0, 0.9, 0.78)
so = bpy.data.objects.new('Sun', sun); col.objects.link(so)
so.rotation_euler = (-SUN_DIR).to_track_quat('Z', 'Y').to_euler()


# ---------------------------------------------------------------- камеры
def make_cam(name, pos, target, lens, vertical=False, dof=None):
    c = bpy.data.cameras.new(name)
    c.lens = lens; c.clip_start = 0.1; c.clip_end = 400
    if vertical:
        c.sensor_fit = 'VERTICAL'; c.sensor_height = 36.0
    else:
        c.sensor_fit = 'HORIZONTAL'; c.sensor_width = 36.0
    if dof:
        c.dof.use_dof = True; c.dof.focus_distance = dof[0]; c.dof.aperture_fstop = dof[1]
    o = bpy.data.objects.new(name, c); col.objects.link(o)
    o.location = pos
    o.rotation_euler = (Vector(target) - Vector(pos)).to_track_quat('-Z', 'Y').to_euler()
    return o


co = make_cam('Cam', CAM['pos'], CAM['target'], CAM['lens'])
cam = co.data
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
cy.max_bounces = 8; cy.diffuse_bounces = 4; cy.glossy_bounces = 4; cy.transmission_bounces = 8; cy.transparent_max_bounces = 16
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
        s.quality = 90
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


def render_depth(w, h, name):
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
    cdata = scene.camera.data
    old = (bg.inputs['Strength'].default_value, cy.samples, cy.use_denoising, cy.max_bounces, vs.exposure, cdata.dof.use_dof)
    cdata.dof.use_dof = False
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
    bpy.data.images.remove(img)
    d = np.clip((px - DEPTH_NEAR) / (DEPTH_FAR - DEPTH_NEAR), 0.0, 1.0)
    q = np.round(d * 65535.0).astype(np.uint16).reshape(-1)
    write_png_rg(os.path.join(WEB, name), w, h, (q >> 8).astype(np.uint8).tobytes(), (q & 255).astype(np.uint8).tobytes())
    print('DEPTH range', float(px.min()), float(np.percentile(px, 50)), float(px[px < 900].max()))
    vl.material_override = None
    for ob in hidden:
        ob.hide_render = False
    wn.links.new(sky.outputs[0], bg.inputs['Color'])
    bg.inputs['Strength'].default_value, cy.samples, cy.use_denoising, cy.max_bounces, vs.exposure, cdata.dof.use_dof = old
    s.file_format = 'JPEG'; s.color_depth = '8'
    cy.use_adaptive_sampling = True; cy.pixel_filter_type = 'BLACKMAN_HARRIS'; cy.filter_width = 1.5


def render_env(loc, name):
    pc = bpy.data.cameras.new('Pano'); pc.type = 'PANO'
    for holder in (pc, getattr(pc, 'cycles', None)):
        try:
            holder.panorama_type = 'EQUIRECTANGULAR'
        except Exception:
            pass
    po = bpy.data.objects.new('Pano', pc); col.objects.link(po)
    po.location = loc
    po.rotation_euler = (math.pi / 2, 0, -math.pi / 2)        # центр кадра смотрит вдоль +X
    keep = scene.camera
    scene.camera = po
    scene.render.resolution_x = 1024; scene.render.resolution_y = 512
    cy.samples = 64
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


def export_json(w, h):
    data = dict(
        image='hall.jpg', depth='hall_depth.png', env='hall_env.hdr', width=w, height=h,
        camera=cam_json(co, w, h),
        depthRange=[DEPTH_NEAR, DEPTH_FAR],
        lean=LEAN,
        racks=[dict(id=r['id'], pos=to_three((r['x'], r['y'], 0)), rot=r['rot']) for r in RACKS],
        table=dict(pos=to_three((TABLE['x'], TABLE['y'], 0)), top=TABLE['top'], w=TABLE['w'], d=TABLE['d'], rot=TABLE['rot']),
        sunDir=to_three(SUN_DIR),
        exposure=vs.exposure,
    )
    json.dump(data, open(os.path.join(WEB, 'scene.json'), 'w'), indent=1)


def gantry_objects():
    return [GANTRY] + list(GANTRY.children_recursive)


def export_gantry():
    old = GANTRY.location.copy()
    GANTRY.location = (0, 0, 0)
    bpy.context.view_layer.update()
    for ob in scene.objects:
        ob.select_set(False)
    for ob in gantry_objects():
        ob.select_set(True)
    bpy.context.view_layer.objects.active = GANTRY
    bpy.ops.export_scene.gltf(filepath=os.path.join(WEB, 'gantry.glb'), export_format='GLB', use_selection=True,
                              export_apply=True, export_yup=True, export_cameras=False, export_lights=False)
    GANTRY.location = old


C = Vector((TABLE['x'], TABLE['y'], TABLE['top']))
CLOSE = dict(
    wide=dict(pos=C + Vector((1.35, -4.9, 3.6)), target=C + Vector((-0.15, 0.2, -0.6)), lens=26.0, size=(2880, 1620), samples=256),
    tall=dict(pos=C + Vector((0.35, -3.6, 4.4)), target=C + Vector((0.0, 0.1, -0.9)), lens=22.0, size=(1260, 2240), samples=220),
)

if MODE == 'preview':
    render_to(os.path.join(OUT, 'preview.jpg'), 1280, 720, 48)
elif MODE == 'final':
    W, H = 2560, 1440
    render_to(os.path.join(WEB, 'hall.jpg'), W, H, 220)
    render_depth(W, H, 'hall_depth.png')
    render_env((-1.0, 4.0, 1.7), 'hall_env.hdr')
    export_json(W, H)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'hall.blend'))
elif MODE in ('table', 'tablepreview'):
    for ob in gantry_objects() + list(bpy.data.objects['Console'].children_recursive):
        ob.hide_render = True
    keys = ARGS[1:] or list(CLOSE)
    for key in keys:
        cfg = CLOSE[key]
        o = make_cam('Close_' + key, cfg['pos'], cfg['target'], cfg['lens'], vertical=(key == 'tall'), dof=((C - cfg['pos']).length, 1.0))
        scene.camera = o
        bpy.context.view_layer.update()
        W, H = cfg['size']
        if MODE == 'tablepreview':
            render_to(os.path.join(OUT, 'table_%s_preview.jpg' % key), W // 2, H // 2, 40)
            continue
        render_to(os.path.join(WEB, 'table_%s.jpg' % key), W, H, cfg['samples'])
        render_depth(W // 2, H // 2, 'table_%s_depth.png' % key)
        json.dump(dict(
            image='table_%s.jpg' % key, depth='table_%s_depth.png' % key, env='table_env.hdr', width=W, height=H,
            camera=cam_json(o, W, H), depthRange=[DEPTH_NEAR, DEPTH_FAR],
            sunDir=to_three(SUN_DIR), exposure=vs.exposure, focus=to_three(C),
            table=dict(center=to_three(C), w=TABLE['w'], d=TABLE['d'], side=SIDE, gap=GAP, rail=RAIL_Y, park=PARK_X),
        ), open(os.path.join(WEB, 'table_%s.json' % key), 'w'), indent=1)
    if MODE == 'table':
        render_env(C + Vector((0.0, -0.3, 1.0)), 'table_env.hdr')
        export_gantry()
elif MODE == 'gantry':
    export_gantry()
elif MODE in ('show', 'showpreview'):
    # угол-витрина: чистая стена между колоннами, на неё браузер вешает изделие
    SHOW = dict(pos=(7.0, 33.5, 1.55), target=(13.0, 35.0, 1.15), lens=28.0, wall_x=12.985, wall_y=35.2)
    box('Baseboard', (0.03, 5.5, 0.1), (12.985, 35.1, 0.05), M['dark'])
    so2 = make_cam('ShowCam', SHOW['pos'], SHOW['target'], SHOW['lens'])
    scene.camera = so2
    bpy.context.view_layer.update()
    if MODE == 'showpreview':
        render_to(os.path.join(OUT, 'show_preview.jpg'), 1280, 720, 48)
    else:
        W, H = 2560, 1440
        render_to(os.path.join(WEB, 'show.jpg'), W, H, 220)
        render_depth(W, H, 'show_depth.png')
        json.dump(dict(
            image='show.jpg', depth='show_depth.png', env='hall_env.hdr', width=W, height=H,
            camera=cam_json(so2, W, H), depthRange=[DEPTH_NEAR, DEPTH_FAR],
            wall=dict(pos=to_three((SHOW['wall_x'], SHOW['wall_y'], 0)), normal=to_three((-1, 0, 0)), right=to_three((0, -1, 0))),
            sunDir=to_three(SUN_DIR), exposure=vs.exposure,
        ), open(os.path.join(WEB, 'show.json'), 'w'), indent=1)
print('DONE', MODE)
