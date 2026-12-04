"""Focused EGO resource readers. Format reference: EgoEngineModding/Ego-Engine-Modding.

LNG editing retains key order, hash tables and all unmodified string bytes.
Only existing values may be replaced; this is not a general language editor.
"""
import struct
import xml.etree.ElementTree as ET


class Language:
    def __init__(self, data):
        self.data = data
        self.sections = {}
        self.entries = []
        assert data[:4] == b'LNGT', data[:16]
        assert struct.unpack_from('>I', data, 4)[0] == len(data)
        pos = 8
        for expected in (b'HSHS', b'HSHT', b'SIDA', b'SIDB', b'LNGB'):
            tag, size = struct.unpack_from('>4sI', data, pos)
            assert tag == expected, (pos, tag, expected)
            start = pos + 8
            if tag == b'SIDA':
                self.count = struct.unpack_from('>I', data, start)[0]
                start += 4
                assert size == self.count * 8
            self.sections[tag] = (start, size)
            pos = start + size
        assert pos == len(data)
        keys, values = self.blob(b'SIDB'), self.blob(b'LNGB')
        start, _ = self.sections[b'SIDA']
        for i in range(self.count):
            ko, vo = struct.unpack_from('>II', data, start + i * 8)
            key = keys[ko:keys.index(0, ko)].decode('utf-8')
            value = values[vo:values.index(0, vo)].decode('utf-8')
            self.entries.append((key, value, ko, vo))
        assert len({e[0] for e in self.entries}) == self.count

    def blob(self, tag):
        start, size = self.sections[tag]
        return self.data[start:start + size]

    def values(self):
        return {e[0]: e[1] for e in self.entries}

    def replace(self, updates):
        assert updates.keys() <= self.values().keys(), updates.keys() - self.values().keys()
        if not updates:
            return self.data
        # Append replacement strings, retaining every original value and offset.
        result = bytearray(self.data)
        values_start, values_size = self.sections[b'LNGB']
        sida_start, _ = self.sections[b'SIDA']
        for i, (key, old, ko, vo) in enumerate(self.entries):
            if key not in updates or old == updates[key]:
                continue
            value = updates[key]
            assert '\0' not in value
            new_offset = len(result) - values_start
            struct.pack_into('>I', result, sida_start + i * 8 + 4, new_offset)
            result.extend(value.encode('utf-8') + b'\0')
        struct.pack_into('>I', result, values_start - 4, len(result) - values_start)
        struct.pack_into('>I', result, 4, len(result))
        rebuilt = Language(bytes(result))
        assert rebuilt.values() == (self.values() | updates)
        return bytes(result)


def read_xml(data):
    if data[:4] == b'\x1a\x22\x52\x72':
        assert struct.unpack_from('<I', data, 4)[0] == len(data) - 8
        pos = 16
        sections = {}
        for tag in (0x7252221D, 0x7252221E, 0x7252221B, 0x7252221C):
            actual, size = struct.unpack_from('<II', data, pos)
            assert actual == tag, (pos, hex(actual), hex(tag))
            sections[tag] = data[pos + 8:pos + 8 + size]
            pos += size + 8
        strings = sections[0x7252221D].decode('utf-8').split('\0')
        elements = list(struct.iter_unpack('<6i', sections[0x7252221B]))
        attributes = list(struct.iter_unpack('<2i', sections[0x7252221C]))
        def node(index, ancestors=()):
            assert index not in ancestors
            name, value, na, ia, nc, ic = elements[index]
            n = ET.Element(strings[name], {strings[k]: strings[v] for k, v in attributes[ia:ia+na]})
            for i in range(ic, ic + nc):
                n.append(node(i, ancestors + (index,)))
            if value > 0 and nc == 0:
                n.text = strings[value]
            return n
        return node(0)
    if data[1:5] == b'BXML':
        endian = '<' if data[0] else '>'
        pos = 5
        def string():
            nonlocal pos
            end = data.index(0, pos)
            val = data[pos:end].decode('utf-8')
            pos = end + 1
            return val
        def node():
            nonlocal pos
            length, kind, pad, count = struct.unpack_from(endian + 'hBBh', data, pos)
            pos += 6
            if kind == 5:
                return None
            if kind == 1:
                return string()
            assert kind == 0, kind
            n = ET.Element(string())
            for _ in range(count):
                key, val = string(), string()
                n.set(key, val)
            while True:
                child = node()
                if child is None:
                    return n
                if isinstance(child, str):
                    n.text = (n.text or '') + child
                else:
                    n.append(child)
        return node()
    return ET.fromstring(data)


def write_bin_xml(root, original=None, dedup_attributes=False, target_size=None, extra_strings=()):
    """Compile an EGO BinXml tree, retaining the original string IDs if supplied."""
    strings = []
    if original is not None:
        assert original[:4] == b'\x1a\x22\x52\x72'
        size = struct.unpack_from('<I', original, 20)[0]
        offsets_pos = 24 + size
        count = struct.unpack_from('<I', original, offsets_pos + 4)[0] // 4
        for i in range(count):
            offset = struct.unpack_from('<I', original, offsets_pos + 8 + 4*i)[0] + 24
            strings.append(original[offset:original.index(0, offset)].decode('utf8'))
    ids = {s:i for i,s in reversed(list(enumerate(strings)))}
    def sid(s):
        if s not in ids:
            ids[s] = len(strings)
            strings.append(s)
        return ids[s]
    if not strings:
        sid(root.tag)
    elements = [None]
    attributes = []
    attribute_cache = {}
    def visit(n, index):
        name = sid(n.tag)
        value = sid(n.text) if len(n) == 0 and n.text else 0
        attr_seq = tuple((sid(k),sid(v)) for k,v in n.attrib.items())
        if dedup_attributes and attr_seq in attribute_cache:
            ai = attribute_cache[attr_seq]
        else:
            ai = len(attributes)
            attributes.extend(attr_seq)
            attribute_cache[attr_seq] = ai
        ci = len(elements)
        elements.extend([None]*len(n))
        elements[index] = (name,value,len(n.attrib),ai,len(n),ci)
        for i,child in enumerate(n):
            visit(child,ci+i)
    visit(root,0)
    # Unreferenced strings may align a fixed-size archive resource's index table.
    for extra in extra_strings:
        sid(extra)
    values = bytearray(); offsets = []
    for s in strings:
        offsets.append(len(values));values.extend(s.encode('utf8')+b'\0')
    # Native EGO exporter aligns next section to 16 bytes.
    values.extend(b'\0' * ((8 - (24 + len(values)) % 16) % 16))
    def section(tag, blob):
        return struct.pack('<II',tag,len(blob))+blob
    s3 = section(0x7252221D, values)
    s4 = section(0x7252221E, b''.join(struct.pack('<I',o) for o in offsets))
    s5 = section(0x7252221B, b''.join(struct.pack('<6i',*e) for e in elements))
    s6 = section(0x7252221C, b''.join(struct.pack('<2i',*a) for a in attributes))
    if target_size is not None:
        current = 16 + len(s3) + len(s4) + len(s5) + len(s6)
        padding = target_size - current
        assert padding >= 0 and padding % 8 == 0, (current,target_size,padding)
        s6 = section(0x7252221C,s6[8:] + b'\0'*padding)
    body = struct.pack('<II',0x72522217,len(s3)+len(s4))+s3+s4+s5+s6
    result = struct.pack('<II',0x7252221A,len(body))+body
    assert xml_semantics(read_xml(result)) == xml_semantics(root)
    return result


def xml_semantics(node):
    return (node.tag,dict(node.attrib),node.text if len(node)==0 else None,
            [xml_semantics(c) for c in node])
