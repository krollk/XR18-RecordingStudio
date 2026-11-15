import json,os,subprocess,sys,zipfile
from pathlib import Path
sys.path.insert(0,'/home/xradmin')
from song_research_audit import export_job,redact

ids=['a35d9099-1484-4fc9-b70e-614163857756','d2363a6a-5623-47dc-aeb5-4a37f71a38c9']
target=Path('/home/xradmin/motorcycle-research-logs.zip')
with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
    for identity in ids:
        audit=export_job(Path('/var/lib/xr18-studio/song-cloud-jobs')/identity)
        z.writestr(identity+'/full-log.json',json.dumps(audit,indent=2,ensure_ascii=False))
        for name,value in audit['files'].items():z.writestr(identity+'/'+name,json.dumps(value,indent=2,ensure_ascii=False))
    journal=subprocess.check_output(['journalctl','-u','xr18-web.service','--since','2026-11-12 19:01:00 UTC',
        '--until','2026-11-12 19:06:00 UTC','--no-pager','-o','short-iso'],text=True)
    z.writestr('web-service.log',redact(journal))
    z.writestr('release.txt',str(Path('/opt/xr18-studio/current').resolve()))
os.chmod(target,0o600);os.chown(target,1000,1000)
print(json.dumps({'export':str(target),'bytes':target.stat().st_size,'jobs':ids}))
