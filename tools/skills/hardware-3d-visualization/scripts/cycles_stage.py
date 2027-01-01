"""Dark tent, product lighting and per-frame Cycles poses. Load only inside bpy."""

from itertools import product
from math import hypot, isclose, radians, tan

import blender_render as render
from articulation import Span
from project import require
import studio


def _tent(scene):
    """Camera-facing gradient separate from the diffuse and glossy environment."""
    tree = scene.world.node_tree
    indirect = tree.nodes["Background"]
    indirect.inputs[0].default_value = (0.11, 0.125, 0.15, 1)
    radius = tree.nodes.new("ShaderNodeVectorMath")
    radius.operation = "DISTANCE"
    radius.inputs[1].default_value = (0.48, 0.46, 0)
    tree.links.new(tree.nodes.new("ShaderNodeTexCoord").outputs["Window"], radius.inputs[0])
    gradient = tree.nodes.new("ShaderNodeValToRGB")
    inner, outer = gradient.color_ramp.elements
    gradient.color_ramp.interpolation = "EASE"
    inner.color = (0.115, 0.125, 0.147, 1)
    outer.color = (0.019, 0.021, 0.026, 1)
    outer.position = 0.77
    tree.links.new(radius.outputs["Value"], gradient.inputs[0])
    paper = tree.nodes.new("ShaderNodeBackground")
    tree.links.new(gradient.outputs[0], paper.inputs[0])
    mix = tree.nodes.new("ShaderNodeMixShader")
    tree.links.new(tree.nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"], mix.inputs[0])
    tree.links.new(indirect.outputs[0], mix.inputs[1])
    tree.links.new(paper.outputs[0], mix.inputs[2])
    tree.links.new(mix.outputs[0], tree.nodes["World Output"].inputs[0])
    return indirect.inputs["Strength"], paper.inputs["Strength"]


# Offsets and emitter sizes in body spans. Power in watts for a 1 m product.
LIGHTS = (
    ("Overhead diffusion", (-1.20, -1.42, 1.9), (1.65, 1.26), 109, (1, 0.96, 0.91)),
    ("Cool edge", (1.52, 0.91, 0.81), (0.21, 1.92), 43, (0.73, 0.87, 1)),
    ("Rim strip", (-1.18, 1.54, 1.22), (1.62, 0.28), 52, (0.85, 0.94, 1)),
    ("Front fill", (0.27, -1.59, -0.10), (1.45, 0.62), 15, (0.98, 0.98, 1)),
    ("Rear fill", (0.19, 1.74, 0.19), (1.8, 0.57), 18, (0.96, 0.98, 1)),
    ("Side strip", (1.6, -1.2, 1.04), (0.32, 1.90), 19, (0.84, 0.94, 1)),
    ("Bounce", (-0.30, 0.08, -1.6), (1.9, 1.65), 12, (0.91, 0.95, 1)),
)


class Stage:
    def __init__(self, args, src, model, spans=()):
        from mathutils import Vector

        bpy = render.bpy
        self.scene = scene = render.configure(args)
        scene.render.use_persistent_data = True
        scene.render.use_stamp = False
        scene.render.image_settings.compression = 12
        scene.render.fps = args.fps
        scene.frame_end = args.fps * args.seconds
        self.groups, parts = render.load_product(scene, src, model)
        self.spans = [Span(spec, parts, self.groups) for spec in spans]
        self.vertices = {
            g["id"]: [Vector(p) * 0.001 for p in product(*zip(*g["bounds"]))] for g in model["groups"]
        }
        finishes = studio.finishes(model.get("studio", {}))
        for material in bpy.data.materials:
            if material.name in finishes:
                studio.finish(material, finishes[material.name])
        self.indirect, self.paper = _tent(scene)
        self.lights = []
        for name, offset, size, watts, rgb in LIGHTS:
            lamp = render.link(scene, name, bpy.data.lights.new(name, "AREA"))
            lamp.data.shape = "RECTANGLE"
            lamp.data.color = rgb
            self.lights.append((lamp, Vector(offset), size, watts))
        # Change world coordinates rigidly for the long-lens glide. The
        # product, emitters and articulated parts retain their relative pose.
        self.rig = render.link(scene, "Camera basis", None)
        for child in (*self.groups.values(), *(lamp[0] for lamp in self.lights)):
            child.parent = self.rig
        scene.camera = camera = render.link(scene, "Rail", bpy.data.cameras.new("Rail"))
        camera.data.sensor_fit = "VERTICAL"
        self.mark = None
        self.proof_box = None
        if model["concept"]:
            overlay = render.Overlay(scene, None, True)
            overlay.dark = render.ink("Proof", (0.61, 0.68, 0.76))
            u = min(args.width, args.height) / 1080
            x, y = 35 * u, args.height - 32 * u
            width, _ = overlay.text("CONCEPT", x, y, 20 * u, 160 * u)
            # Leave room for a feathered mask around the fixed concept mark.
            self.proof_box = tuple(round(v) for v in (x - 12 * u, y - 20 * u, width + 24 * u, 40 * u))
            (obj,) = camera.children
            height = -obj.location.z * camera.data.sensor_height / camera.data.lens
            self.mark = obj, obj.location.copy(), obj.scale.copy(), height

    def expose(self, points, level):
        lo, hi = render.bounds(points)
        span, center = max(hi - lo), (lo + hi) / 2
        self.indirect.default_value = level
        self.paper.default_value = 0.45 + 0.55 * level
        for lamp, offset, size, watts in self.lights:
            lamp.location = center + offset * span
            render.aim(lamp, center)
            lamp.data.size, lamp.data.size_y = (v * span for v in size)
            # Preserve a grazing highlight at the start of the reveal.
            gain = 0.47 + 0.53 * level if lamp.name in ("Cool edge", "Rim strip") else level
            lamp.data.energy = watts * span**2 * gain

    def pose(self, index, frame):
        """Place the assembly once for all cameras at this instant."""
        from mathutils import Matrix, Quaternion, Vector

        self.scene.frame_set(index + 1)
        self.rig.matrix_world = Matrix.Identity(4)
        for key, node in self.groups.items():
            node.rotation_mode = "QUATERNION"
            node.rotation_quaternion = Quaternion()
            node.location = Vector(frame["shifts"][key]) * 0.001
            if rotation := frame.get("rotations", {}).get(key):
                pivot = Vector(rotation["pivot"]) * 0.001
                node.rotation_quaternion = Quaternion(rotation["axis"], rotation["angle"])
                node.location += pivot - node.rotation_quaternion @ pivot
        render.bpy.context.view_layer.update()
        points = [
            self.groups[key].matrix_world @ corner
            for key, vertices in self.vertices.items()
            for corner in vertices
        ]
        if self.spans:
            for span in self.spans:
                span.pose(frame["progress"])
            render.bpy.context.view_layer.update()
            for span in self.spans:
                points.extend(span.obj.matrix_world @ Vector(p) for p in span.obj.bound_box)
        self.expose(points, frame["light"])
        return points

    def frame_camera(self, view, points):
        from mathutils import Matrix, Vector

        scene = self.scene
        camera = scene.camera
        self.rig.matrix_world = Matrix.Identity(4)
        width, height = scene.render.resolution_x, scene.render.resolution_y
        target = Vector(view["target"]) * 0.001
        offset = Vector(view["eye"]) * 0.001 - target
        distance, axis = offset.length, offset.normalized()
        # Positive depths are behind the target in the unshifted camera.
        depths = [(p - target).dot(-axis) for p in points]
        first, last = min(depths), max(depths)
        require(distance + first > 0, "group behind camera")
        k = view.get("perspectiveWeight", 1)
        info = dict(shot=view["shot"])
        if "perspectiveWeight" in view:
            # At visible pixels the orthographic limit shifts a point by
            # <= half-diagonal * |k dz| / (D - |k dz|). Avoid an infinite rail.
            delta = k * max(abs(first), abs(last))
            error = (
                hypot(width, height) * 0.5 * delta / (distance - delta)
                if delta < distance
                else float("inf")
            )
            if error <= 0.25:
                k = 0
            info.update(
                perspectiveWeight=view["perspectiveWeight"], orthoApproxBoundPx=error if k == 0 else 0
            )
        parallel = "orthoHeight" in view or k == 0
        slope = 2 * tan(radians(view["fov"]) / 2)
        camera.location = target + offset
        render.aim(camera, target)
        retreat = 0
        if parallel:
            camera.data.type = "ORTHO"
            field = view["orthoHeight"] * 0.001 if "orthoHeight" in view else distance * slope
            camera.data.ortho_scale = field
        else:
            # Equal dolly and focal factors preserve the target plane. Each
            # point's effective projective denominator becomes D + k * dz.
            retreat = distance * (1 / k - 1)
            if retreat:
                # A far-away oblique camera loses pixels to float cancellation.
                # Keep its optical axis exactly on Z and rotate the whole set.
                basis = camera.rotation_euler.to_matrix().transposed().to_4x4()
                self.rig.matrix_world = basis @ Matrix.Translation(-target)
                camera.location = (0, 0, distance / k)
                camera.rotation_euler = (0, 0, 0)
            camera.data.type = "PERSP"
            lens = camera.data.sensor_height / (slope * k)
            camera.data.lens = lens
            require(isclose(camera.data.lens, lens, rel_tol=1e-6), "unsupported focal length")
        if self.mark:
            # Keep the camera-local proof at a fixed screen size in both projections.
            obj, position, scale, original = self.mark
            obj.location.z = position.z - retreat
            size = field if parallel else -obj.location.z * camera.data.sensor_height / lens
            obj.location.x, obj.location.y = (v * size / original for v in position[:2])
            obj.scale = scale * (size / original)
        render.bpy.context.view_layer.update()
        inv = camera.matrix_world.inverted()
        if retreat:
            points = [self.rig.matrix_world @ p for p in points]
            x, y = render.project(scene, self.rig.matrix_world @ target)
            require(hypot(x - width / 2, y - height / 2) < 0.01, "transition target drift")
        depths = [-(inv @ p).z for p in points]
        near, far = min(depths), max(depths)
        camera.data.clip_start = retreat + min(0.001, 0.5 * (near - retreat))
        camera.data.clip_end = max(0.01, 1.2 * far)
        require(near > camera.data.clip_start and far < camera.data.clip_end, "clipped group")
        if not view.get("detail"):
            pixels = (render.project(scene, p) for p in points)
            require(
                all(
                    0 <= x <= scene.render.resolution_x and 0 <= y <= scene.render.resolution_y
                    for x, y in pixels
                ),
                "cropped assembly outside a detail shot",
            )

        # Project camera-local rulers to avoid subtracting distant world points
        # in single precision during long-lens glides.
        projection = camera.calc_matrix_camera(
            render.bpy.context.evaluated_depsgraph_get(), x=width, y=height
        )

        def ruler(depth):
            p = projection @ Vector((0.001, 0, -depth, 1))
            return 0.5 * width * p.x / p.w

        a, b = ruler(near), ruler(far)
        if parallel:
            expected = height * 0.001 / field
            require(
                all(isclose(v, expected, rel_tol=0.0002) for v in (a, b)),
                "unequal orthographic scale or incorrect viewport height",
            )
            if "orthoHeight" in view:
                span = field * width / (2 * height)
                x, y = render.project(scene, target)
                row = render.project(scene, target + Vector((span, 0, 0)))
                column = render.project(scene, target + Vector((0, span, 0)))
                require(max(abs(row[1] - y), abs(column[0] - x)) < 0.01, "rotated detail axes")
        elif "perspectiveWeight" in view:
            for measured, dz in ((a, first), (b, last)):
                expected = height * 0.001 / (slope * (distance + k * dz))
                require(isclose(measured, expected, rel_tol=1e-5), "discontinuous transition scale")
        else:
            require(a >= b * 1.01 and b > 0, "invalid projected near/far scale")
        return dict(**info, projection=camera.data.type, nearFarRatio=a / b)

    def save(self, path):
        render.bpy.ops.render.render(write_still=False)
        render.bpy.data.images["Render Result"].save_render(str(path), scene=self.scene)
