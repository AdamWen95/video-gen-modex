"""UI release gates for measured H3 output tiers, separate from reference clips."""
import os
from dotenv import dotenv_values
from h3_config import APP_DIR

PRESETS=[('480p 预览 · 864×480','preview_480p'),('768p 高清 · 1344×768','hd_768p')]
FRAMES={5:124,10:243,15:362}

def published_hd_seconds():
    values={**dotenv_values(APP_DIR/'.env',encoding='utf-8-sig'),**os.environ}
    value=values.get('H3_PUBLIC_HD_DURATIONS') or '5'
    choices=tuple(int(s) for s in value.split(','))
    if choices not in ((5,),(5,10),(5,10,15)):raise ValueError('H3公开时长配置无效，请按已验收档位设置。')
    return choices

def profile_choices(preset):
    return [5] if preset=='preview_480p' else list(published_hd_seconds())

def validate_profile(preset,seconds):
    if preset not in dict((value,label) for label,value in PRESETS) or type(seconds) not in (int,float) or seconds not in profile_choices(preset):
        raise ValueError('请选择已开放的H3分辨率和时长。')
    return preset,int(seconds)

def profile_notice(preset,seconds):
    _,seconds=validate_profile(preset,seconds)
    dimensions='864×480' if preset=='preview_480p' else '1344×768'
    notice=f'**输出规格：{dimensions} · 24fps · {FRAMES[seconds]/24:.2f}秒**\n\n保留模型生成音轨。高清/长片耗时更长，单任务执行，其余任务排队。'
    if seconds==10:notice+='\n\n10秒参考生成可能出现主体只在部分时段的情况，建议先用5秒试片。'
    return notice
