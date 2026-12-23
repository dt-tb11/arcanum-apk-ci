import glob, hashlib, os, pathlib, shutil, subprocess, zipfile, xml.etree.ElementTree as ET

root = pathlib.Path('.')
out = root / 'out'
if out.exists():
    shutil.rmtree(out)
out.mkdir()

logs = ['setup-log.txt', 'build-log.txt', 'sdk-log.txt']
for lg in logs:
    p = root / lg
    if p.exists():
        shutil.copy2(p, out / p.name)

sdk_env = os.environ.get('ANDROID_HOME') or '/usr/local/lib/android/sdk'
bt_candidates = sorted(glob.glob(f'{sdk_env}/build-tools/*'))
bt = bt_candidates[-1] if bt_candidates else None

apks = []
for sub in ('release', 'debug'):
    found = sorted(glob.glob(f'project/app/build/outputs/apk/fdroid/{sub}/*.apk'))
    for f in found:
        apks.append((sub, pathlib.Path(f)))

lines = []
lines.append('# Build summary\n')
log_path = root / 'build-log.txt'
log_text = log_path.read_text(errors='replace') if log_path.exists() else ''

apk_infos = []
for variant, p in apks:
    dst_name = f'arcanum-simple5-fix5-fdroid-{variant}.apk'
    dst = out / dst_name
    shutil.copy2(p, dst)
    sha = hashlib.sha256(dst.read_bytes()).hexdigest()
    apk_infos.append((dst_name, dst.stat().st_size, sha))

lines.append('## APK files\n')
if apk_infos:
    for name, size, sha in apk_infos:
        lines.append(f'- `{name}` ({size/1024/1024:.2f} MB) SHA-256: `{sha}`')
else:
    lines.append('- No APK produced.')
lines.append('')

info_lines = []
for name, _, _ in apk_infos:
    p = out / name
    info_lines.append(f'=== {name} ===')
    if bt:
        aapt = f'{bt}/aapt'
        apksigner = f'{bt}/apksigner'
        if os.path.exists(aapt):
            for cmd in ([aapt, 'dump', 'badging', str(p)], [aapt, 'dump', 'permissions', str(p)]):
                r = subprocess.run(cmd, capture_output=True, text=True)
                info_lines.append('$ ' + ' '.join(cmd[:3]))
                for ln in r.stdout.splitlines():
                    if ln.startswith(('package:', 'version', 'sdkVersion', 'targetSdkVersion', 'uses-permission', 'application-label:')):
                        info_lines.append(ln)
        if os.path.exists(apksigner):
            r = subprocess.run([apksigner, 'verify', '--print-certs', str(p)], capture_output=True, text=True)
            info_lines.append('$ apksigner verify --print-certs')
            info_lines.append(r.stdout + r.stderr)

(out / 'apk-info-and-permissions.txt').write_text('\n'.join(info_lines) or 'no APK inspected\n')

# Unit test XML results
test_dirs = list(root.glob('project/app/build/test-results/testFdroidDebugUnitTest'))
t_lines = []
tot = fail = err = skipped = 0
for td in test_dirs:
    for xf in sorted(td.glob('*.xml')):
        try:
            tree = ET.parse(xf)
            r = tree.getroot()
            suites = [r] if r.tag == 'testsuite' else r.findall('testsuite')
            for s in suites:
                tot += int(s.attrib.get('tests', 0))
                fail += int(s.attrib.get('failures', 0))
                err += int(s.attrib.get('errors', 0))
                skipped += int(s.attrib.get('skipped', 0))
                for tc in s.findall('testcase'):
                    for bad in tc.findall('failure') + tc.findall('error'):
                        t_lines.append(f"FAIL {tc.attrib.get('classname')}.{tc.attrib.get('name')}: {bad.attrib.get('message','')}")
                        txt = (bad.text or '')[:1500]
                        t_lines.append(txt)
        except Exception as e:
            t_lines.append(f'parse error {xf}: {e}')
lines.append('## Unit tests\n')
if tot or t_lines:
    lines.append(f'- tests={tot}, failures={fail}, errors={err}, skipped={skipped}')
    for t in t_lines[:40]:
        lines.append('  ' + t.replace('\n', '\n    '))
else:
    lines.append('- No unit test XML results found (tests may not have reached execution).')
lines.append('')

lines.append('## Permissions & signing (first 80 lines)\n')
lines.append('```\n' + '\n'.join(info_lines[:80]) + '\n```\n')

err_lines = []
for ln in log_text.splitlines():
    if any(k in ln for k in ('FAILURE:', 'What went wrong', 'error:', 'e: file:', 'Execution failed for task', 'Unresolved reference', 'Could not find ', 'Could not resolve ')):
        err_lines.append(ln[:300])
lines.append('## Key error lines (up to 80)\n')
lines.append('```\n' + '\n'.join(err_lines[-80:]) + '\n```\n')
lines.append('## Last 120 lines of build-log\n')
lines.append('```\n' + '\n'.join(log_text.splitlines()[-120:]) + '\n```\n')

(out / 'BUILD_SUMMARY.md').write_text('\n'.join(lines), encoding='utf-8')

zipout = out / 'test-reports.zip'
with zipfile.ZipFile(zipout, 'w', zipfile.ZIP_DEFLATED) as z:
    for td in root.glob('project/app/build/test-results/**/*.xml'):
        z.write(td, td.relative_to(root).as_posix())
    for rd in root.glob('project/app/build/reports/tests/**/*.html'):
        z.write(rd, rd.relative_to(root).as_posix())
if zipout.exists() and zipout.stat().st_size == 22:
    zipout.unlink()

print('\n'.join(lines[:40]))
