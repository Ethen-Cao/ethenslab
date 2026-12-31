"""Shared v1 source records for unverified mechanical studies, without signal assignments."""

from collections import Counter

import project


def documents(*, variant, title, groups, directory, materials, items, plugs, checks, focus, guides=True):
    motions = [
        dict(id=uid, label=title, offset=[0, 0, dz], interval=[0.18, 1]) for uid, title, dz in groups
    ]
    if plugs:
        motions.append(dict(id="harness", label="Harness", offset=[0, -54, 0], interval=[0, 0.16]))
    meta = dict(version=1, variant=variant)
    return {
        "requirements": dict(
            **meta,
            scope="Mechanical study only. No assigned signal paths.",
            enabled=0,
            target=None,
            capacity=None,
            interfaceCounts=dict(Counter(e["spec"] for e in directory)),
            sources=[
                dict(
                    id="study",
                    basis="proposal",
                    reference="Generic vehicle connector study",
                    review="pending",
                )
            ],
            reviews=dict(architecture="pending", assembly="pending"),
            openItems=[
                "Verify dimensions and pinout against selected supplier parts.",
                "Cable seating and cooling paths are illustrative.",
            ],
        ),
        "system": dict(
            **meta,
            title=title,
            page="fit",
            nodes=[
                dict(id="wire", label="Harness", column=0),
                dict(id="port", label="Receptacle", column=1),
            ],
            links=[
                dict(
                    id="placement",
                    source="wire",
                    target="port",
                    label="Mating face",
                    channel="alignment",
                    signal="communication",
                    direction="none",
                    basis="proposal",
                    sourceRef="study",
                )
            ],
        ),
        "mapping": dict(**meta, channels=[], interfaces=directory),
        "assembly": dict(
            **meta,
            unit="mm",
            palette="industrial",
            materials=materials,
            verticalTravel=not plugs,
            defaults=dict(source="study", revision="A", precision="proxy", material="alloy"),
            parts=items + plugs,
            checks=checks,
        ),
        "presentation": dict(
            **meta,
            groups=motions,
            camera=dict(framing="oblique", yaw=0.37, pitch=0.365, openYaw=0.40, openPitch=0.40, fov=24),
            studio=dict(lod=2, photography="precision", macro=focus[0], guides=guides),
            detailParts=focus,
        ),
    }


def write(folder, docs):
    folder.mkdir(parents=True, exist_ok=False)
    for name, data in docs.items():
        project.save(folder / (name + ".json"), data)
    project.load(folder, strict=True)
