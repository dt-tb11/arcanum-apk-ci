#!/usr/bin/env python3
import glob, logging, re, sys, zipfile
from collections import Counter
logging.disable(logging.CRITICAL)
from androguard.core.dex import DEX
from loguru import logger
logger.remove()


def parse_sget(out):
    """Parse androguard sget* output, which prints the field type separated by a space:
    'v0, Lfoo;->bar Ljava/lang/String;'  ->  ('v0', 'Lfoo;->bar')"""
    mm = re.match(r'\s*(v\d+),\s*(\S+?)\s+(\S+)\s*$', out)
    if mm:
        return mm.group(1), f'{mm.group(2)}:{mm.group(3)}'
    mm = re.match(r'\s*(v\d+),\s*(\S+?->\S+)\s*$', out)
    if mm:
        return mm.group(1), mm.group(2)
    return None, None


def main():
    apks = sys.argv[1:] or sorted(glob.glob('project/app/build/outputs/apk/fdroid/release/*.apk'))
    if not apks:
        print('NO_RELEASE_APK_FOUND')
        return 2
    overall_ok = True
    for apk in apks:
        print(f'=== Checking {apk} ===')
        lazy_classes = set()
        key_methods = []
        with zipfile.ZipFile(apk) as z:
            for n in z.namelist():
                if n.endswith('.dex'):
                    d = DEX(z.read(n))
                    for cls in d.get_classes():
                        cname = cls.get_name()
                        if cname.endswith('_LazyMapKey;'):
                            lazy_classes.add(cname)
                        for m in cls.get_methods():
                            if m.get_name() == 'getViewModelKeys' and m.get_code() is not None:
                                key_methods.append((cname, m))
        print(f'LazyMapKey proxy classes surviving in DEX: {len(lazy_classes)}')
        if len(lazy_classes) < 50:
            print(f'FAIL: too few _LazyMapKey proxy classes survived ({len(lazy_classes)} < 50) - R8 inlined/merged proxies')
            overall_ok = False
        if not key_methods:
            print('FAIL: no getViewModelKeys method found')
            overall_ok = False
        for cname, m in key_methods:
            regs = {}
            keys = []
            raw_keys = []
            for ins in m.get_instructions():
                op = ins.get_name()
                out = ins.get_output()
                if op in ('const-string', 'const-string/jumbo'):
                    mm = re.match(r'\s*(v\d+),\s*"(.*)"\s*$', out, re.S)
                    if mm:
                        regs[mm.group(1)] = ('STR', mm.group(2))
                elif op == 'sget-object':
                    reg, field = parse_sget(out)
                    if reg:
                        regs[reg] = ('FIELD', field)
                elif op.startswith('sget'):
                    reg, field = parse_sget(out)
                    if reg:
                        regs[reg] = ('INT_FIELD', field)
                elif op.startswith('const/'):
                    mm = re.match(r'\s*(v\d+),\s*(\S+)\s*$', out)
                    if mm:
                        regs[mm.group(1)] = ('INT', mm.group(2))
                elif op.startswith('move-object'):
                    parts = [p.strip() for p in out.split(',')]
                    if len(parts) == 2 and parts[1] in regs:
                        regs[parts[0]] = regs[parts[1]]
                    elif len(parts) == 2:
                        regs.pop(parts[0], None)
                elif op in ('invoke-virtual', 'invoke-static', 'invoke-direct'):
                    nospace = out.replace(' ', '')
                    if re.search(r'->\w+\(Ljava/lang/Object;Ljava/lang/Object;\)', nospace):
                        prefix = out.split('L')[0]
                        args = [a.strip().strip('{}') for a in prefix.split(',') if a.strip()]
                        if len(args) >= 3:
                            kreg = args[1]
                            kv = regs.get(kreg, ('UNTRACKED', kreg))
                            keys.append(f'{kv[0]}:{kv[1]}')
                            raw_keys.append(kv)
            print(f'{cname}->{m.get_name()}: total map-key insertions={len(keys)}')
            if len(keys) < 30:
                print(f'FAIL: unexpectedly few map key insertions ({len(keys)})')
                overall_ok = False
                continue
            kind_counts = Counter(k for k, _ in raw_keys)
            print(f'key kinds: {dict(kind_counts)}')
            bad_types = [kv for kv in raw_keys if kv[0] in ('UNTRACKED', 'INT_FIELD', 'INT')]
            dups = {k: c for k, c in Counter(keys).items() if c > 1}
            if bad_types:
                print(f'FAIL: untracked/non-reference key registers found: {bad_types[:8]}')
                overall_ok = False
            if dups:
                print(f'FAIL: DUPLICATE KEYS DETECTED: {dups}')
                overall_ok = False
            if not bad_types and not dups:
                print('OK: all map keys are distinct tracked string/field keys.')
    return 0 if overall_ok else 1


if __name__ == '__main__':
    sys.exit(main())