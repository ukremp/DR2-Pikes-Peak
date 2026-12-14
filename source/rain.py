"""Rain on Pikes' road meshes: the stock DR2 values (see the comment below)."""
import numpy as np

# DR2's road shaders (terrain_road, terrain_road_flat) take rain from two bytes of each vertex's colour, in memory order
# A R G B -> shader w x y z: w is a water film over the whole surface, z lets water gather in the texture's hollows
# (and darkens it). Every stock road, tarmac or gravel (New England, Greece), has about w 0 and z 230; Pikes' road
# meshes came from DiRT Rally with w 76-191 and z 0, so in the rain its road turned into one mirror. The stage build
# (build_rain.py, in rebuild_pikes' objects stage) gives the stage's road meshes the stock values, tarmac and gravel alike.
ROAD_SHADERS = ("terrain_road.fx", "terrain_road_flat.fx")
RAIN_FILM, RAIN_HOLLOWS = 0, 230


def road_rain(root):
    """Sets the rain bytes of every vertex drawn with a ROAD_SHADERS shader, in place. Returns how many vertices."""
    inst = {n.s("id"): n.s("shaderGroup").lstrip("#") for n in root.of("SHADERINSTANCE")}
    src = {n.s("id"): n for n in root.of("RENDERDATASOURCE")}
    blocks = {n.s("id"): n for n in root.of("DATABLOCK")}
    done, n = set(), 0
    for r in root.of("RENDERSTREAMINSTANCE"):
        if inst.get(r.s("shader").lstrip("#")) not in ROAD_SHADERS:
            continue
        for st in src[r.kids[0].s("source").lstrip("#")].kids:
            if st.t != "RENDERSTREAM" or st.s("dataBlock").lstrip("#") in done:
                continue
            db = blocks[st.s("dataBlock").lstrip("#")]
            done.add(db.s("id"))
            for d in (k for k in db.kids if k.t == "DATABLOCKSTREAM" and k.s("renderType") == "Color"):
                assert d.s("dataType") == "uint_color_argb", d.s("dataType")
                node = next(k for k in db.kids if k.t == "DATABLOCKDATA")
                a = np.frombuffer(bytes(node.data), np.uint8).reshape(-1, d.u("stride")).copy()
                a[:, d.u("offset")], a[:, d.u("offset") + 3] = RAIN_FILM, RAIN_HOLLOWS
                node.data = a.tobytes()
                n += len(a)
    return n
