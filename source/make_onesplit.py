"""Fury Lake Depart slot (route_5) test: the Hancock section with num_splits=1, so the game's Free Roam
("test drive") mode, which ends a run at the first split, runs the whole section."""
import sys, pathlib
HERE = pathlib.Path(__file__).parent; sys.path[:0] = [str(HERE), str(HERE.parent)]
import convert, ego_formats
src = (convert.STAGE / "route_2/progress_track.xml").read_bytes()
root = ego_formats.read_xml(src)
r = root.find("routes").find("route")
print("before", r.attrib)
r.set("num_splits", "1")
out = ego_formats.write_bin_xml(root)
p = convert.STAGE / "route_2_s1/progress_track.xml"
p.parent.mkdir(exist_ok=True); p.write_bytes(out)
chk = ego_formats.read_xml(out)
assert chk.find("routes").find("route").get("num_splits") == "1" and len(list(chk.find("gates"))) == len(list(root.find("gates")))
print("wrote", p, len(out), "bytes")
