"""Scalable product-lighting rigs and object-space Cycles finishes."""

import json
from math import tau
from pathlib import Path


PHOTOGRAPHY = Path(__file__).resolve().parents[1] / "assets/photography.json"


def finishes(config):
    """The opt-in appearance library augments the v1 material names, not its format."""
    style = config.get("photography")
    if style not in (None, "engineering", "product", "macro"):
        raise ValueError("Invalid photography mode")
    result = config.get("finishes", {}).copy()
    if style in ("product", "macro"):
        for name, extra in json.loads(PHOTOGRAPHY.read_text(encoding="utf-8")).items():
            result[name] = {**result.get(name, {}), **extra}
    return result


# Rectangular emitters. Offset (mm) relative to the subject centre, width / height
# (mm), watts, linear RGB. Scale area and power together to preserve radiance.
RIGS = {
    "studio": {
        "span": 160,
        "world": (0.17, 0.182, 0.21),
        "paper": (0.78, 0.80, 0.87),
        "lights": [
            ("Softbox", (-204, -242, 314), (258, 227), 3.4, (1, 0.94, 0.88)),
            ("Front", (30, -295, 35), (265, 47), 0.34, (0.99, 0.965, 0.93)),
            ("Strip", (225, 168, 144), (75, 325), 0.69, (0.81, 0.9, 1)),
            ("Rim", (-235, 279, 227), (282, 152), 1.55, (1, 0.986, 0.96)),
            ("Top", (-130, 109, 329), (125, 275), 0.84, (0.85, 0.93, 1)),
            ("Edge", (234, -257, 166), (69, 290), 0.38, (0.93, 0.96, 1)),
        ],
    },
    "exploded": {
        "span": 247,
        "world": (0.28, 0.30, 0.34),
        "paper": (1.77, 1.82, 1.92),
        "lights": [
            ("Softbox", (-251, -302, 232), (350, 245), 3.0, (1, 0.967, 0.922)),
            ("Front", (19, -332, 38), (287, 139), 0.63, (0.94, 0.975, 1)),
            ("Strip", (265, 165, 105), (122, 340), 0.79, (0.896, 0.936, 1)),
            ("Rim", (-311, 144, 199), (310, 178), 0.58, (0.93, 0.966, 1)),
            ("Top", (-4, 18, 351), (170, 201), 0.97, (1, 0.968, 0.94)),
            ("Edge", (249, -196, 106), (129, 265), 0.86, (1, 0.985, 0.973)),
        ],
    },
    "engineering": {
        "span": 1000,
        "world": (0.48, 0.53, 0.61),
        "paper": (2.2, 2.32, 2.50),
        "lights": [
            ("Softbox", (-1800, -1900, 2800), (2400, 1500), 125, (1, 0.95, 0.90)),
            ("Strip", (1900, -600, 1450), (600, 2600), 38, (0.82, 0.90, 1)),
            ("Rim", (900, 2100, 2200), (2400, 800), 110, (0.90, 0.96, 1)),
            ("Front", (300, -2300, 500), (1800, 600), 22, (1, 1, 1)),
        ],
    },
    "macro": {
        "span": 160,
        "world": (0.195, 0.21, 0.235),
        "paper": (0.89, 0.92, 0.98),
        "lights": [
            ("Softbox", (-196, -225, 244), (230, 210), 2.45, (1, 0.963, 0.93)),
            ("Front", (-18, -255, -23), (175, 56), 0.30, (1, 0.99, 0.955)),
            ("Strip", (185, -40, 67), (55, 285), 0.56, (0.82, 0.9, 1)),
            ("Rim", (-210, 35, 80), (80, 245), 0.56, (0.95, 0.98, 1)),
            ("Top", (14, 110, 290), (155, 255), 1.28, (0.91, 0.95, 1)),
            ("Edge", (237, -222, 129), (88, 230), 0.53, (0.95, 0.965, 1)),
        ],
    },
}


# Optical adjustments for the product preset. Narrow strip reflections separate
# the rim from the backdrop without burying the roots of fins in deeper shadows.
# (relative width, relative height, relative flux); world illumination is unchanged.
SHAPING = {
    "studio": {
        "Front": (1.04, 0.83, 1.11),
        "Strip": (0.68, 1.05, 0.93),
        "Rim": (1, 0.78, 0.97),
        "Edge": (0.78, 1, 0.95),
    },
    "exploded": {"Front": (1.12, 1.14, 1.16), "Top": (1.16, 1.24, 1.05)},
    "macro": {
        "Front": (0.94, 0.61, 0.88),
        "Strip": (0.61, 1, 0.8),
        "Rim": (0.77, 0.88, 0.97),
        "Top": (1.15, 1, 0.91),
    },
}


def lights(preset, span, photography=None):
    """Return unit offsets, emitter sizes in metres, power in watts and RGB."""
    rig = RIGS[preset]
    ratio = span * 1000 / rig["span"]
    for name, offset, size, watts, rgb in rig["lights"]:
        if photography in ("product", "macro"):
            w, h, gain = SHAPING.get(preset, {}).get(name, (1, 1, 1))
            size = (size[0] * w, size[1] * h)
            watts *= gain
        yield (
            name,
            tuple(v / rig["span"] for v in offset),
            tuple(v * ratio / 1000 for v in size),
            watts * ratio**2,
            rgb,
        )


def finish(material, values):
    """Modulate the imported GLB roughness and normal, leaving its albedo intact."""
    tree = material.node_tree
    shader = tree.nodes["Principled BSDF"]
    if "coat" in values:
        shader.inputs["Coat Weight"].default_value = values["coat"]
        shader.inputs["Coat Roughness"].default_value = values["coatRoughness"]
    if "roughness" in values:
        shader.inputs["Roughness"].default_value = values["roughness"]
    grain = values.get("grain")
    if not grain:
        return

    def node(kind, x, y):
        item = tree.nodes.new("ShaderNode" + kind)
        item.location = (x, y)
        return item

    link = tree.links.new
    coord = node("TexCoord", -1610, 100)
    uvw = coord.outputs["Object"]
    scales = node("VectorMath", -1350, 100)
    scales.operation = "MULTIPLY"
    scales.inputs[1].default_value = values.get("stretch", (1, 1, 1))
    link(uvw, scales.inputs[0])
    noise = node("TexNoise", -1090, 100)
    noise.inputs["Scale"].default_value = 1000 / grain
    noise.inputs["Detail"].default_value = 1.7
    noise.inputs["Roughness"].default_value = 0.55
    link(scales.outputs["Vector"], noise.inputs["Vector"])
    height = variation = noise.outputs["Fac"]
    if "mottle" in values:
        # Larger-scale finish variation redistributes specular light only.
        broad = node("TexNoise", -1090, 620)
        broad.inputs["Scale"].default_value = 1000 / values["mottle"]
        broad.inputs["Detail"].default_value = 1.2
        link(uvw, broad.inputs["Vector"])
        mix = node("Mix", -790, 520)
        mix.data_type = "FLOAT"
        mix.inputs[0].default_value = 0.24
        link(variation, mix.inputs[2])
        link(broad.outputs["Fac"], mix.inputs[3])
        variation = mix.outputs[0]
    if "pitch" in values:
        # Local Y is the coax axis. The cross product gives both the circular
        # tangent and a vector of length sqrt(x*x + z*z), without a UV seam.
        tangent = node("VectorMath", -1350, -505)
        tangent.operation = "CROSS_PRODUCT"
        tangent.inputs[1].default_value = (0, 1, 0)
        link(uvw, tangent.inputs[0])
        unit_tangent = node("VectorMath", -720, -900)
        unit_tangent.operation = "NORMALIZE"
        link(tangent.outputs["Vector"], unit_tangent.inputs[0])
        world = node("VectorTransform", -460, -900)
        world.vector_type = "VECTOR"
        world.convert_from = "OBJECT"
        world.convert_to = "WORLD"
        link(unit_tangent.outputs["Vector"], world.inputs[0])
        link(world.outputs["Vector"], shader.inputs["Tangent"])
        shader.inputs["Anisotropic"].default_value = values["anisotropy"]
        radius = node("VectorMath", -1120, -505)
        radius.operation = "LENGTH"
        link(tangent.outputs["Vector"], radius.inputs[0])
        phase = node("Math", -920, -505)
        phase.operation = "MULTIPLY"
        phase.inputs[1].default_value = tau * 1000 / values["pitch"]
        link(radius.outputs["Value"], phase.inputs[0])
        wave = node("Math", -724, -505)
        wave.operation = "SINE"
        link(phase.outputs[0], wave.inputs[0])
        rings = node("Math", -510, -425)
        rings.operation = "MULTIPLY_ADD"
        rings.inputs[1].default_value = 0.22
        link(wave.outputs[0], rings.inputs[0])
        link(height, rings.inputs[2])
        height = variation = rings.outputs[0]

    spread = values["spread"]
    if spread:
        roughness = shader.inputs["Roughness"].default_value
        limits = node("MapRange", -230, 180)
        limits.inputs["To Min"].default_value = max(0, roughness - spread)
        limits.inputs["To Max"].default_value = min(1, roughness + spread)
        link(variation, limits.inputs[0])
        link(limits.outputs[0], shader.inputs["Roughness"])
    normal = None
    if "bevel" in values:
        # A Cycles-only normal correction for unmilled sharp edges. No
        # displacement, no second rounding of the already profiled housing.
        bevel = node("Bevel", -760, -290)
        bevel.samples = 4
        bevel.inputs["Radius"].default_value = values["bevel"] / 1000
        normal = bevel.outputs["Normal"]
    if values["depth"]:
        bump = node("Bump", -230, -240)
        bump.inputs["Strength"].default_value = 0.28
        bump.inputs["Distance"].default_value = values["depth"] / 1000
        link(height, bump.inputs["Height"])
        if normal is not None:
            link(normal, bump.inputs["Normal"])
        normal = bump.outputs["Normal"]
    if normal is not None:
        link(normal, shader.inputs["Normal"])
        if "coat" in values:
            link(normal, shader.inputs["Coat Normal"])
