"""Draws $TEXT as a picture: blender -b --factory-startup -P scene.py -- out.png"""
import math, os, sys
import bpy

out = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "out.png"
width, height = (int(n) for n in os.environ.get("SIZE", "160x90").split("x"))
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

def paint(name, color, rough):
    m = bpy.data.materials.new(name)
    shader = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = rough
    return m

bpy.ops.object.text_add(rotation=(math.radians(80), 0, 0))
text = bpy.context.object
text.data.body = os.environ.get("TEXT", "blender")
text.data.align_x = "CENTER"
text.data.extrude, text.data.bevel_depth = 0.12, 0.02
text.data.materials.append(paint("text", (1, 0.25, 0.02), 0.3))
bpy.context.view_layer.update()
text.scale = [3.6 / max(text.dimensions.x, 0.1)] * 3
bpy.ops.mesh.primitive_plane_add(size=60)
bpy.context.object.data.materials.append(paint("floor", (0.05, 0.1, 0.25), 0.4))

bpy.ops.object.light_add(type="AREA", location=(-3, -4, 5), rotation=(math.radians(45), 0, math.radians(-35)))
bpy.context.object.data.energy, bpy.context.object.data.size = 500, 3
bpy.ops.object.camera_add(location=(0, -7, 1.6), rotation=(math.radians(82), 0, 0))
scene.camera = bpy.context.object

scene.render.engine = "CYCLES"
scene.cycles.device, scene.cycles.samples = "CPU", int(os.environ.get("SAMPLES", "8"))
scene.cycles.use_denoising = False
scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = width, height, 100
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = os.path.abspath(out)
bpy.ops.render.render(write_still=True)
