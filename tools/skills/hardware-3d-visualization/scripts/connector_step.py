"""Read manufacturer STEP solids and face colours with OCCT, without modifying the source."""

from collections import defaultdict
import math

from project import require

RELATIVE_DEFLECTION = 0.015
ANGULAR_DEFLECTION_RAD = 0.13


def surface(name):
    """Neutral studio finish; RGB carries CAD display colour, not a material claim."""
    rgb = bytes.fromhex(name[3:])
    grey = max(rgb) - min(rgb) < 40 and min(rgb) > 83 and max(rgb) < 225
    gold = rgb[0] > 194 and rgb[0] > rgb[1] > rgb[2] and 90 < rgb[2] < 160
    return dict(
        color="#" + name[3:],
        metallic=0.76 if grey or gold else 0.03,
        roughness=0.28 if grey or gold else 0.36,
    )


def load(path, rotation=(0, 0, 0)):
    """Transfer one STEP document in millimetres. Keep every solid, including disconnected pins."""
    import cadquery as cq
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Quantity import Quantity_Color, Quantity_TOC_sRGB
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDF import TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFPrs import XCAFPrs, XCAFPrs_IndexedDataMapOfShapeStyle
    from OCP.XCAFDoc import XCAFDoc_ColorGen, XCAFDoc_ColorSurf, XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    reader = STEPCAFControl_Reader()
    reader.SetColorMode(True)
    require(
        reader.ReadFile(str(path)) == IFSelect_RetDone and reader.Transfer(doc), "STEP import failed"
    )
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    colours = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    roots = TDF_LabelSequence()
    tool.GetFreeShapes(roots)
    require(roots.Length() > 0, "empty STEP document")

    def colour_key(col):
        return "cad" + "".join(f"{round(255 * v):02X}" for v in col.Values(Quantity_TOC_sRGB))

    def colour(item):
        # An occurrence can override the colour of the unlocated part definition.
        if styles.Contains(item.wrapped):
            style = styles.FindFromKey(item.wrapped)
            if style.IsSetColorSurf():
                return colour_key(style.GetColorSurf())
        col = Quantity_Color()
        for mode in (XCAFDoc_ColorSurf, XCAFDoc_ColorGen):
            if colours.GetColor(item.wrapped, mode, col):
                return colour_key(col)
        return None

    grouped = defaultdict(list)
    shapes = []
    for i in range(1, roots.Length() + 1):
        label = roots.Value(i)
        root = cq.Shape.cast(tool.GetShape_s(label))
        styles = XCAFPrs_IndexedDataMapOfShapeStyle()
        if tool.IsAssembly_s(label):
            XCAFPrs.CollectStyleSettings_s(label, TopLoc_Location(), styles)
        base = colour(root)
        solids = root.Solids()
        require(solids and root.isValid(), "missing or invalid STEP solid")
        for solid in solids:
            shapes.append(solid)
            inherited = colour(solid) or base
            for face in solid.Faces():
                grouped[colour(face) or inherited].append(face)

    def rotate(shape):
        for axis, degrees in zip(((1, 0, 0), (0, 1, 0), (0, 0, 1)), rotation, strict=True):
            if degrees:
                shape = shape.rotate((0, 0, 0), axis, degrees)
        return shape

    obj = rotate(cq.Compound.makeCompound(shapes))
    box = obj.BoundingBox()
    bounds = [[box.xmin, box.ymin, box.zmin], [box.xmax, box.ymax, box.zmax]]
    sizes = [v - u for u, v in zip(*bounds)]
    require(all(math.isfinite(x) and x > 0 for x in sizes), "invalid STEP extents")
    streams = []
    for name, faces in grouped.items():
        selected = rotate(cq.Compound.makeCompound(faces))
        points, triangles = selected.tessellate(RELATIVE_DEFLECTION, ANGULAR_DEFLECTION_RAD)
        require(points and triangles, "invalid STEP tessellation")
        streams.append((name, [p.toTuple() for p in points], triangles))
    return streams, dict(
        solids=len(shapes),
        faces=sum(map(len, grouped.values())),
        dimensionsMM=[round(v, 4) for v in sizes],
        boundsMM=[[round(v, 4) for v in pt] for pt in bounds],
        faceColours={k or "default": len(f) for k, f in grouped.items()},
    )
