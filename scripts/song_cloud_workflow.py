"""Native OpenAI workflow entrypoint. Custom model execution is retired."""
import importlib.util
from pathlib import Path
BASE = Path('/opt/xr18-studio/cloud-analysis')

def trusted(path):
    stat = path.stat()
    if stat.st_uid != 0 or stat.st_mode & 0o022:
        raise ValueError('Workflow must be root-owned and not writable by other users.')
    return path

def strip_saved_times(song):
    """Keep published chord score positions; withhold prior vocal/section times."""
    def clean(value):
        if isinstance(value, list): return [clean(item) for item in value]
        if not isinstance(value, dict): return value
        return {key:clean(item) for key,item in value.items() if key not in
                {'start_seconds','end_seconds','first_downbeat_seconds','cue_bar','audio_quality',
                 'source_map','timing_changes','verification_notes','audio_baseline_job_id'}}
    result = clean(song)
    for section in result['arrangement']['sections']:
        for row in section.get('lyrics', []):
            for name in ('bar','beat','start_bar','start_beat'): row.pop(name, None)
    return result


async def run(runner):
    path = trusted(BASE / 'native_audio.py')
    spec = importlib.util.spec_from_file_location('xr18_native_audio', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    await module.run(runner)
