"""Bounded local diagnostic; contains no credentials or recording contents."""
import subprocess,time,re
from pathlib import Path
path=Path('/home/xradmin/click-monitor-release/playback-trace.log')
pid=subprocess.check_output(['pidof','xr18-engine'],text=True).strip()
trace=subprocess.Popen(['timeout','22','strace','-f','-tt','-T','-e','trace=read,lseek,ioctl,clock_nanosleep,futex,poll','-p',pid,'-o',str(path)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
try:
    time.sleep(.2)
    result=subprocess.run(['/opt/xr18-studio/.venv/bin/python','-B','/home/xradmin/verify_click_monitors.py'],capture_output=True,text=True,timeout=35)
    print('check_exit',result.returncode)
finally:
    trace.terminate()
    try:trace.wait(timeout=3)
    except subprocess.TimeoutExpired:trace.kill();trace.wait()
lines=path.read_text(errors='replace').splitlines()
slow=[]
for line in lines:
    m=re.search(r'<(\d+\.\d+)>$',line)
    if m and float(m[1])>.04:slow.append(line)
print('\n'.join(slow[-35:]))
print('trace_lines',len(lines))
