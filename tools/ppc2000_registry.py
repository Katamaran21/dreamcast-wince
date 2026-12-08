"""Strict CE 3 boot registry reader, preserving the hive number in each key."""
import struct

ROOTS = ('HKEY_CLASSES_ROOT', 'HKEY_CURRENT_USER', 'HKEY_LOCAL_MACHINE', 'HKEY_USERS')


def parse_fdf(data):
    if len(data) < 8 or data[:4] != bytes.fromhex('b274831d'):
        raise ValueError('Invalid CE boot registry signature')
    if struct.unpack_from('<I', data, 4)[0] != len(data):
        raise ValueError('CE boot registry length differs from its header')
    keys = []
    cursor = 8
    while cursor < len(data):
        if cursor + 4 > len(data):
            raise ValueError('Truncated boot registry record')
        length, kind = struct.unpack_from('<HH', data, cursor)
        start = cursor + 4
        end = start + length
        if end > len(data):
            raise ValueError('Boot registry record exceeds the file')
        if kind == 1:
            if length < 4:
                raise ValueError('Short boot registry key')
            root, chars = struct.unpack_from('<HH', data, start)
            split = start + 4 + chars * 2
            if root >= len(ROOTS) or split > end or data[split:end] not in (b'', b'\0\0'):
                raise ValueError('Invalid boot registry hive/key length')
            path = data[start + 4:split].decode('utf-16-le').strip('\0')
            keys.append({'root': ROOTS[root], 'path': path, 'values': []})
        elif kind == 2:
            if not keys or length < 6:
                raise ValueError('Boot registry value without a key')
            value_type, chars, size = struct.unpack_from('<HHH', data, start)
            split = start + 6 + chars * 2
            if split + size != end:
                raise ValueError('Invalid boot registry value length')
            name = data[start + 6:split].decode('utf-16-le').strip('\0')
            keys[-1]['values'].append({'name': name, 'type': value_type, 'data': data[split:end]})
        else:
            raise ValueError('Unknown boot registry record type')
        cursor = end
    return keys


def reg_text(keys):
    def escape(text):
        return text.replace('\\', '\\\\').replace('"', '\\"')

    lines = ['REGEDIT4', '']
    for key in keys:
        lines.append('[' + key['root'] + ('\\' + key['path'] if key['path'] else '') + ']')
        for value in key['values']:
            name, kind, data = value['name'], value['type'], value['data']
            label = '@' if name in ('', 'Default') else '"' + escape(name) + '"'
            if kind == 1:
                text = data.decode('utf-16-le').rstrip('\0')
                if '\0' in text:
                    raise ValueError('Embedded NUL in registry string')
                output = '"' + escape(text) + '"'
            elif kind == 4 and len(data) == 4:
                output = 'dword:%08x' % struct.unpack('<I', data)[0]
            elif kind == 7:
                text = data.decode('utf-16-le')
                if not text.endswith('\0\0'):
                    raise ValueError('Unterminated registry string array')
                output = 'multi_sz:' + ','.join('"' + escape(item) + '"'
                    for item in text[:-2].split('\0'))
            else:
                output = ('hex:' if kind == 3 else 'hex(%x):' % kind) + ','.join('%02x' % x for x in data)
            lines.append(label + '=' + output)
        lines.append('')
    return '\n'.join(lines)


def value_map(keys):
    values = {}
    for key in keys:
        path = (key['root'] + '\\' + key['path']).casefold()
        for value in key['values']:
            name = '' if value['name'] in ('', 'Default') else value['name'].casefold()
            data = value['data']
            if value['type'] == 1:
                data = data.decode('utf-16-le').rstrip('\0')
            values[path, name] = (value['type'], data)
    return values
