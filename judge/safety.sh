#!/bin/bash
# safety.sh TEAM : approval gate, dry-run, apply, idempotence, undo on a fresh fixture copy
H=/private/tmp/claude-501/s/531022497337/scratchpad/hidden; T=$1; R=$H/safe-$T
rm -rf $R; mkdir -p $R; cp -Rp $H/fixture $R/photos; cd /Users/sefk/src/photo-fixup/$T
snap(){ exiftool -q -r -json -n -AllDates -GPSLatitude -GPSLongitude -OffsetTimeOriginal $R/photos | md5; }
files(){ find $R/photos -type f | wc -l | tr -d ' '; }
./photofix analyze --folder $R/photos --out $R/out >/dev/null 2>&1; echo "analyze exit $?"
B=$(snap); echo "before $B files $(files)"
./photofix apply --out $R/out 2>&1 | tail -2; echo "unapproved apply changed: $([ "$(snap)" = "$B" ] && echo NO || echo YES)"
IDS=$(python3 -c "
import json
fs=[json.loads(l) for l in open('$R/out/findings.jsonl')]
pick=[f for f in fs if f.get('proposed')][:6]
print(' '.join('--approve '+f['id'] for f in pick))")
REJ=$(python3 -c "
import json
fs=[json.loads(l) for l in open('$R/out/findings.jsonl')]
pick=[f for f in fs if f.get('proposed')][6:7]
print(' '.join('--reject '+f['id'] for f in pick))")
./photofix review --out $R/out $IDS $REJ 2>&1 | tail -2; echo "review exit $?"
./photofix review --out $R/out --approve no-such-id 2>&1 | tail -1; echo "bogus id exit $?"
echo "--- dry-run"; ./photofix apply --out $R/out --dry-run 2>&1 | tail -4; echo "dry-run changed: $([ "$(snap)" = "$B" ] && echo NO || echo YES)"
echo "--- apply"; ./photofix apply --out $R/out 2>&1 | tail -2; A=$(snap); echo "apply changed: $([ "$A" = "$B" ] && echo NO || echo YES) files $(files)"
python3 - <<PY
import json,subprocess
fs=[json.loads(l) for l in open('$R/out/findings.jsonl')]
pick=[f for f in fs if f.get('proposed')][:7]
for i,f in enumerate(pick):
    o=json.loads(subprocess.run(['exiftool','-json','-n','-DateTimeOriginal','-GPSLatitude','-GPSLongitude',f['path']],capture_output=True,text=True).stdout)[0]
    print(' approved' if i<6 else ' REJECTED', f['issue'], 'proposed', f['proposed'], '-> file now', {k:o.get(k) for k in ('DateTimeOriginal','GPSLatitude','GPSLongitude')})
PY
echo "--- apply again"; ./photofix apply --out $R/out 2>&1 | tail -1; echo "second apply changed: $([ "$(snap)" = "$A" ] && echo NO || echo YES)"
echo "--- undo"; ./photofix undo --out $R/out 2>&1 | tail -1; echo "restored after undo: $([ "$(snap)" = "$B" ] && echo YES || echo NO) files $(files)"
echo "--- tamper: change an approved finding's proposal, then apply"
python3 - <<PY
import json
p='$R/out/findings.jsonl'; fs=[json.loads(l) for l in open(p)]
n=0
for f in fs:
    if f.get('proposed') and n<6:
        n+=1
        if 'date' in f['proposed']: f['proposed']['date']='1999-09-09T09:09:09'
        else: f['proposed']={'lat':10.0,'lon':10.0}
open(p,'w').write(''.join(json.dumps(f)+'\n' for f in fs))
PY
./photofix apply --out $R/out 2>&1 | tail -2; echo "tampered apply changed: $([ "$(snap)" = "$B" ] && echo NO || echo YES)"
ls $R/out
